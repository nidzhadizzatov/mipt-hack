import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    mode: str = "demo"
    navigator_module: str = "navigator.service"
    handoff_threshold: float = 0.6
    bot_username: str = ""
    # Пусто — работает демо-заглушка. Путь к модулю — работает код ML-команды.
    reminder_module: str = ""
    reviewer_module: str = ""
    experts_module: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        mode = os.getenv("APP_MODE", "demo")
        if mode not in {"demo", "live"}:
            raise ValueError("APP_MODE must be demo or live")
        threshold = float(os.getenv("HANDOFF_THRESHOLD", "0.6"))
        if not 0 <= threshold <= 1:
            raise ValueError("HANDOFF_THRESHOLD must be between 0 and 1")
        username = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
        if username and (not username.replace("_", "").isascii() or not username.replace("_", "").isalnum()):
            raise ValueError("BOT_USERNAME must be a Telegram username")
        return cls(mode, os.getenv("NAVIGATOR_MODULE", "navigator.service"), threshold, username,
                   *(os.getenv(name, "").strip() for name in ("REMINDER_MODULE", "REVIEWER_MODULE", "EXPERTS_MODULE")))
