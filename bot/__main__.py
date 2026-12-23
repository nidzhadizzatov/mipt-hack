"""Запуск: python -m bot (API должен быть уже поднят)."""

import asyncio
import logging
import os
import sys

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats
from dotenv import load_dotenv

from bot.api import ApiClient
from bot.app import build_dispatcher
from bot.store import MemoryStore


async def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        sys.exit("Нет BOT_TOKEN. Создайте бота у @BotFather и впишите токен в .env")
    staff_chat = os.getenv("STAFF_CHAT_ID", "").strip()
    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    api = ApiClient(os.getenv("API_URL", "http://127.0.0.1:8000"))
    dp = build_dispatcher(bot, api, MemoryStore(), int(staff_chat) if staff_chat else None)
    try:
        await bot.set_my_commands(
            [BotCommand(command="start", description="Подобрать программу"), BotCommand(command="expert", description="Стать экспертом ОСП"),
             BotCommand(command="cancel", description="Отменить действие")],
            scope=BotCommandScopeAllPrivateChats())
        await dp.start_polling(bot)
    finally:
        await api.close()


if __name__ == "__main__":
    asyncio.run(main())
