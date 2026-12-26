"""Бот с мини-приложением на своём компьютере: python -m bot.tunnel

Telegram открывает приложения только по https. Бесплатный туннель Cloudflare даёт такой адрес для сайта с порта 8000.
Адрес новый при каждом запуске, поэтому бот узнаёт его здесь. Не вышло с туннелем — бот работает и без приложения.
После обрыва сети Cloudflare забывает адрес, тогда открываем новый. Старым кнопкам в чатах после этого нужен /start.
"""

import asyncio
import logging
import os
import re
import shutil
from pathlib import Path

import httpx
from aiogram import Bot

from bot.__main__ import main
from bot.run import describe
from core.settings import staff_chat_id

logger = logging.getLogger(__name__)
LOCAL = Path(__file__).resolve().parents[1] / "tools" / "cloudflared.exe"
WAIT, ATTEMPTS = 40, 3  # Cloudflare иногда не выдаёт адрес с первого раза
METRICS = "127.0.0.1:20250"
CHECK_EVERY, FAILURES = 20, 4  # короткий обрыв туннель переживает сам, поэтому ждём больше минуты


async def public_url(process: asyncio.subprocess.Process) -> str:
    """Адрес печатается раньше, чем туннель подключился, поэтому ждём обе строки.
    Сами адрес не открываем: местный DNS или VPN может его не знать, а телефон откроет."""
    url = ""
    while line := (await process.stderr.readline()).decode(errors="replace"):
        if found := re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line):
            url = found[0]
        if url and "Registered tunnel connection" in line:
            return url
    raise RuntimeError("cloudflared stopped")


async def drain(process: asyncio.subprocess.Process) -> None:
    while await process.stderr.readline():  # иначе переполнится буфер и туннель встанет
        pass


async def stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.terminate()
        await process.wait()


async def open_tunnel(program: str) -> tuple[asyncio.subprocess.Process, str] | None:
    for attempt in range(1, ATTEMPTS + 1):
        process = await asyncio.create_subprocess_exec(
            program, "tunnel", "--no-autoupdate", "--protocol", "http2", "--metrics", METRICS, "--url", "http://127.0.0.1:8000",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try:
            return process, await asyncio.wait_for(public_url(process), WAIT)
        except (TimeoutError, RuntimeError) as error:
            logger.warning("No tunnel, attempt %s of %s: %s", attempt, ATTEMPTS, type(error).__name__)
            await stop(process)
        except asyncio.CancelledError:
            await stop(process)
            raise
    return None


async def alive() -> bool:
    try:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            return (await client.get(f"http://{METRICS}/ready")).status_code == 200
    except httpx.HTTPError:
        return False


async def announce(url: str) -> None:
    os.environ["WEBAPP_URL"] = url  # новые кнопки бот берёт отсюда, кнопку меню обновляем сами
    logger.info("Mini app: %s", url)
    async with Bot(os.getenv("BOT_TOKEN", "").strip()) as bot:
        await describe(bot, staff_chat_id())


async def keep(program: str, process: asyncio.subprocess.Process | None) -> None:
    """Следит за туннелем и открывает новый, если адрес перестал работать или сети не было при запуске."""
    reader = asyncio.create_task(drain(process)) if process else None
    failures = 0 if process else FAILURES
    try:
        while True:
            await asyncio.sleep(CHECK_EVERY)
            failures = 0 if await alive() else failures + 1
            if failures < FAILURES:
                continue
            logger.warning("There is no tunnel, opening a new one")
            if process:
                await stop(process)
            if tunnel := await open_tunnel(program):  # сети ещё нет — попробуем на следующем круге
                process, url = tunnel
                reader, failures = asyncio.create_task(drain(process)), 0
                await announce(url)
    finally:
        if process:
            reader.cancel()
            await stop(process)


async def run() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    program = str(LOCAL) if LOCAL.is_file() else shutil.which("cloudflared")
    tunnel = await open_tunnel(program) if program else None
    if not tunnel:
        logger.error("The bot works without the app: %s", "no address yet, will try again" if program else "cloudflared is not found")
        if not program:
            await main()
            return
    process, url = tunnel or (None, "")
    job = asyncio.create_task(keep(program, process))
    if url:
        os.environ["WEBAPP_URL"] = url
        logger.info("Mini app: %s", url)
    try:
        await main()
    finally:
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(run())
