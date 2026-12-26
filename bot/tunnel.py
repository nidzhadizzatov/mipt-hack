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
WAIT, ATTEMPTS = 40, 3  # Cloudflare иногда не выдаёт адрес с первого раза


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


async def stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        process.terminate()
        await process.wait()


async def open_tunnel(program: str) -> tuple[asyncio.subprocess.Process, str] | None:
    for attempt in range(1, ATTEMPTS + 1):
        process = await asyncio.create_subprocess_exec(
            program, "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", "http://127.0.0.1:8000",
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


async def run() -> None:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    program = str(LOCAL) if LOCAL.is_file() else shutil.which("cloudflared")
    tunnel = await open_tunnel(program) if program else None
    if not tunnel:
        logger.error("The bot works without the app: %s", "Cloudflare gave no address" if program else "cloudflared is not found")
        await main()
        return
    process, url = tunnel
    job = asyncio.create_task(drain(process))
    os.environ["WEBAPP_URL"] = url
    logger.info("Mini app: %s", url)
    try:
        await main()
    finally:
        await stop(process)
        job.cancel()


if __name__ == "__main__":
    asyncio.run(run())
