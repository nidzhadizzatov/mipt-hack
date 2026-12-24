"""Запуск: python -m bot (API должен быть уже поднят)."""

import asyncio
import logging
import os
import sys

from dotenv import load_dotenv

from bot.api import ApiClient
from bot.run import run_bot
from core.security import internal_key
from core.settings import staff_chat_id
from core.store import open_store


async def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        sys.exit("Нет BOT_TOKEN. Создайте бота у @BotFather и впишите токен в .env")
    api = ApiClient(os.getenv("API_URL", "").strip() or "http://127.0.0.1:8000", key=internal_key(token))
    store = await open_store()
    try:
        await run_bot(token, staff_chat_id(), api, store)
    finally:
        await api.close()
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
