"""Служебный чат ОСП: ответы студентам, база знаний, эксперты, рассылка новостей."""

import csv
import datetime as dt
import io
import os
from html import escape

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import BaseFilter, Command, CommandObject
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message

from bot import texts, ui
from bot.api import ApiClient, ApiError
from bot.delivery import MOSCOW, POST_LIMIT, Publisher, post_summary
from bot.handoff import Handoff, student_id, student_question
from core import live, office
from core.demo import keyword_tags
from core.matching import rank
from core.security import internal_key, office_code
from core.store import Expert, Store
from core.taxonomy import TOPICS

ANSWERS_SHOWN = 10
MATCHES_SHOWN = 3
APPS_SHOWN = 8  # остальное в файле, иначе сообщение не дочитать


class StaffChat(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery, handoff: Handoff) -> bool:
        message = event.message if isinstance(event, CallbackQuery) else event
        return handoff.enabled and message is not None and message.chat.id == handoff.staff_chat_id


router = Router(name="staff")
router.message.filter(StaffChat())
router.callback_query.filter(StaffChat())
public = Router(name="staff-public")


def experts_csv(experts: list[Expert]) -> bytes:
    def cell(value: object) -> str:
        text = str(value)
        return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text  # Excel не должен исполнять формулы

    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["ФИО", "Контакт", "Компетенции", "Темы", "Отрасли", "Формат", "Часов в месяц"])
    for e in experts:
        writer.writerow(map(cell, (
            e.name, e.contact, e.skills, ", ".join(TOPICS[t] for t in e.tags), ", ".join(TOPICS[t] for t in e.industries),
            ", ".join(texts.FORMATS[f] for f in e.formats), e.hours)))
    return out.getvalue().encode("utf-8-sig")  # BOM, чтобы Excel открыл кириллицу


@public.message(Command("id"))
async def chat_id(message: Message, handoff: Handoff) -> None:
    text = texts.CHAT_ID_STAFF if message.chat.id == handoff.staff_chat_id else texts.CHAT_ID
    await message.answer(text.format(id=message.chat.id))


@router.message(Command("admin"))
async def admin(message: Message) -> None:
    await message.answer(texts.ADMIN_HELP)


@router.message(Command("experts"))
async def export_experts(message: Message, store: Store) -> None:
    experts = await store.list_experts()
    if not experts:
        await message.answer(texts.EXPERTS_EMPTY)
        return
    await message.answer_document(BufferedInputFile(experts_csv(experts), "experts.csv"))


# --- M6: первичный разбор заявок ---
def screening_view(result: office.ScreeningResponse) -> str:
    blocks = [texts.APPS_TITLE.format(total=len(result.items), scored=result.scored)]
    if result.synthetic:
        blocks.append(f"<i>{texts.APPS_SYNTHETIC}</i>")
    for i, item in enumerate(result.items[:APPS_SHOWN], 1):
        score = "" if item.average is None else f" · {item.average:g} из 10"
        lines = [f"<b>{i}. {escape(ui.shorten(item.title, 80))}</b>{score}", escape(ui.shorten(item.summary, 220))]
        if item.flags:
            lines.append("Не хватает: " + escape(", ".join(item.flags).lower()))
        if item.question:
            lines.append("Спросить: " + escape(ui.shorten(item.question, 160)))
        blocks.append("\n".join(filter(None, lines)))
    if not result.scored:
        blocks.append(texts.APPS_NO_SCORES)
    elif result.scored < len(result.items):
        blocks.append(texts.APPS_PARTIAL.format(limit=result.scored))
    return "\n\n".join([*blocks, texts.APPS_NOTE if result.scored else ""]).strip()


async def send_screening(message: Message, api: ApiClient, table: bytes | None) -> None:
    waiting = await message.answer(texts.APPS_WAIT)
    try:
        result = await api.screen_applications(table)
    except ApiError as error:
        await message.answer(escape(error.hint) or texts.APPS_FAILED)
        return
    finally:
        await waiting.delete()
    await message.answer(screening_view(result))
    await message.answer_document(BufferedInputFile(office.to_csv(result.items), "applications.csv"))


@router.message(Command("applications"))
async def applications(message: Message) -> None:
    await message.answer(texts.APPS_ASK, reply_markup=ui.rows([ui.button(texts.APPS_SAMPLE, "apps:sample")]))


@router.callback_query(F.data == "apps:sample")
async def applications_sample(callback: CallbackQuery, api: ApiClient) -> None:
    await callback.answer()
    await send_screening(callback.message, api, None)


@router.message(F.document.file_name.lower().endswith(".csv"))
async def applications_table(message: Message, bot: Bot, api: ApiClient) -> None:
    if (message.document.file_size or 0) > office.MAX_BYTES:
        await message.answer("Файл больше 1 МБ. Разделите таблицу на части.")
        return
    await send_screening(message, api, (await bot.download(message.document, destination=io.BytesIO())).getvalue())


@router.message(Command("stats"))
async def show_stats(message: Message, api: ApiClient, store: Store) -> None:
    s = await office.stats(store, (await api.programs()).values())

    def block(title: str, counts: list[office.Count]) -> str:
        return f"<b>{title}</b>\n" + "\n".join(f"{escape(c.label)}: {c.count}" for c in counts) if counts else ""

    await message.answer("\n\n".join(filter(None, (
        f"<b>Сводка</b>\nЛюдей в боте: {s.users}\nПодписаны на новости: {s.subscribed}\nЭкспертов в базе: {s.experts}\nОтветов в базе знаний: {s.answers}",
        block("Ждут набор", s.waiting), block("Стадии", s.stages), block("Интересы", s.interests),
        "<b>На что бот не ответил</b>\n" + "\n".join(f"• {escape(q)}" for q in s.gaps) if s.gaps else ""))))


@router.message(Command("office"))
async def site_code(message: Message) -> None:
    code = office_code(internal_key(os.getenv("BOT_TOKEN", "").strip()))
    url = ui.app_url() or (os.getenv("RENDER_EXTERNAL_URL", "").strip() or os.getenv("API_URL", "").strip() or "http://127.0.0.1:8000").rstrip("/")
    await message.answer(texts.OFFICE_CODE.format(url=f"{url}/#office", code=code) if code else texts.OFFICE_OFF)


@router.message(Command("match"))
async def match_real_expert(message: Message, command: CommandObject, store: Store, publisher: Publisher) -> None:
    """Подбор по настоящим анкетам. Считается здесь, без ИИ: имена и контакты никуда не уходят."""
    task = (command.args or "").strip()
    if not task:
        await message.answer(texts.MATCH_EMPTY)
        return
    found = rank(task, keyword_tags(task), None, await store.list_experts(), publisher.model)[:MATCHES_SHOWN]
    if not found:
        await message.answer(texts.MATCH_NONE)
        return
    blocks = [texts.MATCH_EXPERT.format(
        name=escape(e.name), contact=escape(e.contact), skills=escape(ui.shorten(e.skills, 300)),
        formats=", ".join(texts.FORMATS[f] for f in e.formats), hours=e.hours) for _, e in found]
    await message.answer("\n\n".join([texts.MATCH_TITLE, *blocks]))


def post_text(message: Message) -> str:
    """Текст поста вместе с адресами, спрятанными под словами: иначе студент потеряет ссылку на регистрацию."""
    text = (message.text or message.caption or "").strip()
    links = [e.url for e in message.entities or message.caption_entities or [] if e.type == "text_link" and e.url]
    return "\n".join([text, *dict.fromkeys(links)]) if text else ""


@router.message(Command("simulate_post"))
async def simulate_post(message: Message, command: CommandObject, api: ApiClient, store: Store, publisher: Publisher) -> None:
    text = (command.args or texts.SAMPLE_POST)[:POST_LIMIT]
    post = await store.add_post(text, await api.analyze_post(text))
    await store.claim_post(post.id)
    plan = await publisher.plan(post, manual=False)
    failed = await publisher.deliver(post, plan, test=True)
    await message.answer(post_summary(texts.POST_TEST, post, plan) + (f"\nНе доставлено: {failed}" if failed else ""))


@router.message(Command("post"))
async def preview_post(message: Message, command: CommandObject, api: ApiClient, store: Store, publisher: Publisher) -> None:
    text = post_text(message)
    text = text[text.index(command.args):] if command.args else post_text(message.reply_to_message) if message.reply_to_message else ""
    if not text:
        await message.answer(texts.POST_EMPTY)
        return
    if len(text) > POST_LIMIT:
        await message.answer(texts.TOO_LONG.format(limit=POST_LIMIT))
        return
    post = await store.add_post(text, await api.analyze_post(text))
    plan = await publisher.plan(post, manual=True)
    body = post_summary(texts.POST_PREVIEW, post, plan)
    if not plan.total:
        await message.answer(f"{body}\n\n{texts.POST_NOBODY}")
        return
    await message.answer(body, reply_markup=ui.rows([ui.button(texts.POST_SEND, f"post:send:{post.id}"), ui.button(texts.POST_CANCEL, f"post:cancel:{post.id}")]))


@router.callback_query(F.data.startswith("post:"))
async def confirm_post(callback: CallbackQuery, store: Store, publisher: Publisher) -> None:
    _, action, post_id = callback.data.split(":")
    if not await store.claim_post(int(post_id)):
        await callback.answer(texts.POST_ALREADY)
        return
    if action != "send":
        await callback.answer()
        await ui.edit(callback, texts.CANCELLED)
        return
    await callback.answer(texts.POST_SENDING)
    post = (await store.get_posts([int(post_id)]))[int(post_id)]
    plan = await publisher.plan(post, manual=True)  # с момента показа подписки могли измениться
    failed = await publisher.deliver(post, plan)
    await ui.edit(callback, post_summary(texts.POST_SENT, post, plan) + (f"\nНе доставлено: {failed}" if failed else ""))


@router.message(F.reply_to_message)
async def reply_to_student(message: Message, bot: Bot, store: Store) -> None:
    question = message.reply_to_message
    # Адрес берём только из сообщений самого бота, иначе его можно подделать.
    target = student_id(question.text) if question.from_user and question.from_user.id == bot.id else None
    if target is None:
        raise SkipHandler
    try:
        if message.text:
            await bot.send_message(target, f"{texts.HANDOFF_REPLY}\n\n{escape(message.text[:3900])}")
        else:
            await bot.send_message(target, texts.HANDOFF_REPLY)
            await message.copy_to(target)
    except TelegramForbiddenError:
        await message.reply(texts.REPLY_FAILED)
        return
    pair = student_question(question.text), (message.text or "").strip()
    if not all(pair):  # фото или файл в базу знаний не положить
        await message.reply(texts.REPLY_SENT)
        return
    answer_id = await store.add_answer(*pair, dt.datetime.now(MOSCOW).date())
    await message.reply(f"{texts.REPLY_SENT}\n\n{texts.ANSWER_OFFER}", reply_markup=ui.rows([ui.button(texts.ANSWER_ADD, f"answer:add:{answer_id}")]))


# --- База знаний навигатора ---
@router.callback_query(F.data.startswith("answer:"))
async def change_answer(callback: CallbackQuery, store: Store) -> None:
    _, action, value = callback.data.split(":")
    answer_id = int(value)
    if action == "add":
        if not await store.approve_answer(answer_id):
            await callback.answer(texts.ANSWER_GONE, show_alert=True)
            return
        await ui.edit(callback, texts.ANSWER_ADDED, ui.rows([ui.button(texts.ANSWER_REMOVE, f"answer:remove:{answer_id}")]))
    else:
        await store.delete_answer(answer_id)
        await ui.edit(callback, *(await answers_view(store) if action == "drop" else (texts.ANSWER_REMOVED, None)))
    await live.refresh(store)
    await callback.answer()


async def answers_view(store: Store) -> tuple[str, InlineKeyboardMarkup | None]:
    answers = await store.list_answers()
    if not answers:
        return texts.ANSWERS_EMPTY, None
    shown = answers[:ANSWERS_SHOWN]
    blocks = [f"<b>{i}. {escape(ui.shorten(a.question, 120))}</b>\n{escape(ui.shorten(a.answer, 200))}" for i, a in enumerate(shown, 1)]
    title = texts.ANSWERS_TITLE.format(total=len(answers))
    return "\n\n".join([title, *blocks]), ui.rows(*ui.grid([ui.button(f"{texts.ANSWER_REMOVE} {i}", f"answer:drop:{a.id}") for i, a in enumerate(shown, 1)]))


@router.message(Command("answers"))
async def list_answers(message: Message, store: Store) -> None:
    text, markup = await answers_view(store)
    await message.answer(text, reply_markup=markup)


@public.message(Command("admin", "answers", "applications", "stats", "office", "experts", "match", "post", "simulate_post"))
async def staff_only(message: Message) -> None:
    await message.answer(texts.STAFF_ONLY)
