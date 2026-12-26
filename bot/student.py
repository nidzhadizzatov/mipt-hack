"""Сценарии студента: онбординг, вопросы, разбор, эксперты, напоминания."""

import datetime as dt
from contextlib import suppress
from html import escape, unescape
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
from bot.delivery import MOSCOW
from bot.handoff import Handoff, hide_contacts
from core.faq import small_talk
from core.store import Store
from core.models import Profile, Program
from core.reminders import User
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
async def start(message: Message, command: CommandObject, state: FSMContext, api: ApiClient, store: Store, handoff: Handoff) -> None:
    await state.clear()
    await ui.send_card(message, ui.Card("welcome.jpg", texts.WELCOME, ui.rows()), ui.menu(message.chat.id))
    if (command.args or "").startswith("wait_"):  # переход с карточки программы на сайте
        await message.answer(await join_waitlist(message.chat.id, command.args.removeprefix("wait_"), api, store))
        return
    if command.args == "human":  # с сайта: ассистент не нашёл ответа
        await human_menu(message, state, handoff)
        return
    if ui.app_url():
        await open_app(message, state)
    else:
        await message.answer(texts.ASK_STAGE, reply_markup=ui.stage_keyboard())


@menu.message(Command("app"))
@menu.message(F.text == texts.BTN_APP)
async def open_app(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    here = [[ui.button(texts.BTN_MATCH, "stages")], [ui.button(texts.BTN_PROGRAMS, "programs"), ui.button(texts.BTN_REMINDERS, "reminders")]]
    await message.answer(texts.APP_OPEN if ui.app_url() else texts.APP_HERE, reply_markup=ui.rows(*ui.app_rows(), *here))


@menu.message(F.text == texts.BTN_MATCH)
async def match_menu(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer(texts.ASK_STAGE, reply_markup=ui.stage_keyboard())


@menu.callback_query(F.data == "noop")
async def page_number(callback: CallbackQuery) -> None:
    await callback.answer()


@menu.callback_query(F.data == "stages")
async def back_to_stages(callback: CallbackQuery) -> None:
    await ui.edit(callback, texts.ASK_STAGE, ui.stage_keyboard())
    await callback.answer()


@menu.callback_query(F.data.in_({f"stage:{stage}" for stage in ui.STAGES}))
async def choose_stage(callback: CallbackQuery) -> None:
    await ui.edit(callback, texts.ASK_TOPIC, ui.sphere_keyboard(callback.data.split(":")[1]))
    await callback.answer()


@menu.callback_query(F.data.in_({f"topic:{stage}:{topic}" for stage in ui.STAGES for topic in ui.SPHERES}))
async def choose_topic(callback: CallbackQuery, state: FSMContext, api: ApiClient, store: Store) -> None:
    _, stage, topic = callback.data.split(":")
    profile = Profile(stage=stage, topic=topic)
    await callback.answer()
    user = await store.get_user(callback.from_user.id)
    user.profile = profile
    await store.save_user(user)

    result = await api.recommend(profile)
    if not result.matches:
        await ui.edit(callback, texts.RECOMMEND_EMPTY, ui.rows([ui.button(texts.PROGRAMS_ALL, "programs")]))
        return
    matches = [(m.program_id, m.reason) for m in result.matches[:3]]
    await state.update_data(matches=matches, demo=result.mode == "demo")
    await ui.show_card(callback, recommendation(matches, 0, result.mode == "demo", await api.programs(), user))


def recommendation(matches: list[tuple[str, str]], index: int, demo: bool, programs: dict[str, Program], user: User) -> ui.Card:
    program_id, reason = matches[index]
    extra = [] if user.subscribed else [[ui.button(texts.OFFER_YES, "offer:yes")]]
    return ui.program_card(
        programs[program_id], reason, waiting=program_id in user.waitlist, pages=ui.pager("match", [m[0] for m in matches], index),
        extra=[*extra, [ui.button(texts.RECOMMEND_AGAIN, "stages")]], title=texts.RECOMMEND_TITLE, footer=texts.DEMO if demo else "")


@menu.callback_query(F.data.startswith("match:"))
async def show_match(callback: CallbackQuery, state: FSMContext, api: ApiClient, store: Store) -> None:
    program_id, data = callback.data.split(":")[1], await state.get_data()
    matches = data.get("matches", [])
    index = next((i for i, m in enumerate(matches) if m[0] == program_id), None)
    if index is None:  # бот перезапускали: подборка забыта, но программу показать можем
        await show_program(callback, api, store)
        return
    await callback.answer()
    user = await store.get_user(callback.from_user.id)
    await ui.show_card(callback, recommendation(matches, index, data["demo"], await api.programs(), user))


# --- Каталог ---
@menu.message(Command("programs"))
@menu.message(F.text == texts.BTN_PROGRAMS)
async def programs_list(message: Message, state: FSMContext, api: ApiClient) -> None:
    await state.set_state(None)
    await message.answer(texts.PROGRAMS_TITLE, reply_markup=ui.programs_keyboard(await api.programs()))


@menu.callback_query(F.data == "programs")
async def programs_button(callback: CallbackQuery, state: FSMContext, api: ApiClient) -> None:
    await callback.answer()
    await programs_list(callback.message, state, api)
    if isinstance(callback.message, Message) and callback.message.photo:
        await remove(callback.message)  # карточка сменилась списком


@menu.callback_query(F.data.startswith("program:"))
async def show_program(callback: CallbackQuery, api: ApiClient, store: Store) -> None:
    programs, program_id = await api.programs(), callback.data.split(":")[1]
    if program_id not in programs:
        await callback.answer(texts.PROGRAM_GONE, show_alert=True)
        return
    await callback.answer()
    user, ids = await store.get_user(callback.from_user.id), list(programs)
    await ui.show_card(callback, ui.program_card(
        programs[program_id], programs[program_id].details, waiting=program_id in user.waitlist,
        pages=ui.pager("program", ids, ids.index(program_id)), extra=[[ui.button(texts.PROGRAMS_BACK, "programs")]]))


@menu.message(Command("help"))
async def show_help(message: Message) -> None:
    await message.answer(texts.HELP, reply_markup=ui.menu(message.chat.id))


# --- Личные данные ---
@menu.message(Command("delete"))
async def ask_delete(message: Message) -> None:
    await message.answer(texts.DELETE_ASK, reply_markup=ui.rows([ui.button(texts.DELETE_YES, "delete:yes"), ui.button(texts.BTN_CANCEL, "delete:no")]))


@menu.callback_query(F.data.startswith("delete:"))
async def delete_data(callback: CallbackQuery, state: FSMContext, store: Store) -> None:
    await callback.answer()
    if callback.data != "delete:yes":
        await ui.edit(callback, texts.CANCELLED)
        return
    await store.delete_user(callback.from_user.id)
    await state.clear()
    await ui.edit(callback, texts.DELETED)


# --- M2: напоминания и лист ожидания ---
async def join_waitlist(user_id: int, program_id: str, api: ApiClient, store: Store) -> str:
    program = (await api.programs()).get(program_id)
    if not program:
        return texts.PROGRAM_GONE
    if program.status != "closed":
        return texts.WAIT_OPEN_NOW
    user = await store.get_user(user_id)
    user.waitlist.add(program_id)
    await store.save_user(user)
    return texts.WAIT_JOINED.format(program=escape(program.short_title))


@menu.callback_query(F.data.startswith("wait:"))
async def wait(callback: CallbackQuery, api: ApiClient, store: Store) -> None:
    text = await join_waitlist(callback.from_user.id, callback.data.split(":")[1], api, store)
    await callback.answer(unescape(text), show_alert=True)
    if text not in {texts.WAIT_OPEN_NOW, texts.PROGRAM_GONE} and isinstance(callback.message, Message) and callback.message.reply_markup:
        with suppress(TelegramAPIError):  # кнопка уже отмечена
            await callback.message.edit_reply_markup(reply_markup=ui.rename(callback.message.reply_markup, callback.data, texts.PROGRAM_WAITING))


@menu.message(F.text == texts.BTN_REMINDERS)
async def reminders(message: Message, state: FSMContext, api: ApiClient, store: Store) -> None:
    await state.set_state(None)
    text, keyboard = ui.reminders_view(await store.get_user(message.chat.id), await api.programs())
    await message.answer(text, reply_markup=keyboard)


@menu.callback_query(F.data.in_({"reminders", "topics"}))
async def reminders_button(callback: CallbackQuery, api: ApiClient, store: Store) -> None:
    user = await store.get_user(callback.from_user.id)
    await ui.edit(callback, *(ui.topics_view(user) if callback.data == "topics" else ui.reminders_view(user, await api.programs())))
    await callback.answer()


def turn_off(user: User) -> None:
    user.topics, user.frequency, user.waitlist, user.similar, user.offers = set(), None, set(), False, False


@menu.callback_query(F.data == "offer:yes")
@menu.callback_query(F.data.startswith(("sub:", "freq:", "unwait:", "similar:toggle", "offers:toggle", "forget:", "stop:")))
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
    elif action == "similar":
        user.similar = not user.similar
    elif action == "offers":
        user.offers = not user.offers
        note = texts.OFFERS_ON if user.offers else None
    elif action == "forget":
        user.liked, user.disliked = set(), set()
        note = texts.FORGOTTEN
    elif action == "stop":
        turn_off(user)
        note = texts.REMINDERS_STOPPED
    await store.save_user(user)
    # Темы отмечают на отдельном экране, остальное — на главном.
    await ui.edit(callback, *(ui.topics_view(user) if action == "sub" else ui.reminders_view(user, await api.programs())))
    await callback.answer(note)


@menu.callback_query(F.data == "stop")
async def stop_reminders(callback: CallbackQuery, store: Store) -> None:
    user = await store.get_user(callback.from_user.id)
    turn_off(user)
    await store.save_user(user)
    await callback.answer()
    await callback.message.answer(texts.REMINDERS_STOPPED)


@menu.callback_query(F.data.regexp(r"^(dis)?like:\d+$"))
async def react(callback: CallbackQuery, store: Store) -> None:
    action, post_id = callback.data.split(":")
    interesting = action == "like"
    user = await store.get_user(callback.from_user.id)
    first_like = interesting and not user.liked and not user.similar and user.subscribed
    user.react(int(post_id), interesting)
    await store.save_user(user)
    await callback.answer(texts.LIKED if interesting else texts.DISLIKED)
    if isinstance(callback.message, Message) and callback.message.reply_markup:
        with suppress(TelegramAPIError):  # та же кнопка второй раз
            await callback.message.edit_reply_markup(reply_markup=ui.mark_reaction(callback.message.reply_markup, callback.data))
    if first_like:
        await callback.message.answer(texts.OFFER_SIMILAR, reply_markup=ui.rows(
            [ui.button(texts.OFFER_SIMILAR_YES, "similar:on")], [ui.button(texts.OFFER_NO, "similar:no")]))


@menu.callback_query(F.data.in_({"similar:on", "similar:no"}))
async def answer_similar(callback: CallbackQuery, store: Store) -> None:
    enabled = callback.data == "similar:on"
    user = await store.get_user(callback.from_user.id)
    user.similar = enabled
    await store.save_user(user)
    await callback.answer()
    await ui.edit(callback, texts.SIMILAR_ENABLED if enabled else texts.SIMILAR_DECLINED)


# --- Входы в диалоги ---
@menu.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.CANCELLED, reply_markup=ui.menu(message.chat.id))


@menu.callback_query(F.data.startswith("cancel:"))
async def cancel_button(callback: CallbackQuery, state: FSMContext) -> None:
    """Кнопка отменяет только свой диалог: нажатие под старым сообщением не сбивает текущий."""
    await callback.answer()
    if (await state.get_state() or "").startswith(callback.data.removeprefix("cancel:")):
        await state.clear()
        await ui.edit(callback, texts.CANCELLED)
    elif isinstance(callback.message, Message):
        with suppress(TelegramAPIError):
            await callback.message.edit_reply_markup(reply_markup=None)


@menu.message(F.text.in_({texts.BTN_ASK, "Спросить про программы"}))
async def ask_menu(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer(texts.ASK_QUESTION, reply_markup=ui.rows(
        *[[ui.button(q, f"ask:{i}")] for i, q in enumerate(texts.SAMPLE_QUESTIONS)], [ui.button(texts.PROGRAMS_ALL, "programs")]))


@menu.message(F.text.in_({texts.BTN_REVIEW, "Разобрать идею или презентацию"}))
async def review_menu(message: Message, state: FSMContext, api: ApiClient) -> None:
    await state.set_state(None)
    service = await api.ai_service()
    notice = f"\n\n{texts.REVIEW_AI.format(service=service)}" if service else ""
    await message.answer(texts.REVIEW_MENU + notice, reply_markup=ui.rows(
        [ui.button(texts.REVIEW_IDEA_BTN, "review:idea")],
        *[[ui.button(label, f"review:{key}")] for key, label in texts.PITCH_TARGETS.items()]))


@menu.callback_query(F.data.in_({"review:idea", *(f"review:{target}" for target in texts.PITCH_TARGETS)}))
async def choose_review(callback: CallbackQuery, state: FSMContext) -> None:
    target = callback.data.split(":")[1]
    if target in texts.PITCH_TARGETS:
        await state.set_state(Dialog.pitch)
        await state.update_data(target=target)
        await ui.edit(callback, texts.REVIEW_PITCH_ASK, ui.cancel_keyboard(Dialog.pitch.state))
    else:
        await state.set_state(Dialog.idea)
        await ui.edit(callback, texts.REVIEW_IDEA_ASK, ui.cancel_keyboard(Dialog.idea.state))
    await callback.answer()


@menu.message(F.text == texts.BTN_EXPERT)
async def expert_menu(message: Message, state: FSMContext) -> None:
    await state.set_state(Dialog.expert)
    await message.answer(texts.EXPERT_ASK, reply_markup=ui.cancel_keyboard(Dialog.expert.state))


@menu.callback_query(F.data == "expert")
async def expert_button(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await expert_menu(callback.message, state)


@menu.message(F.text.in_({texts.BTN_HUMAN, "Связаться с человеком"}))
async def human_menu(message: Message, state: FSMContext, handoff: Handoff) -> None:
    if not handoff.enabled:
        await state.set_state(None)
        await message.answer(texts.HANDOFF_OFFLINE)
        return
    await state.set_state(Dialog.human)
    await message.answer(texts.HANDOFF_ASK, reply_markup=ui.cancel_keyboard(Dialog.human.state))


@menu.callback_query(F.data == "human")
async def human_button(callback: CallbackQuery, state: FSMContext, handoff: Handoff) -> None:
    await callback.answer()
    await human_menu(callback.message, state, handoff)


# --- M3: разбор. Текст проекта не пишем ни в состояние, ни в историю, ни в логи ---
HEADINGS = ("Рынок", "Конкуренты", "Риски", "Что делать дальше", "Оценки", "Что исправить", "Проверьте")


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
                       title="<b>Разбор идеи</b>", headings=HEADINGS, footer=texts.DEMO if review.demo else "")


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
    scores = [f"{name}: {score:g} из 10" for name, score in review.score_by_criterion.items()]
    blocks = (bullets("Оценки", scores), bullets("Проверьте" if review.demo else "Что исправить", review.fixes))
    await ui.send_long(message, "\n\n".join(filter(None, blocks)) or "Замечаний нет.", ui.rows([ui.button(texts.BTN_EXPERT, "expert")]),
                       title=f"<b>{texts.PITCH_TARGETS[target]}</b>", headings=HEADINGS, footer=texts.DEMO if review.demo else "")


@dialogs.message(Dialog.pitch)
async def pitch_wrong(message: Message) -> None:
    await message.answer(texts.PITCH_WRONG_FILE)


# --- M4: эксперты ---
@dialogs.message(Dialog.expert, F.text)
async def find_expert(message: Message, state: FSMContext, api: ApiClient, store: Store) -> None:
    await state.set_state(None)
    await message.bot.send_chat_action(message.chat.id, "typing")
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
    if reply := small_talk(question):
        await message.answer(reply)
        return
    if len(question) > QUESTION_LIMIT:
        await message.answer(texts.TOO_LONG.format(limit=QUESTION_LIMIT))
        return
    user = await store.get_user(message.chat.id)
    data = await state.get_data()
    history, talk = data.get("history", []), data.get("talk", [])  # только в памяти бота
    await state.update_data(history=[*history, question[:300]][-3:])
    await message.bot.send_chat_action(message.chat.id, "typing")
    answer = await api.ask(question, user.profile, talk)
    await state.update_data(talk=[*talk, (question[:300], "" if answer.needs_handoff else answer.text[:500])][-3:])
    if answer.needs_handoff:
        await store.add_gap(ui.shorten(hide_contacts(question), 200), dt.datetime.now(MOSCOW).date())  # для сводки Офиса, без автора
        sent = await handoff.send(user, question, history)
        await message.answer(texts.HANDOFF_AUTO if sent else texts.NO_ANSWER_OFFLINE,
                             reply_markup=ui.rows([ui.button(texts.PROGRAMS_ALL, "programs")]))
        return
    await ui.send_long(message, answer.text, ui.rows(*[[ui.link(s.title[:60], s.url)] for s in answer.sources[:5]], *ui.HUMAN.inline_keyboard),
                       footer=texts.DEMO if answer.mode == "demo" else texts.SOURCE_HINT)


@menu.callback_query(F.data.in_({f"ask:{i}" for i in range(len(texts.SAMPLE_QUESTIONS))}))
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
    await message.answer(texts.NOT_UNDERSTOOD, reply_markup=ui.menu(message.chat.id))
