"""M7: вопрос студента уходит в служебный чат, реплай сотрудника возвращается студенту."""

import logging
import re
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from bot import ui
from core.reminders import User

logger = logging.getLogger(__name__)
# Адрес ответа хранится в первой строке самого сообщения, поэтому реплаи работают и после перезапуска бота.
_ADDRESS = re.compile(r"\AВопрос #u(\d+)\n")


def student_id(text: str | None) -> int | None:
    match = _ADDRESS.match(text or "")
    return int(match[1]) if match else None


class Handoff:
    def __init__(self, bot: Bot, staff_chat_id: int | None) -> None:
        self.bot, self.staff_chat_id = bot, staff_chat_id

    @property
    def enabled(self) -> bool:
        return self.staff_chat_id is not None

    async def send(self, user: User, question: str, history: list[str]) -> bool:
        if not self.enabled:
            return False
        text = f"Вопрос #u{user.id}\nПрофиль: {ui.profile_line(user.profile)}\n\n{escape(question)}"
        if history:
            text += "\n\n<i>До этого спрашивали:</i>\n" + "\n".join(f"• {escape(q)}" for q in history)
        text += "\n\n<i>Ответьте реплаем, и студент получит ответ.</i>"
        try:
            await self.bot.send_message(self.staff_chat_id, text)
        except TelegramAPIError as error:
            logger.error("Staff chat is unavailable: %s", type(error).__name__)
            return False
        return True
