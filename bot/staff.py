"""Служебный чат ОСП: ответы студентам, выгрузка экспертов, тестовый пост."""

import csv
import io
from html import escape

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.filters import BaseFilter, Command, CommandObject
from aiogram.types import BufferedInputFile, Message

from bot import texts, ui
from bot.api import ApiClient
from bot.handoff import Handoff, student_id
from bot.store import Expert, Store
from core.reminders import plan_delivery
from core.taxonomy import TOPICS


class StaffChat(BaseFilter):
    async def __call__(self, message: Message, handoff: Handoff) -> bool:
        return handoff.enabled and message.chat.id == handoff.staff_chat_id


router = Router(name="staff")
router.message.filter(StaffChat())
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
async def chat_id(message: Message) -> None:
    await message.answer(f"<code>{message.chat.id}</code>")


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


@router.message(Command("simulate_post"))
async def simulate_post(message: Message, command: CommandObject, bot: Bot, api: ApiClient, store: Store) -> None:
    text = command.args or texts.SAMPLE_POST
    analysis = await api.analyze_post(text)
    plan = plan_delivery(analysis, await store.list_users())
    failed = 0
    # Лист ожидания получает сообщение первым.
    for title, recipients in ((texts.NOTIFY_WAITLIST, plan.waitlist), (texts.NOTIFY_TOPIC, plan.instant)):
        for user_id in recipients:
            try:
                await bot.send_message(user_id, f"{title}\n\n{escape(text[:3500])}", reply_markup=ui.rows([ui.button(texts.REMINDERS_STOP, "stop")]))
            except TelegramAPIError:
                failed += 1

    def who(ids: list[int]) -> str:
        return f"{len(ids)}" + (f" ({', '.join(f'#u{i}' for i in ids[:20])})" if ids else "")

    topics = ", ".join(TOPICS[t] for t in analysis.tags.topics) or "не определены"
    dates = ", ".join(f"{'дедлайн' if e.kind == 'deadline' else 'событие'} {e.date:%d.%m.%Y}" for e in analysis.events) or "нет"
    lines = [
        "<b>Тестовый пост</b>",
        f"Темы: {topics}",
        f"Даты: {dates}",
        "",
        f"Лист ожидания, получили первыми: {who(plan.waitlist)}",
        f"Подписчики «Сразу»: {who(plan.instant)}",
        f"Попадёт в недельный дайджест: {who(plan.weekly)}",
        f"Напомнить за 3 дня до дедлайна: {who(plan.deadline)}",
    ]
    if failed:
        lines.append(f"Не доставлено: {failed}")
    if analysis.demo:
        lines += ["", texts.DEMO]
    await message.answer("\n".join(lines))


@router.message(F.reply_to_message)
async def reply_to_student(message: Message, bot: Bot) -> None:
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
    await message.reply(texts.REPLY_SENT)


@public.message(Command("admin", "experts", "simulate_post"))
async def staff_only(message: Message) -> None:
    await message.answer(texts.STAFF_ONLY)
