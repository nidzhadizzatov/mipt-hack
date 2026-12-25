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
HISTORY, HINT = "До этого спрашивали:", "Ответьте реплаем, и студент получит ответ."
_QUESTION = re.compile(rf"\AВопрос #u\d+\nПрофиль: [^\n]*\n\n(.+?)(?:\n\n{HISTORY}\n.*)?\n\n{re.escape(HINT)}\Z", re.DOTALL)
_CONTACT = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b|(?<!\w)@\w{4,}|(?<!\d)\+?\d(?:[\s()-]*\d){9,}(?!\d)")


def student_id(text: str | None) -> int | None:
    match = _ADDRESS.match(text or "")
    return int(match[1]) if match else None


def hide_contacts(text: str) -> str:
    return _CONTACT.sub("[контакт]", text)


def student_question(text: str | None) -> str | None:
    """Только сам вопрос, без адреса и профиля. Почту, телефон и ник прячем: вопрос может попасть в базу знаний."""
    match = _QUESTION.match(text or "")
    return hide_contacts(match[1]) if match else None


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
            text += f"\n\n<i>{HISTORY}</i>\n" + "\n".join(f"• {escape(q)}" for q in history)
        text += f"\n\n<i>{HINT}</i>"
        try:
            await self.bot.send_message(self.staff_chat_id, text)
        except TelegramAPIError as error:
            logger.error("Staff chat is unavailable: %s", type(error).__name__)
            return False
        return True
