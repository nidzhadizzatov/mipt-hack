"""Сборка бота: порядок роутеров задаёт приоритет обработчиков."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any
from weakref import WeakValueDictionary

from aiogram import BaseMiddleware, Bot, Dispatcher, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.methods import AnswerCallbackQuery
from aiogram.types import CallbackQuery, ErrorEvent, Message

from bot import expert, offers, staff, student, texts, ui
from bot.api import ApiClient
from bot.delivery import Publisher
from bot.handoff import Handoff
from core.store import Store
from core.security import RateLimit

logger = logging.getLogger(__name__)
MESSAGES_PER_MINUTE = 20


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


class Throttle(BaseMiddleware):
    """Один человек не должен забрать весь лимит модели. Предупреждаем один раз, дальше молчим."""

    def __init__(self, limit: int = MESSAGES_PER_MINUTE) -> None:
        self.messages, self.warnings = RateLimit(limit), RateLimit(1)

    async def __call__(self, handler: Callable[[Message, dict[str, Any]], Awaitable[Any]], event: Message, data: dict[str, Any]) -> Any:
        if event.chat.type != ChatType.PRIVATE or self.messages.allow(event.chat.id):
            return await handler(event, data)
        if self.warnings.allow(event.chat.id):
            await event.answer(texts.TOO_OFTEN)


class Presses(BaseMiddleware):
    """Нажатия одного человека выполняем по очереди, иначе второе сохранит настройки без первого.
    Та же кнопка, нажатая ещё раз до конца работы, — это двойное нажатие: второй раз не выполняем."""

    def __init__(self) -> None:
        self.locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()
        self.running: set[tuple] = set()

    async def __call__(self, handler: Callable[[CallbackQuery, dict[str, Any]], Awaitable[Any]], event: CallbackQuery, data: dict[str, Any]) -> Any:
        press = event.from_user.id, event.message and event.message.message_id, event.data
        if press in self.running:
            await event.answer()
            return
        self.running.add(press)
        try:
            lock = self.locks.setdefault(event.from_user.id, asyncio.Lock())
            async with lock:
                return await handler(event, data)
        finally:
            self.running.discard(press)


async def allow_late_answers(make_request, bot: Bot, method):
    """Кнопку нажали, пока бот перезапускался: ответить на нажатие уже нельзя, но выполнить его нужно."""
    try:
        return await make_request(bot, method)
    except TelegramBadRequest:
        if isinstance(method, AnswerCallbackQuery):
            return True
        raise


async def old_button(callback: CallbackQuery) -> None:
    await callback.answer(texts.BUTTON_OLD, show_alert=True)


def build_dispatcher(bot: Bot, api: ApiClient, store: Store, staff_chat_id: int | None) -> Dispatcher:
    dp = Dispatcher(api=api, store=store, handoff=Handoff(bot, staff_chat_id), publisher=Publisher(bot, store))
    bot.session.middleware(allow_late_answers)
    dp.message.outer_middleware(Throttle())
    dp.callback_query.outer_middleware(Presses())
    leftovers = Router(name="leftovers")  # кнопки, которых в этой версии бота уже нет
    leftovers.callback_query.register(old_button)
    dp.include_routers(staff.router, staff.public, student.menu, offers.router, expert.router, student.dialogs, leftovers)
    dp.errors.register(on_error)
    return dp
