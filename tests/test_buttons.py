"""Кнопки бота: каждая отвечает, повторное, устаревшее и быстрое нажатие ничего не ломает."""

import asyncio

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Chat, InaccessibleMessage, Message, PhotoSize

from backend.app import create_app
from bot import texts
from bot.api import ApiClient
from core.settings import Settings
from tests.conftest import NOW, buttons_of, texts_of

CHAT = Chat(id=1, type="private")
PHOTO = [PhotoSize(file_id="1", file_unique_id="1", width=1, height=1)]
# Под каким сообщением стоит кнопка: под текстом, под картинкой или под таким старым, что Telegram его уже не отдаёт.
MESSAGES = {
    "text": Message(message_id=5, date=NOW, chat=CHAT, text="x"),
    "photo": Message(message_id=5, date=NOW, chat=CHAT, photo=PHOTO, caption="x"),
    "old": InaccessibleMessage(message_id=5, date=0, chat=CHAT),
}


async def press(h, data, message=MESSAGES["text"]):
    return await h._feed(callback_query=dict(
        id="1", from_user=dict(id=1, is_bot=False, first_name="T"), chat_instance="1", data=data, message=message))


def answered(calls):
    return any(type(c).__name__ == "AnswerCallbackQuery" for c in calls)


def expire_presses(h):
    """Нажали, пока бот перезапускался: Telegram больше не принимает ответ на это нажатие."""
    send = h.tg.make_request

    async def make_request(bot, method, timeout=None):
        if type(method).__name__ == "AnswerCallbackQuery":
            raise TelegramBadRequest(method, "query is too old and response timeout expired or query ID is invalid")
        return await send(bot, method, timeout)

    h.tg.make_request = make_request


async def press_everything(h, message=MESSAGES["text"]):
    """Обходит все кнопки, до которых можно дойти от меню, и нажимает каждую дважды подряд."""
    queue, seen = [], set()

    def collect(calls):
        queue.extend(b for b in buttons_of(calls) if b and not b.startswith("http") and b not in seen)

    for text in ("/start", texts.BTN_MATCH, texts.BTN_PROGRAMS, texts.BTN_ASK, texts.BTN_REVIEW, texts.BTN_EXPERT,
                 texts.BTN_REMINDERS, texts.BTN_HUMAN, "/delete", "/expert", "/help"):
        collect(await h.say(text))
    await press(h, "review:idea")
    collect(await h.say("Доставка еды в общежития"))
    while queue:
        data = queue.pop(0)
        if data in seen:
            continue
        seen.add(data)
        for _ in range(2):
            calls = await press(h, data, message)
            assert texts.FAILED not in texts_of(calls), data
            assert answered(calls), data
            collect(calls)
    return seen


@pytest.mark.parametrize("kind", MESSAGES)
def test_every_button_works(harness, kind):
    async def run():
        app = create_app(Settings(internal_key="key"))  # с ключом бота API не ограничивает частоту
        api = ApiClient("http://test", httpx.ASGITransport(app), key="key")
        seen = await press_everything(harness(api=api), MESSAGES[kind])
        assert len(seen) > 60 and {"programs", "human", "expert", "stop:view", "offer:yes"} <= seen, sorted(seen)

    asyncio.run(run())


def test_press_during_restart_still_works(harness):
    async def run():
        h = harness()
        expire_presses(h)
        for data in ("stage:idea", "topic:idea:ai", "programs", "program:fiztekh-idea", "sub:ai", "human"):
            calls = await press(h, data)
            assert calls and texts.FAILED not in texts_of(calls), data
        assert "ai" in (await h.store.get_user(1)).topics

    asyncio.run(run())


@pytest.mark.parametrize("data", ["ask:99", "ask:x", "topic:idea:gone", "topic:gone:ai", "topic:idea", "stage:gone", "program:gone",
                                  "match:gone", "wait:gone", "review:gone", "like:x", "sub:gone", "freq:gone", "gone:1", "gone"])
def test_button_from_an_old_version(harness, data):
    async def run():
        calls = await press(harness(), data)
        assert answered(calls) and texts.FAILED not in texts_of(calls), calls

    asyncio.run(run())


def test_quick_presses_do_not_overwrite_each_other(harness):
    async def run():
        h = harness()
        get_user = h.store.get_user

        async def slow(user_id):
            user = await get_user(user_id)
            await asyncio.sleep(0.02)
            return user

        h.store.get_user = slow
        await asyncio.gather(*(press(h, data) for data in ("sub:ai", "sub:biotech", "freq:weekly", "wait:fiztekh-idea")))
        user = await get_user(1)
        assert user.topics == {"ai", "biotech"} and user.frequency == "weekly" and user.waitlist == {"fiztekh-idea"}

    asyncio.run(run())


def test_double_press_acts_once(harness):
    async def run():
        h = harness()
        before = len(h.tg.calls)
        await asyncio.gather(press(h, "ask:0"), press(h, "ask:0"))
        assert texts_of(h.tg.calls[before:]).count(f"<b>{texts.SAMPLE_QUESTIONS[0]}</b>") == 1
        await press(h, "sub:ai")
        await press(h, "sub:ai")  # не двойное, а два обычных: включил и передумал
        assert not (await h.store.get_user(1)).topics

    asyncio.run(run())
