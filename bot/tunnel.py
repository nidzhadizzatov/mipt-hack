"""Бот с мини-приложением на своём компьютере: python -m bot.tunnel

Telegram открывает приложения только по https. Бесплатный туннель Cloudflare даёт такой адрес для сайта с порта 8000.
Адрес новый при каждом запуске, поэтому бот узнаёт его здесь. Не вышло с туннелем — бот работает и без приложения.
"""

import asyncio
import logging
import os
import re
import shutil
from pathlib import Path

from bot.__main__ import main

logger = logging.getLogger(__name__)
LOCAL = Path(__file__).resolve().parents[1] / "tools" / "cloudflared.exe"
WAIT = 60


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
    logger.error("Tunnel is closed: restart python -m bot.tunnel")


async def run() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    program = str(LOCAL) if LOCAL.is_file() else shutil.which("cloudflared")
    process = job = None
    try:
        if program:
            process = await asyncio.create_subprocess_exec(
                program, "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", "http://127.0.0.1:8000",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            try:
                url = await asyncio.wait_for(public_url(process), WAIT)
                job = asyncio.create_task(drain(process))
                os.environ["WEBAPP_URL"] = url
                logger.info("Mini app: %s", url)
            except (TimeoutError, RuntimeError) as error:
                logger.error("No tunnel, the bot works without the app: %s", type(error).__name__)
        else:
            logger.error("cloudflared is not found, the bot works without the app")
        await main()
    finally:
        if process and process.returncode is None:
            process.terminate()
            await process.wait()
        if job:
            job.cancel()


if __name__ == "__main__":
    asyncio.run(run())
