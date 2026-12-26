import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

from core.security import internal_key
from llm.client import providers

load_dotenv()


def staff_chat_id() -> int | None:
    value = os.getenv("STAFF_CHAT_ID", "").strip()
    return int(value) if value else None


@dataclass(frozen=True)
class Settings:
    mode: str = "demo"
    navigator_module: str = "llm.navigator"
    handoff_threshold: float = 0.6
    bot_username: str = ""
    # Пусто — работает демо-заглушка. Путь к модулю — работает код ML-команды.
    reminder_module: str = ""
    reviewer_module: str = ""
    experts_module: str = ""
    ai_service: str = ""  # куда уходят тексты; показываем пользователю
    internal_key: str = ""  # запросы, которые вправе делать только бот
    bot_token: str = field(default="", repr=False)  # проверяем подпись Telegram в мини-приложении

    @classmethod
    def from_env(cls) -> "Settings":
        # Ключ Qwen включает настоящие модули сам. Явно заданное значение важнее.
        ai = " и ".join(dict.fromkeys(p.name for p in providers()))
        mode = os.getenv("APP_MODE", "").strip() or ("live" if ai else "demo")
        if mode not in {"demo", "live"}:
            raise ValueError("APP_MODE must be demo or live")
        threshold = float(os.getenv("HANDOFF_THRESHOLD", "0.6"))
        if not 0 <= threshold <= 1:
            raise ValueError("HANDOFF_THRESHOLD must be between 0 and 1")
        username = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
        if username and (not username.replace("_", "").isascii() or not username.replace("_", "").isalnum()):
            raise ValueError("BOT_USERNAME must be a Telegram username")
        def module(name: str, default: str) -> str:
            return os.getenv(name, "").strip() or default

        return cls(mode, module("NAVIGATOR_MODULE", "llm.navigator"), threshold, username,
                   module("REMINDER_MODULE", "llm.reminder" if ai else ""), module("REVIEWER_MODULE", "llm.reviewer" if ai else ""),
                   module("EXPERTS_MODULE", "llm.experts" if ai else ""), ai, internal_key(token := os.getenv("BOT_TOKEN", "").strip()), token)
