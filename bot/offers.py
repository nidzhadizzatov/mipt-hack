"""Предложения компаний: сообщение студенту и его ответ. Отправляет их Офис из своего раздела на сайте."""

import logging
from collections.abc import Iterable
from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery

from bot import texts, ui
from bot.delivery import send
from bot.handoff import Handoff
from core.offers import FORMATS, KINDS, SPHERES, Offer
from core.reminders import User
from core.store import Store

logger = logging.getLogger(__name__)
router = Router(name="offers")
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


def offer_text(offer: Offer) -> str:
    o = offer.data
    facts = (("Кого ищем", o.students), ("Формат", ", ".join(filter(None, (FORMATS[o.work_format], o.place)))),
             ("График", o.schedule), ("Оплата", o.pay or "не указана"))
    blocks = [f"<b>{escape(o.title)}</b>\n{escape(o.company)}\n{KINDS[o.kind]} · {SPHERES[o.topic]}",
              "\n".join(f"<b>{name}:</b> {escape(value)}" for name, value in facts)]
    blocks += [f"<b>{name}</b>\n{points(value)}" for name, value in (("Чем заниматься", o.duties), ("Что нужно", o.skills), ("Условия", o.terms)) if value]
    return "\n\n".join(blocks)


def points(text: str) -> str:
    lines = (line.strip(" •-—*\t") for line in text.splitlines())  # свои маркеры списка могли уже поставить
    return "\n".join(f"• {escape(line)}" for line in lines if line)


async def broadcast(bot: Bot, offer: Offer, users: Iterable[User]) -> int:
    """Возвращает, скольким людям сообщение дошло."""
    delivered = 0
    markup = ui.rows([ui.button(texts.DEAL_YES, f"deal:yes:{offer.id}"), ui.button(texts.DEAL_NO, f"deal:no:{offer.id}")],
                     [ui.button(texts.DEAL_OFF, f"deal:off:{offer.id}")])
    for user in users:
        try:
            delivered += await send(bot, user.id, f"{offer_text(offer)}\n\n<i>{texts.OFFER_NOTE}</i>", markup)
        except TelegramAPIError as error:
            logger.warning("Offer %s was not delivered: %s", offer.id, type(error).__name__)
    return delivered


@router.callback_query(F.data.regexp(r"^deal:(yes|no|off):\d+$"))
async def answer_offer(callback: CallbackQuery, store: Store, handoff: Handoff) -> None:
    _, action, value = callback.data.split(":")
    offer, user = await store.get_offer(int(value)), await store.get_user(callback.from_user.id)
    if not offer:
        await callback.answer(texts.BUTTON_OLD, show_alert=True)
        return
    if action == "yes" and offer.id not in user.answered:
        if not await handoff.send_interest(user, offer, callback.from_user):
            await callback.answer(texts.DEAL_FAILED, show_alert=True)
            return
        user.answered.add(offer.id)
        await store.count_offer(offer.id, interested=1)
    elif action == "off":
        user.offers = False
    await store.save_user(user)
    note = {"yes": texts.DEAL_SENT, "no": texts.DEAL_SKIPPED, "off": texts.DEAL_STOPPED}[action]
    await ui.edit(callback, f"{offer_text(offer)}\n\n<b>{note}</b>")
    await callback.answer()
