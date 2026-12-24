"""Сайт, API и бот в одном процессе: для бесплатного хостинга, где дают один сервис.

uvicorn backend.hosted:app --host 0.0.0.0 --port 8000
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from backend.app import create_app
from bot.api import ApiClient
from bot.run import run_bot
from core import live
from core.security import internal_key
from core.settings import staff_chat_id
from core.store import open_store

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)
PING_EVERY = 600  # Render усыпляет сервис через 15 минут без посетителей, и бот перестаёт отвечать


async def stay_awake(url: str) -> None:
    async with httpx.AsyncClient(timeout=30) as http:
        while True:
            await asyncio.sleep(PING_EVERY)
            try:
                await http.get(f"{url}/api/health")
            except httpx.HTTPError as error:
                logger.warning("Self ping failed: %s", type(error).__name__)


async def keep_bot(app: FastAPI, store, token: str) -> None:
    """Сломался бот — сайт продолжает работать, причина остаётся в логе."""
    api = ApiClient("http://osp", httpx.ASGITransport(app, raise_app_exceptions=False), key=internal_key(token))
    try:
        await run_bot(token, staff_chat_id(), api, store, handle_signals=False)
    except Exception as error:
        logger.error("Bot stopped: %s", type(error).__name__)
    finally:
        await api.close()


@asynccontextmanager
async def services(app: FastAPI):
    store = await open_store()
    await live.refresh(store)
    jobs = []
    if token := os.getenv("BOT_TOKEN", "").strip():
        jobs.append(asyncio.create_task(keep_bot(app, store, token)))
    if url := os.getenv("RENDER_EXTERNAL_URL", "").strip():
        jobs.append(asyncio.create_task(stay_awake(url)))
    try:
        yield
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        await store.close()


app = create_app(services=services)
