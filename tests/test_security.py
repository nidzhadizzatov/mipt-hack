import asyncio
import datetime as dt
import os
import sqlite3

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app import AI_REQUESTS_PER_MINUTE, create_app
from bot import texts
from bot.app import MESSAGES_PER_MINUTE
from core.store import DRAFT_DAYS, ChannelPost, Expert, Queued, SQLiteStore, StaffAnswer
from core.models import PostAnalysis, PostTags
from core.reminders import User
from core.security import INTERNAL_HEADER, RateLimit, Vault, internal_key
from core.settings import Settings
from tests.conftest import texts_of

EXPERT = Expert(1, "Анна Пример", "@anna", "ML", ("ai",), ("ai",), ("mentor",), 5)
ANALYSIS = PostAnalysis(tags=PostTags(), events=[], opened_program_ids=[], demo=True)
POSTGRES = os.getenv("TEST_DATABASE_URL")  # отдельная пустая база, тест её очищает


async def open_store(kind, key):
    if kind == "sqlite":
        return SQLiteStore(":memory:", Vault(key))
    from core.pg_store import PostgresStore
    store = await PostgresStore.connect(POSTGRES, Vault(key))
    await store._db.execute("TRUNCATE users, experts, posts, queue, answers, channel_posts")
    return store


@pytest.mark.parametrize("kind", ["sqlite", pytest.param("postgres", marks=pytest.mark.skipif(not POSTGRES, reason="нет TEST_DATABASE_URL"))])
def test_stores_behave_the_same(kind):
    async def run():
        store = await open_store(kind, Fernet.generate_key().decode())
        assert await store.get_user(1) == User(1)
        user = User(1, topics={"ai"}, frequency="weekly", waitlist={"x"}, liked={3})
        await store.save_user(User(1))
        await store.save_user(user)
        big = User(9_000_000_000)  # id в Telegram давно больше 32 бит
        await store.save_user(big)
        assert await store.list_users() == [user, big]
        await store.save_expert(EXPERT)
        assert await store.list_experts() == [EXPERT]

        first, second = await store.add_post("'; DROP TABLE users; --", ANALYSIS), await store.add_post("b", ANALYSIS)
        assert await store.get_posts([first.id, second.id, 10**6]) == {first.id: first, second.id: second}
        assert await store.get_posts(set()) == {}
        assert sorted(await asyncio.gather(*(store.claim_post(first.id) for _ in range(5)))) == [False] * 4 + [True]

        await store.enqueue(Queued(1, first.id, "weekly"), 10.0)
        await store.enqueue(Queued(1, first.id, "weekly"), 99.0)
        await store.enqueue(Queued(big.id, second.id, "deadline"), 20.0)
        assert await store.due(15) == [Queued(1, first.id, "weekly")]
        await store.dequeue(Queued(1, first.id, "weekly"))
        assert await store.due(30) == [Queued(big.id, second.id, "deadline")]
        await store.delete_user(big.id)
        await store.delete_user(1)
        assert not await store.list_users() and not await store.list_experts() and not await store.due(30)

        old, day = dt.date(2026, 12, 1), dt.date(2026, 12, 24)
        draft, kept = await store.add_answer("черновик", "x", old), await store.add_answer("a", "b", old)
        assert await store.approve_answer(kept) and not await store.list_answers() == []
        fresh = await store.add_answer("в", "г", day)  # заодно удаляет старые неодобренные
        assert (day - old).days > DRAFT_DAYS and not await store.approve_answer(draft)
        assert await store.list_answers() == [StaffAnswer(kept, "a", "b", old)]
        assert await store.approve_answer(fresh) and [a.id for a in await store.list_answers()] == [fresh, kept]
        await store.delete_answer(kept)
        assert [a.id for a in await store.list_answers()] == [fresh]

        await store.save_channel_post(ChannelPost(2, day, "б"))
        await store.save_channel_post(ChannelPost(1, old, "а"))
        await store.save_channel_post(ChannelPost(2, day, "исправлено"))
        assert await store.list_channel_posts() == [ChannelPost(1, old, "а"), ChannelPost(2, day, "исправлено")]
        await store.close()
    asyncio.run(run())


def test_expert_contacts_are_encrypted_on_disk(tmp_path):
    key, path = Fernet.generate_key().decode(), tmp_path / "bot.sqlite3"

    async def write():
        store = SQLiteStore(path, Vault(key))
        await store.save_expert(EXPERT)
        await store.close()
    asyncio.run(write())
    with sqlite3.connect(path) as raw:
        assert "@anna" not in raw.execute("SELECT data FROM experts").fetchone()[0]
    with pytest.raises(RuntimeError):
        asyncio.run(SQLiteStore(path, Vault(Fernet.generate_key().decode())).list_experts())
    assert Vault(key).open('{"old": 1}') == '{"old": 1}'


def test_rate_limit_window():
    limit = RateLimit(2, window=60)
    assert [limit.allow("a", t) for t in (0, 1, 2, 61)] == [True, True, False, True]
    assert limit.allow("b", 2)


def test_api_limits_visitors_but_not_the_bot():
    key = internal_key("42:TEST")
    client = TestClient(create_app(Settings(internal_key=key)))
    codes = [client.post("/api/chat", json={"question": "грант"}).status_code for _ in range(AI_REQUESTS_PER_MINUTE + 1)]
    assert codes == [200] * AI_REQUESTS_PER_MINUTE + [429]
    assert client.post("/api/chat", json={"question": "грант"}, headers={INTERNAL_HEADER: key}).status_code == 200
    assert client.get("/api/programs").status_code == 200


def test_internal_methods_need_the_key():
    key = internal_key("42:TEST")
    client = TestClient(create_app(Settings(internal_key=key)))
    for headers, code in (({}, 403), ({INTERNAL_HEADER: "x"}, 403), ({INTERNAL_HEADER: key}, 200)):
        assert client.post("/api/posts/analyze", json={"text": "грант"}, headers=headers).status_code == code
    assert "42:TEST" not in key and internal_key("") == ""


def test_big_request_and_headers():
    client = TestClient(create_app(Settings()))
    response = client.post("/api/chat", content=b"x" * 70_000)
    assert response.status_code == 413 and "frame-ancestors 'self'" in response.headers["Content-Security-Policy"]


def test_flood_is_stopped_with_one_warning(harness):
    async def run():
        h = harness()
        answers = [texts_of(await h.say("/help")) for _ in range(MESSAGES_PER_MINUTE + 3)]
        assert answers[-3:] == [[texts.TOO_OFTEN], [], []]
        assert texts_of(await h.say("/help", user=2)) == [texts.HELP]
    asyncio.run(run())


def test_person_can_delete_everything(harness):
    async def run():
        h = harness()
        await h.tap("sub:ai")
        await h.store.save_expert(EXPERT)
        assert texts_of(await h.say("/delete")) == [texts.DELETE_ASK]
        assert texts_of(await h.tap("delete:no")) == [texts.CANCELLED] and await h.store.list_users()
        assert texts_of(await h.tap("delete:yes")) == [texts.DELETED]
        assert not await h.store.list_users() and not await h.store.list_experts()
    asyncio.run(run())


def test_app_button_token():
    from core.security import APP_TOKEN_LIFE, app_token, app_token_user
    token = app_token("key", 7, now=1000)
    assert app_token_user("key", token, now=1001) == 7
    assert app_token_user("key", token.replace("k.7.", "k.8."), now=1001) is None and app_token_user("other", token, now=1001) is None
    assert app_token_user("key", token, now=1001 + APP_TOKEN_LIFE) is None and app_token_user("", "k.7.1000." + "0" * 64) is None
