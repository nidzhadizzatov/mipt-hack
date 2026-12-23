"""Клавиатуры, подписи и безопасная отправка сообщений."""

from collections.abc import Collection, Mapping
from html import escape

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup

from bot import texts
from core.models import Profile, Program
from core.reminders import User
from core.taxonomy import INDUSTRIES, TOPICS

STAGES = {"exploring": "Пока нет идеи", "idea": "Есть идея", "prototype": "Команда и прототип", "customers": "Есть клиенты"}
SPHERES = {key: TOPICS[key] for key in INDUSTRIES} | {"other": "Другое"}
MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=texts.BTN_ASK)],
        [KeyboardButton(text=texts.BTN_REVIEW)],
        [KeyboardButton(text=texts.BTN_EXPERT), KeyboardButton(text=texts.BTN_REMINDERS)],
        [KeyboardButton(text=texts.BTN_HUMAN)],
    ],
    resize_keyboard=True, is_persistent=True, input_field_placeholder="Ваш вопрос",
)


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def link(text: str, url: object) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=str(url))


def rows(*items: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(items))


def grid(items: list[InlineKeyboardButton], width: int = 2) -> list[list[InlineKeyboardButton]]:
    return [items[i:i + width] for i in range(0, len(items), width)]


def toggles(prefix: str, options: Mapping[str, str], selected: Collection[str]) -> list[list[InlineKeyboardButton]]:
    return grid([button(f"✓ {label}" if key in selected else label, f"{prefix}:{key}") for key, label in options.items()])


HUMAN = rows([button(texts.BTN_HUMAN, "human")])


def stage_keyboard() -> InlineKeyboardMarkup:
    return rows(*grid([button(label, f"stage:{key}") for key, label in STAGES.items()]))


def sphere_keyboard(stage: str) -> InlineKeyboardMarkup:
    return rows(*grid([button(label, f"topic:{stage}:{key}") for key, label in SPHERES.items()]))


def reminders_view(user: User, programs: Mapping[str, Program]) -> tuple[str, InlineKeyboardMarkup]:
    status = texts.REMINDERS_ON.format(frequency=texts.FREQUENCIES[user.frequency].lower()) if user.subscribed else texts.REMINDERS_OFF
    text = f"{texts.REMINDERS_TITLE}\n\n{status}"
    waiting = [p for p in programs.values() if p.id in user.waitlist]
    if waiting:
        text += "\n\n" + escape(texts.WAITLIST.format(programs=", ".join(p.short_title for p in waiting)))
    keyboard = toggles("sub", TOPICS, user.topics)
    keyboard += [[button(f"✓ {label}" if user.frequency == key else label, f"freq:{key}")] for key, label in texts.FREQUENCIES.items()]
    keyboard += [[button(f"Не ждать: {p.short_title}", f"unwait:{p.id}")] for p in waiting]
    if user.topics or user.frequency or waiting:
        keyboard.append([button(texts.REMINDERS_STOP, "stop")])
    return text, rows(*keyboard)


def profile_line(profile: Profile | None) -> str:
    return f"{STAGES[profile.stage]}, {SPHERES[profile.topic]}" if profile else "не заполнен"


async def send_long(message: Message, text: str, markup=None, title: str = "", footer: str = "") -> None:
    """Обычный текст до 16 000 символов: режем по лимиту Telegram, кнопки ставим под последней частью."""
    parts, limit = [], 3800
    while len(text) > limit:
        cut = max(text.rfind("\n", 0, limit), text.rfind(" ", 0, limit))
        cut = cut if cut > 0 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip()
    parts.append(text)
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        body = (f"{title}\n\n" if title and i == 0 else "") + escape(part) + (f"\n\n{footer}" if footer and last else "")
        await message.answer(body, reply_markup=markup if last else None)


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    if not isinstance(callback.message, Message):
        await callback.bot.send_message(callback.from_user.id, text, reply_markup=markup)
        return
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as error:
        if "not modified" not in str(error):  # повторное нажатие той же кнопки
            raise
