import datetime as dt

import httpx
import pytest
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.types import Chat, File, Message, Update, User

from backend.app import create_app
from bot import expert, offers, staff as staff_module, student
from bot.api import ApiClient
from bot.app import build_dispatcher
from core.store import SQLiteStore
from core.settings import Settings

STAFF = -1001
NOW = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc)


class FakeTelegram(BaseSession):
    """Записывает запросы к Telegram вместо отправки."""

    def __init__(self):
        super().__init__()
        self.calls = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if type(method).__name__ in {"SendMessage", "EditMessageText", "SendDocument"}:
            text = getattr(method, "text", None)
            return Message(message_id=len(self.calls), date=NOW, chat=Chat(id=method.chat_id, type="private"), text=text).as_(bot)
        if type(method).__name__ == "GetFile":
            return File(file_id="1", file_unique_id="1", file_path="pitch.pdf")
        return True

    async def stream_content(self, *args, **kwargs):
        yield b"%PDF-1.4 demo"

    async def close(self):
        pass


class Harness:
    def __init__(self, staff=STAFF, api=None):
        self.tg = FakeTelegram()
        self.bot = Bot("42:TEST", session=self.tg, default=DefaultBotProperties(parse_mode="HTML"))
        self.store = SQLiteStore(":memory:")
        self.api = api or ApiClient("http://test", httpx.ASGITransport(create_app(Settings())))
        # Роутеры — синглтоны модулей; в тестах диспетчеров несколько, поэтому отвязываем их от прошлого.
        for router in (staff_module.router, staff_module.public, student.menu, student.dialogs, expert.router, offers.router):
            router._parent_router = None
        self.dp = build_dispatcher(self.bot, self.api, self.store, staff)
        self.n = 0

    async def _feed(self, **kwargs):
        self.n += 1
        start = len(self.tg.calls)
        await self.dp.feed_update(self.bot, Update(update_id=self.n, **kwargs))
        return self.tg.calls[start:]

    async def say(self, text=None, user=1, chat=None, **kwargs):
        chat = chat or user
        return await self._feed(message=Message(
            message_id=1000 + self.n, date=NOW, text=text, from_user=User(id=user, is_bot=False, first_name="T"),
            chat=Chat(id=chat, type="private" if chat > 0 else "supergroup"), **kwargs))

    async def tap(self, data, user=1, chat=None, markup=None):
        chat = chat or user
        message = Message(message_id=5, date=NOW, chat=Chat(id=chat, type="private" if chat > 0 else "supergroup"), text="x", reply_markup=markup)
        return await self._feed(callback_query=dict(
            id="1", from_user=User(id=user, is_bot=False, first_name="T"), chat_instance="1", data=data, message=message))


def texts_of(calls):
    found = []
    for c in calls:
        if type(c).__name__ in {"SendMessage", "EditMessageText"}:
            found.append(c.text)
        elif type(c).__name__ == "SendPhoto":
            found.append(c.caption)
        elif type(c).__name__ == "EditMessageMedia":
            found.append(c.media.caption)
    return found


def buttons_of(calls):
    found = []
    for call in calls:
        markup = getattr(call, "reply_markup", None)
        for row in getattr(markup, "inline_keyboard", []) or []:
            found += [b.callback_data or b.url for b in row]
    return found


@pytest.fixture
def harness():
    return Harness
