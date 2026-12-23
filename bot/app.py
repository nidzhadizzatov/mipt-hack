"""Сборка бота: порядок роутеров задаёт приоритет обработчиков."""

import logging

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ErrorEvent

from bot import expert, staff, student, texts, ui
from bot.api import ApiClient
from bot.handoff import Handoff
from bot.store import Store

logger = logging.getLogger(__name__)


async def on_error(event: ErrorEvent) -> bool:
    # Без текста исключения и сообщения: там может быть вопрос или идея студента.
    logger.error("Update %s failed: %s", event.update.update_id, type(event.exception).__name__)
    callback = event.update.callback_query
    message = callback.message if callback else event.update.message
    try:
        if callback:
            await callback.answer()
    except TelegramAPIError:
        pass  # на кнопку уже ответили
    try:
        if message:
            await message.answer(texts.FAILED, reply_markup=ui.HUMAN if message.chat.type == "private" else None)
    except TelegramAPIError:
        logger.error("Could not report the failure to the user")
    return True


def build_dispatcher(bot: Bot, api: ApiClient, store: Store, staff_chat_id: int | None) -> Dispatcher:
    dp = Dispatcher(api=api, store=store, handoff=Handoff(bot, staff_chat_id))
    dp.include_routers(staff.router, staff.public, student.menu, expert.router, student.dialogs)
    dp.errors.register(on_error)
    return dp
