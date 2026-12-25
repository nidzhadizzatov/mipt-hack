"""Запуск бота вместе с фоновой работой: рассылкой по расписанию и слежением за каналом."""

import asyncio
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramServerError
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat, MenuButtonDefault, MenuButtonWebApp, WebAppInfo

from bot import texts, ui
from bot.api import ApiClient
from bot.app import build_dispatcher
from bot.channel_sync import ChannelSync
from core.store import Store

logger = logging.getLogger(__name__)
RETRY_AFTER = 15

STUDENT_COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="app", description="Программы, подбор и напоминания"),
    BotCommand(command="help", description="Что умеет бот"),
    BotCommand(command="cancel", description="Отменить действие"),
    BotCommand(command="delete", description="Удалить мои данные"),
]
STAFF_COMMANDS = [
    BotCommand(command="applications", description="Разобрать заявки из таблицы"),
    BotCommand(command="stats", description="Сводка: кто чего ждёт и что спрашивают"),
    BotCommand(command="office", description="Код для раздела Офиса на сайте"),
    BotCommand(command="post", description="Разослать новость"),
    BotCommand(command="admin", description="Все команды сотрудника"),
]


async def describe(bot: Bot, staff_chat_id: int | None = None) -> None:
    """Меню команд и текст, который видно до нажатия «Старт». Сбой здесь не должен мешать запуску."""
    try:
        await bot.set_my_commands(STUDENT_COMMANDS, scope=BotCommandScopeAllPrivateChats())
        app = MenuButtonWebApp(text=texts.APP_BUTTON, web_app=WebAppInfo(url=f"{ui.app_url()}/")) if ui.app_url() else MenuButtonDefault()
        await bot.set_chat_menu_button(menu_button=app)
        await bot.set_my_description(texts.ABOUT)
        await bot.set_my_short_description(texts.ABOUT_SHORT)
        if staff_chat_id is not None:
            personal = staff_chat_id > 0  # проверка в одиночку: в личном чате нужны оба набора
            await bot.set_my_commands(STAFF_COMMANDS + STUDENT_COMMANDS * personal, scope=BotCommandScopeChat(chat_id=staff_chat_id))
    except TelegramAPIError as error:
        logger.warning("Could not update the bot profile: %s", type(error).__name__)


async def run_bot(token: str, staff_chat_id: int | None, api: ApiClient, store: Store, *, handle_signals: bool = True) -> None:
    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    dp = build_dispatcher(bot, api, store, staff_chat_id)
    publisher = dp["publisher"]
    jobs = [asyncio.create_task(publisher.run()), asyncio.create_task(ChannelSync(bot, api, store, publisher, staff_chat_id).run())]
    try:
        await describe(bot, staff_chat_id)
        while True:
            try:
                await dp.start_polling(bot, handle_signals=handle_signals, close_bot_session=False)
                return
            except (TelegramNetworkError, TelegramServerError) as error:  # Telegram недоступен в момент запуска
                logger.warning("Telegram is unavailable: %s", type(error).__name__)
                await asyncio.sleep(RETRY_AFTER)
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await bot.session.close()
