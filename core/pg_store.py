"""То же хранилище, что SQLiteStore, но в PostgreSQL: для сервера и роста нагрузки."""

import datetime as dt
from collections.abc import Collection
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

from core.models import PostAnalysis
from core.offers import Offer, OfferDraft
from core.reminders import User
from core.security import Vault
from core.store import DRAFT_DAYS, EXPERT, GAP_DAYS, OFFER_COLUMNS, USER, ChannelPost, Expert, Queued, StaffAnswer, StoredPost

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id BIGINT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS experts (id BIGINT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS posts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, text TEXT NOT NULL, analysis TEXT NOT NULL, sent BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS queue (
    user_id BIGINT NOT NULL, post_id BIGINT NOT NULL REFERENCES posts (id), kind TEXT NOT NULL, due DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (user_id, post_id));
CREATE INDEX IF NOT EXISTS queue_due ON queue (due);
CREATE TABLE IF NOT EXISTS answers (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, question TEXT NOT NULL, answer TEXT NOT NULL, date DATE NOT NULL,
    approved BOOLEAN NOT NULL DEFAULT FALSE);
CREATE TABLE IF NOT EXISTS channel_posts (id BIGINT PRIMARY KEY, date DATE NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gaps (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, question TEXT NOT NULL, date DATE NOT NULL);
CREATE TABLE IF NOT EXISTS offers (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, data TEXT NOT NULL, date DATE NOT NULL,
    sent INTEGER NOT NULL DEFAULT 0, interested INTEGER NOT NULL DEFAULT 0);
"""
SCHEMA_LOCK = 20261226  # бот и API создают таблицы при запуске, вместе они бы столкнулись


def clean_url(url: str) -> str:
    """Neon добавляет в адрес channel_binding, а asyncpg такой настройки не знает."""
    parts = urlsplit(url)
    return urlunsplit(parts._replace(query=urlencode([(k, v) for k, v in parse_qsl(parts.query) if k != "channel_binding"])))


class PostgresStore:
    def __init__(self, pool: asyncpg.Pool, vault: Vault) -> None:
        self._db, self._vault = pool, vault

    @classmethod
    async def connect(cls, url: str, vault: Vault) -> "PostgresStore":
        # Без кэша запросов: облачные базы ставят перед собой pgbouncer, с ним кэш ломается.
        pool = await asyncpg.create_pool(clean_url(url), min_size=1, max_size=10, command_timeout=15, statement_cache_size=0)
        async with pool.acquire() as connection, connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock($1)", SCHEMA_LOCK)
            await connection.execute(SCHEMA)
        return cls(pool, vault)

    async def close(self) -> None:
        await self._db.close()

    async def get_user(self, user_id: int) -> User:
        data = await self._db.fetchval("SELECT data FROM users WHERE id = $1", user_id)
        return USER.validate_json(data) if data else User(user_id)

    async def save_user(self, user: User) -> None:
        await self._db.execute(
            "INSERT INTO users VALUES ($1, $2) ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data", user.id, USER.dump_json(user).decode())

    async def list_users(self) -> list[User]:
        return [USER.validate_json(row[0]) for row in await self._db.fetch("SELECT data FROM users ORDER BY id")]

    async def delete_user(self, user_id: int) -> None:
        async with self._db.acquire() as connection, connection.transaction():
            await connection.execute("DELETE FROM queue WHERE user_id = $1", user_id)
            await connection.execute("DELETE FROM experts WHERE id = $1", user_id)
            await connection.execute("DELETE FROM users WHERE id = $1", user_id)

    async def save_expert(self, expert: Expert) -> None:
        await self._db.execute(
            "INSERT INTO experts VALUES ($1, $2) ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data",
            expert.user_id, self._vault.seal(EXPERT.dump_json(expert).decode()))

    async def list_experts(self) -> list[Expert]:
        return [EXPERT.validate_json(self._vault.open(row[0])) for row in await self._db.fetch("SELECT data FROM experts ORDER BY id")]

    async def add_post(self, text: str, analysis: PostAnalysis) -> StoredPost:
        post_id = await self._db.fetchval("INSERT INTO posts (text, analysis) VALUES ($1, $2) RETURNING id", text, analysis.model_dump_json())
        return StoredPost(post_id, text, analysis)

    async def get_posts(self, ids: Collection[int]) -> dict[int, StoredPost]:
        rows = await self._db.fetch("SELECT id, text, analysis FROM posts WHERE id = ANY($1::bigint[])", list(ids))
        return {row["id"]: StoredPost(row["id"], row["text"], PostAnalysis.model_validate_json(row["analysis"])) for row in rows}

    async def claim_post(self, post_id: int) -> bool:
        return await self._db.fetchval("UPDATE posts SET sent = TRUE WHERE id = $1 AND NOT sent RETURNING TRUE", post_id) is True

    async def enqueue(self, item: Queued, due: float) -> None:
        await self._db.execute("INSERT INTO queue VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING", item.user_id, item.post_id, item.kind, due)

    async def due(self, now: float) -> list[Queued]:
        return [Queued(*row) for row in await self._db.fetch(
            "SELECT user_id, post_id, kind FROM queue WHERE due <= $1 ORDER BY user_id, post_id", now)]

    async def dequeue(self, item: Queued) -> None:
        await self._db.execute("DELETE FROM queue WHERE user_id = $1 AND post_id = $2", item.user_id, item.post_id)

    async def add_answer(self, question: str, answer: str, date: dt.date) -> int:
        await self._db.execute("DELETE FROM answers WHERE NOT approved AND date < $1", date - dt.timedelta(days=DRAFT_DAYS))
        return await self._db.fetchval("INSERT INTO answers (question, answer, date) VALUES ($1, $2, $3) RETURNING id", question, answer, date)

    async def approve_answer(self, answer_id: int) -> bool:
        return await self._db.fetchval("UPDATE answers SET approved = TRUE WHERE id = $1 RETURNING TRUE", answer_id) is True

    async def delete_answer(self, answer_id: int) -> None:
        await self._db.execute("DELETE FROM answers WHERE id = $1", answer_id)

    async def list_answers(self) -> list[StaffAnswer]:
        return [StaffAnswer(*row) for row in await self._db.fetch("SELECT id, question, answer, date FROM answers WHERE approved ORDER BY id DESC")]

    async def save_channel_post(self, post: ChannelPost) -> None:
        await self._db.execute(
            "INSERT INTO channel_posts VALUES ($1, $2, $3) ON CONFLICT (id) DO UPDATE SET date = EXCLUDED.date, text = EXCLUDED.text",
            post.id, post.date, post.text)

    async def list_channel_posts(self) -> list[ChannelPost]:
        return [ChannelPost(*row) for row in await self._db.fetch("SELECT id, date, text FROM channel_posts ORDER BY id")]

    async def add_gap(self, question: str, date: dt.date) -> None:
        await self._db.execute("DELETE FROM gaps WHERE date < $1", date - dt.timedelta(days=GAP_DAYS))
        await self._db.execute("INSERT INTO gaps (question, date) VALUES ($1, $2)", question, date)

    async def list_gaps(self, limit: int) -> list[str]:
        return [row[0] for row in await self._db.fetch("SELECT question FROM gaps ORDER BY id DESC LIMIT $1", limit)]

    async def add_offer(self, data: OfferDraft, date: dt.date) -> Offer:
        offer_id = await self._db.fetchval("INSERT INTO offers (data, date) VALUES ($1, $2) RETURNING id", data.model_dump_json(), date)
        return Offer(offer_id, data, date)

    async def get_offer(self, offer_id: int) -> Offer | None:
        row = await self._db.fetchrow(f"SELECT {OFFER_COLUMNS} FROM offers WHERE id = $1", offer_id)
        return self._offer(row) if row else None

    async def list_offers(self, limit: int) -> list[Offer]:
        return [self._offer(row) for row in await self._db.fetch(f"SELECT {OFFER_COLUMNS} FROM offers ORDER BY id DESC LIMIT $1", limit)]

    @staticmethod
    def _offer(row: asyncpg.Record) -> Offer:
        return Offer(row["id"], OfferDraft.model_validate_json(row["data"]), row["date"], row["sent"], row["interested"])

    async def count_offer(self, offer_id: int, *, sent: int = 0, interested: int = 0) -> None:
        await self._db.execute("UPDATE offers SET sent = sent + $2, interested = interested + $3 WHERE id = $1", offer_id, sent, interested)

    async def delete_offer(self, offer_id: int) -> None:
        await self._db.execute("DELETE FROM offers WHERE id = $1", offer_id)
