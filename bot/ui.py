"""Клавиатуры, подписи и безопасная отправка сообщений."""

import os
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

from aiogram.exceptions import TelegramBadRequest, TelegramEntityTooLarge
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo

from bot import texts
from core.models import Profile, Program
from core.office import STAGES
from core.reminders import User
from core.security import app_token, internal_key
from core.taxonomy import INDUSTRIES, TOPICS

IMAGES = Path(__file__).parent / "images"
_uploaded: dict[str, str] = {}  # file_id: картинку загружаем в Telegram один раз

SPHERES = {key: TOPICS[key] for key in INDUSTRIES} | {"other": "Другое"}


def app_url() -> str:
    """Адрес мини-приложения. Telegram открывает только https, поэтому без него всё остаётся в чате."""
    url = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
    return url if url.startswith("https://") else ""


def menu(user_id: int) -> ReplyKeyboardMarkup:
    """Кнопка сразу открывает приложение. Telegram при этом не говорит сайту, кто пришёл, поэтому в адресе личная подпись."""
    first = [KeyboardButton(text=texts.BTN_MATCH), KeyboardButton(text=texts.BTN_REMINDERS)]
    if app_url():
        token = app_token(internal_key(os.getenv("BOT_TOKEN", "").strip()), user_id)
        first = [KeyboardButton(text=texts.BTN_APP, web_app=WebAppInfo(url=f"{app_url()}/?k={token}"))]
    return ReplyKeyboardMarkup(
        keyboard=[first, [KeyboardButton(text=texts.BTN_ASK), KeyboardButton(text=texts.BTN_REVIEW)], [KeyboardButton(text=texts.BTN_HUMAN)]],
        resize_keyboard=True, input_field_placeholder="Ваш вопрос")


def app_rows(view: str = "") -> list[list[InlineKeyboardButton]]:
    if not app_url():
        return []
    return [[InlineKeyboardButton(text=texts.BTN_APP, web_app=WebAppInfo(url=f"{app_url()}/" + (f"?view={view}" if view else "")))]]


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


def cancel_keyboard(state: str) -> InlineKeyboardMarkup:
    return rows([button(texts.BTN_CANCEL, f"cancel:{state}")])


HUMAN = rows([button(texts.BTN_HUMAN, "human")])


def stage_keyboard() -> InlineKeyboardMarkup:
    return rows(*grid([button(label, f"stage:{key}") for key, label in STAGES.items()]))


def sphere_keyboard(stage: str) -> InlineKeyboardMarkup:
    return rows(*grid([button(label, f"topic:{stage}:{key}") for key, label in SPHERES.items()]), [button(texts.BTN_BACK, "stages")])


def reminders_view(user: User, programs: Mapping[str, Program]) -> tuple[str, InlineKeyboardMarkup]:
    if user.subscribed:
        status = texts.REMINDERS_ON.format(frequency=texts.FREQUENCIES[user.frequency].lower())
    elif user.topics:
        status = texts.REMINDERS_NEED_FREQUENCY
    elif user.frequency:
        status = texts.REMINDERS_NEED_TOPICS
    else:
        status = texts.REMINDERS_OFF
    text = f"{texts.REMINDERS_TITLE}\n\n{status}"
    waiting = [p for p in programs.values() if p.id in user.waitlist]
    if waiting:
        text += "\n\n" + escape(texts.WAITLIST.format(programs=", ".join(p.short_title for p in waiting)))
    keyboard = [[button(texts.REMINDERS_TOPICS.format(count=len(user.topics) or "не выбраны"), "topics")]]
    keyboard += [[button(f"✓ {label}" if user.frequency == key else label, f"freq:{key}")] for key, label in texts.FREQUENCIES.items()]
    keyboard.append([button(("✓ " if user.similar else "") + texts.SIMILAR_OPTION, "similar:toggle")])
    keyboard.append([button(("✓ " if user.offers else "") + texts.OFFERS_OPTION, "offers:toggle")])
    keyboard += [[button(f"Не ждать: {p.short_title}", f"unwait:{p.id}")] for p in waiting]
    if user.liked or user.disliked:
        keyboard.append([button(texts.FORGET, "forget:all")])
    if user.topics or user.frequency or user.offers or waiting:
        keyboard.append([button(texts.REMINDERS_STOP, "stop:view")])
    return text, rows(*keyboard)


def topics_view(user: User) -> tuple[str, InlineKeyboardMarkup]:
    return texts.REMINDERS_TOPICS_ASK, rows(*toggles("sub", TOPICS, user.topics), [button(texts.DONE, "reminders")])


def profile_line(profile: Profile | None) -> str:
    return f"{STAGES[profile.stage]}, {SPHERES[profile.topic]}" if profile else "не заполнен"


async def send_long(message: Message, text: str, markup=None, title: str = "", footer: str = "", headings: Collection[str] = ()) -> None:
    """Обычный текст до 16 000 символов: режем по лимиту Telegram, кнопки ставим под последней частью. Строки из headings выделяем."""
    parts, limit = [], 3800
    while len(text) > limit:
        cut = max(text.rfind("\n", 0, limit), text.rfind(" ", 0, limit))
        cut = cut if cut > 0 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip()
    parts.append(text)
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        body = (f"{title}\n\n" if title and i == 0 else "") + "\n".join(f"<b>{escape(line)}</b>" if line in headings else escape(line) for line in part.split("\n")) + (f"\n\n{footer}" if footer and last else "")
        await message.answer(body, reply_markup=markup if last else None)


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    if not isinstance(callback.message, Message):
        await callback.bot.send_message(callback.from_user.id, text, reply_markup=markup)
        return
    if callback.message.photo:  # у фото нет текста, который можно заменить
        await callback.message.answer(text, reply_markup=markup)
        return
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as error:
        if "not modified" not in str(error):  # повторное нажатие той же кнопки
            raise


def rename(markup: InlineKeyboardMarkup, data: str, label: str) -> InlineKeyboardMarkup:
    return rows(*[[button(label, data) if item.callback_data == data else item for item in row] for row in markup.inline_keyboard])


def mark_reaction(markup: InlineKeyboardMarkup, chosen: str) -> InlineKeyboardMarkup:
    """Ставит галочку на нажатой реакции и снимает с противоположной, остальные кнопки не трогает."""
    post_id = chosen.split(":")[1]
    labels = {f"like:{post_id}": texts.LIKE, f"dislike:{post_id}": texts.DISLIKE}

    def mark(item: InlineKeyboardButton) -> InlineKeyboardButton:
        label = labels.get(item.callback_data)
        if not label:
            return item
        number = item.text.split(". ")[0] + ". " if ". " in item.text else ""
        return button(number + ("✓ " if item.callback_data == chosen else "") + label, item.callback_data)

    return rows(*[[mark(item) for item in row] for row in markup.inline_keyboard])


def programs_keyboard(programs: Mapping[str, Program]) -> InlineKeyboardMarkup:
    return rows(*[[button(p.short_title, f"program:{p.id}")] for p in programs.values()])


def pager(prefix: str, keys: Sequence[str], index: int) -> list[InlineKeyboardButton]:
    """Стрелки листают карточки по кругу в одном сообщении."""
    if len(keys) < 2:
        return []
    return [button("‹", f"{prefix}:{keys[index - 1]}"),
            button(texts.COUNTER.format(number=index + 1, total=len(keys)), "noop"),
            button("›", f"{prefix}:{keys[(index + 1) % len(keys)]}")]


@dataclass(frozen=True)
class Card:
    image: str
    caption: str
    markup: InlineKeyboardMarkup


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def program_card(program: Program, text: str, *, waiting: bool, pages: list[InlineKeyboardButton],
                 extra: list[list[InlineKeyboardButton]], title: str = "", footer: str = "") -> Card:
    facts = texts.PROGRAM_FACTS.format(
        audience=escape(program.audience), format=escape(program.format), status=escape(program.status_label))
    blocks = (title, f"<b>{escape(program.title)}</b>", escape(shorten(text, 550)), facts, footer)  # подпись к фото — до 1024
    keyboard = [pages] if pages else []
    if program.status == "closed":
        keyboard.append([button(texts.PROGRAM_WAITING if waiting else texts.PROGRAM_WAIT, f"wait:{program.id}")])
    keyboard.append([link(texts.PROGRAM_SITE, program.source.url)])
    return Card(f"{Path(program.image).stem}.jpg", "\n\n".join(filter(None, blocks)), rows(*keyboard, *extra))


def _photo(name: str) -> str | FSInputFile:
    return _uploaded.get(name) or FSInputFile(IMAGES / name)


def _remember(name: str, sent: object) -> None:
    if isinstance(sent, Message) and sent.photo:
        _uploaded[name] = sent.photo[-1].file_id


async def send_card(message: Message, card: Card, keyboard: ReplyKeyboardMarkup | None = None) -> None:
    """Картинка с подписью. Если Telegram её не принял, текст и кнопки всё равно дойдут."""
    markup = keyboard or card.markup
    if (IMAGES / card.image).is_file():
        try:
            _remember(card.image, await message.answer_photo(_photo(card.image), caption=card.caption, reply_markup=markup))
            return
        except (TelegramBadRequest, TelegramEntityTooLarge):
            _uploaded.pop(card.image, None)
    await message.answer(card.caption, reply_markup=markup)


async def show_card(callback: CallbackQuery, card: Card) -> None:
    """Меняет картинку, текст и кнопки в том же сообщении, чтобы чат не забивался карточками."""
    if not isinstance(callback.message, Message):
        await callback.bot.send_message(callback.from_user.id, card.caption, reply_markup=card.markup)
        return
    if (IMAGES / card.image).is_file():
        try:
            _remember(card.image, await callback.message.edit_media(
                InputMediaPhoto(media=_photo(card.image), caption=card.caption), reply_markup=card.markup))
            return
        except TelegramBadRequest as error:
            if "not modified" in str(error):
                return
            _uploaded.pop(card.image, None)
        except TelegramEntityTooLarge:
            pass
    await send_card(callback.message, card)
