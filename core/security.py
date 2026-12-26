"""Минимальная защита: ограничение частоты запросов, внутренний ключ бота, шифрование данных экспертов."""

import hashlib
import hmac
import logging
import re
import time
from collections import deque

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)
APP_TOKEN_LIFE = 30 * 24 * 3600  # клавиатура живёт в чате долго, а даёт доступ только к своим напоминаниям
INTERNAL_HEADER, OFFICE_HEADER, TELEGRAM_HEADER = "X-Internal-Key", "X-Office-Code", "X-Telegram-Init-Data"


def internal_key(bot_token: str) -> str:
    """Общий секрет бота и API. Выводится из токена, поэтому отдельной настройки не требует, а сам токен по сети не ходит."""
    return hmac.new(bot_token.encode(), b"osp-internal-api", hashlib.sha256).hexdigest() if bot_token else ""


def office_code(key: str) -> str:
    """Код для раздела Офиса на сайте. Сотрудник получает его командой /office в служебном чате."""
    return hmac.new(key.encode(), b"osp-office", hashlib.sha256).hexdigest()[:12] if key else ""


def app_token(key: str, user_id: int, now: float | None = None) -> str:
    """Подпись для кнопки меню: при запуске с неё Telegram не говорит сайту, кто открыл приложение."""
    body = f"k.{user_id}.{int(time.time() if now is None else now)}"
    return f"{body}.{hmac.new(key.encode(), f'osp-app:{body}'.encode(), hashlib.sha256).hexdigest()}" if key else ""


def app_token_user(key: str, token: str, now: float | None = None) -> int | None:
    match = re.fullmatch(r"k\.(\d{1,20})\.(\d{1,12})\.[0-9a-f]{64}", token)
    if not match or not same_key(token, app_token(key, int(match[1]), int(match[2]))):
        return None
    return int(match[1]) if (time.time() if now is None else now) - int(match[2]) < APP_TOKEN_LIFE else None


def same_key(given: str | None, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest((given or "").encode(), expected.encode())


class RateLimit:
    """Не больше limit событий за window секунд на один ключ. Счётчик в памяти процесса."""

    def __init__(self, limit: int, window: float = 60, max_keys: int = 10_000) -> None:
        self.limit, self.window, self.max_keys = limit, window, max_keys
        self._events: dict[object, deque[float]] = {}

    def allow(self, key: object, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        events = self._events.setdefault(key, deque())
        while events and events[0] <= now - self.window:
            events.popleft()
        if len(events) >= self.limit:
            return False
        events.append(now)
        if len(self._events) > self.max_keys:  # поток разных адресов не должен съесть память
            self._events = {k: e for k, e in self._events.items() if e and e[-1] > now - self.window}
        return True


class Vault:
    """Шифрует личные данные экспертов. Без ключа хранит открыто и предупреждает об этом в логе."""

    def __init__(self, key: str = "") -> None:
        self._fernet = Fernet(key) if key else None
        if not key:
            logger.warning("DATA_KEY is empty: expert contacts are stored unencrypted")

    def seal(self, text: str) -> str:
        return self._fernet.encrypt(text.encode()).decode() if self._fernet else text

    def open(self, stored: str) -> str:
        if stored.startswith("{"):  # записано до включения шифрования
            return stored
        if not self._fernet:
            raise RuntimeError("DATA_KEY is required to read expert contacts")
        try:
            return self._fernet.decrypt(stored.encode()).decode()
        except InvalidToken:
            raise RuntimeError("DATA_KEY does not match the stored data") from None
