"""Сценарии студента: онбординг, вопросы, разбор, эксперты, напоминания."""

from contextlib import suppress
from html import escape
from io import BytesIO

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import texts, ui
from bot.api import ApiClient, ApiError
from bot.handoff import Handoff
from bot.store import Store
from core.models import Profile
from core.taxonomy import TOPICS

QUESTION_LIMIT = 2000
MAX_PDF = 20 * 1024 * 1024

menu = Router(name="menu")      # кнопки меню и команды: работают из любого диалога
dialogs = Router(name="dialogs")  # ответы внутри диалогов и свободные вопросы
for router in (menu, dialogs):
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


class Dialog(StatesGroup):
    idea = State()
    pitch = State()
    expert = State()
    human = State()


async def thinking(message: Message) -> Message:
    return await message.answer(texts.THINKING)


async def remove(message: Message) -> None:
    with suppress(TelegramAPIError):
        await message.delete()


# --- Онбординг ---
@menu.message(CommandStart())
async def start(message: Message, command: CommandObject, state: FSMContext, api: ApiClient, store: Store) -> None:
    await state.clear()
    await message.answer(texts.WELCOME, reply_markup=ui.MENU)
    if (command.args or "").startswith("wait_"):  # переход с карточки программы на сайте
        await message.answer(await join_waitlist(message.chat.id, command.args.removeprefix("wait_"), api, store))
        return
    await message.answer(texts.ASK_STAGE, reply_markup=ui.stage_keyboard())


@menu.callback_query(F.data.startswith("stage:"))
async def choose_stage(callback: CallbackQuery) -> None:
    stage = callback.data.split(":")[1]
    if stage in ui.STAGES:
        await ui.edit(callback, texts.ASK_TOPIC, ui.sphere_keyboard(stage))
    await callback.answer()


@menu.callback_query(F.data.startswith("topic:"))
async def choose_topic(callback: CallbackQuery, api: ApiClient, store: Store) -> None:
    _, stage, topic = callback.data.split(":")
    profile = Profile(stage=stage, topic=topic)
    await callback.answer()
    user = await store.get_user(callback.from_user.id)
    user.profile = profile
    await store.save_user(user)

    result, programs = await api.recommend(profile), await api.programs()
    blocks, buttons = [texts.RECOMMEND_TITLE], []
    for match in result.matches[:2]:
        program = programs[match.program_id]
        blocks.append(f"<b>{escape(program.title)}</b>\n{escape(match.reason[:1200])}\n<i>{escape(program.status_label)}</i>")
        buttons.append([ui.link(f"{program.short_title}: на сайт", program.source.url)])
        if program.status == "closed":
            buttons.append([ui.button(f"Ждать набор: {program.short_title}", f"wait:{program.id}")])
    if not result.matches:
        blocks = [texts.RECOMMEND_EMPTY]
    elif result.mode == "demo":
        blocks.append(texts.DEMO)
    await ui.edit(callback, "\n\n".join(blocks), ui.rows(*buttons) if buttons else ui.HUMAN)
    if not user.subscribed:
        await callback.message.answer(texts.OFFER_REMINDERS, reply_markup=ui.rows(
            [ui.button(texts.OFFER_YES, "offer:yes")], [ui.button(texts.OFFER_NO, "offer:no")]))


# --- M2: напоминания и лист ожидания ---
async def join_waitlist(user_id: int, program_id: str, api: ApiClient, store: Store) -> str:
    program = (await api.programs()).get(program_id)
    if not program or program.status != "closed":
        return texts.WAIT_OPEN_NOW
    user = await store.get_user(user_id)
    user.waitlist.add(program_id)
    await store.save_user(user)
    return texts.WAIT_JOINED.format(program=escape(program.short_title))


@menu.callback_query(F.data.startswith("wait:"))
async def wait(callback: CallbackQuery, api: ApiClient, store: Store) -> None:
    text = await join_waitlist(callback.from_user.id, callback.data.split(":")[1], api, store)
    await callback.answer()
    await callback.message.answer(text)


@menu.callback_query(F.data == "offer:no")
async def decline_offer(callback: CallbackQuery) -> None:
    await ui.edit(callback, texts.OFFER_DECLINED)
    await callback.answer()


@menu.message(F.text == texts.BTN_REMINDERS)
async def reminders(message: Message, state: FSMContext, api: ApiClient, store: Store) -> None:
    await state.set_state(None)
    text, keyboard = ui.reminders_view(await store.get_user(message.chat.id), await api.programs())
    await message.answer(text, reply_markup=keyboard)


@menu.callback_query(F.data == "offer:yes")
@menu.callback_query(F.data.startswith(("sub:", "freq:", "unwait:")))
async def change_reminders(callback: CallbackQuery, api: ApiClient, store: Store) -> None:
    action, value = callback.data.split(":")
    user = await store.get_user(callback.from_user.id)
    note = None
    if action == "offer" and user.profile and user.profile.topic in TOPICS:
        user.topics.add(user.profile.topic)
    elif action == "sub" and value in TOPICS:
        user.topics ^= {value}
    elif action == "freq" and value in texts.FREQUENCIES:
        user.frequency = value
    elif action == "unwait":
        user.waitlist.discard(value)
        note = texts.WAIT_LEFT
    await store.save_user(user)
    await ui.edit(callback, *ui.reminders_view(user, await api.programs()))
    await callback.answer(note)


@menu.callback_query(F.data == "stop")
async def stop_reminders(callback: CallbackQuery, store: Store) -> None:
    user = await store.get_user(callback.from_user.id)
    user.topics, user.frequency, user.waitlist = set(), None, set()
    await store.save_user(user)
    await callback.answer()
    await callback.message.answer(texts.REMINDERS_STOPPED)


# --- Входы в диалоги ---
@menu.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.CANCELLED, reply_markup=ui.MENU)


@menu.message(F.text == texts.BTN_ASK)
async def ask_menu(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer(texts.ASK_QUESTION, reply_markup=ui.rows(
        *[[ui.button(q, f"ask:{i}")] for i, q in enumerate(texts.SAMPLE_QUESTIONS)]))


@menu.message(F.text == texts.BTN_REVIEW)
async def review_menu(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer(texts.REVIEW_MENU, reply_markup=ui.rows(
        [ui.button(texts.REVIEW_IDEA_BTN, "review:idea")],
        *[[ui.button(label, f"review:{key}")] for key, label in texts.PITCH_TARGETS.items()]))


@menu.callback_query(F.data.startswith("review:"))
async def choose_review(callback: CallbackQuery, state: FSMContext) -> None:
    target = callback.data.split(":")[1]
    if target in texts.PITCH_TARGETS:
        await state.set_state(Dialog.pitch)
        await state.update_data(target=target)
        await ui.edit(callback, texts.REVIEW_PITCH_ASK)
    else:
        await state.set_state(Dialog.idea)
        await ui.edit(callback, texts.REVIEW_IDEA_ASK)
    await callback.answer()


@menu.message(F.text == texts.BTN_EXPERT)
async def expert_menu(message: Message, state: FSMContext) -> None:
    await state.set_state(Dialog.expert)
    await message.answer(texts.EXPERT_ASK)


@menu.callback_query(F.data == "expert")
async def expert_button(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await expert_menu(callback.message, state)


@menu.message(F.text == texts.BTN_HUMAN)
async def human_menu(message: Message, state: FSMContext, handoff: Handoff) -> None:
    if not handoff.enabled:
        await state.set_state(None)
        await message.answer(texts.HANDOFF_OFFLINE)
        return
    await state.set_state(Dialog.human)
    await message.answer(texts.HANDOFF_ASK)


@menu.callback_query(F.data == "human")
async def human_button(callback: CallbackQuery, state: FSMContext, handoff: Handoff) -> None:
    await callback.answer()
    await human_menu(callback.message, state, handoff)


# --- M3: разбор. Текст проекта не пишем ни в состояние, ни в историю, ни в логи ---
def bullets(title: str, items: list[str]) -> str:
    return f"{title}\n" + "\n".join(f"• {item}" for item in items) if items else ""


@dialogs.message(Dialog.idea, F.text)
async def review_idea(message: Message, state: FSMContext, api: ApiClient) -> None:
    await state.set_state(None)
    wait_message = await thinking(message)
    try:
        review = await api.review_idea(message.text)
    except ApiError:
        await state.set_state(Dialog.idea)
        await message.answer(texts.REVIEW_FAILED, reply_markup=ui.HUMAN)
        return
    finally:
        await remove(wait_message)
    blocks = (f"Рынок\n{review.market}", bullets("Конкуренты", review.competitors), bullets("Риски", review.risks), bullets("Что делать дальше", review.next_steps))
    await ui.send_long(message, "\n\n".join(filter(None, blocks)), ui.rows([ui.button(texts.BTN_EXPERT, "expert")]),
                       title="<b>Разбор идеи</b>", footer=texts.DEMO if review.demo else "")


@dialogs.message(Dialog.pitch, F.text | F.document)
async def review_pitch(message: Message, state: FSMContext, api: ApiClient) -> None:
    document = message.document
    if document and (document.mime_type != "application/pdf" or (document.file_size or 0) > MAX_PDF):
        await message.answer(texts.PITCH_WRONG_FILE)
        return
    target = (await state.get_data()).get("target", "fiztekh_idea")
    await state.set_state(None)
    wait_message = await thinking(message)
    try:
        pitch: bytes | str = message.text or ""
        if document:
            pitch = (await message.bot.download(document, destination=BytesIO())).getvalue()
        review = await api.review_pitch(pitch, target)
    except (ApiError, TelegramAPIError):
        await state.set_state(Dialog.pitch)
        await message.answer(texts.REVIEW_FAILED, reply_markup=ui.HUMAN)
        return
    finally:
        await remove(wait_message)
    scores = [f"{name}: {score:g}" for name, score in review.score_by_criterion.items()]
    blocks = (bullets("Оценки", scores), bullets("Проверьте" if review.demo else "Что исправить", review.fixes))
    await ui.send_long(message, "\n\n".join(filter(None, blocks)) or "Замечаний нет.", ui.rows([ui.button(texts.BTN_EXPERT, "expert")]),
                       title=f"<b>{texts.PITCH_TARGETS[target]}</b>", footer=texts.DEMO if review.demo else "")


@dialogs.message(Dialog.pitch)
async def pitch_wrong(message: Message) -> None:
    await message.answer(texts.PITCH_WRONG_FILE)


# --- M4: эксперты ---
@dialogs.message(Dialog.expert, F.text)
async def find_expert(message: Message, state: FSMContext, api: ApiClient, store: Store) -> None:
    await state.set_state(None)
    result = await api.match_experts(message.text, (await store.get_user(message.chat.id)).profile)
    if not result.matches:
        await message.answer(texts.EXPERT_NONE, reply_markup=ui.HUMAN)
        return
    blocks = ["\n".join(filter(None, (m.name or m.expert_id, m.role, m.reason))) for m in result.matches]
    footer = texts.EXPERT_CONTACT + (f"\n\n{texts.EXPERT_DEMO}" if result.demo else "")
    await ui.send_long(message, "\n\n".join(blocks), ui.HUMAN, title=texts.EXPERT_TITLE, footer=footer)


# --- M7: вопрос человеку ---
@dialogs.message(Dialog.human, F.text)
async def ask_human(message: Message, state: FSMContext, store: Store, handoff: Handoff) -> None:
    if len(message.text) > QUESTION_LIMIT:
        await message.answer(texts.TOO_LONG.format(limit=QUESTION_LIMIT))
        return
    history = (await state.get_data()).get("history", [])
    sent = await handoff.send(await store.get_user(message.chat.id), message.text, history)
    await state.set_state(None)
    await message.answer(texts.HANDOFF_SENT if sent else texts.HANDOFF_OFFLINE)


# --- M1: свободный вопрос ---
async def answer_question(message: Message, question: str, state: FSMContext, api: ApiClient, store: Store, handoff: Handoff) -> None:
    if len(question) > QUESTION_LIMIT:
        await message.answer(texts.TOO_LONG.format(limit=QUESTION_LIMIT))
        return
    user = await store.get_user(message.chat.id)
    history = (await state.get_data()).get("history", [])
    await state.update_data(history=[*history, question[:300]][-3:])
    await message.bot.send_chat_action(message.chat.id, "typing")
    answer = await api.ask(question, user.profile)
    if answer.needs_handoff:
        sent = await handoff.send(user, question, history)
        await message.answer(texts.HANDOFF_AUTO if sent else texts.NO_ANSWER_OFFLINE)
        return
    await ui.send_long(message, answer.text, ui.rows(*[[ui.link(s.title[:60], s.url)] for s in answer.sources[:5]], *ui.HUMAN.inline_keyboard),
                       footer=texts.DEMO if answer.mode == "demo" else texts.SOURCE_HINT)


@menu.callback_query(F.data.startswith("ask:"))
async def sample_question(callback: CallbackQuery, state: FSMContext, api: ApiClient, store: Store, handoff: Handoff) -> None:
    await callback.answer()
    question = texts.SAMPLE_QUESTIONS[int(callback.data.split(":")[1])]
    await callback.message.answer(f"<b>{question}</b>")
    await answer_question(callback.message, question, state, api, store, handoff)


@dialogs.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def free_question(message: Message, state: FSMContext, api: ApiClient, store: Store, handoff: Handoff) -> None:
    await answer_question(message, message.text, state, api, store, handoff)


@dialogs.message()
async def unknown(message: Message) -> None:
    await message.answer(texts.NOT_UNDERSTOOD, reply_markup=ui.MENU)
