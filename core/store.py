"""Хранилище. На компьютере — файл SQLite, на сервере — PostgreSQL (core/pg_store.py). Идеи и презентации сюда не попадают."""

import datetime as dt
import os
import sqlite3
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import TypeAdapter

from core.models import PostAnalysis
from core.offers import Offer, OfferDraft
from core.reminders import User
from core.security import Vault

GAP_DAYS = 30  # вопросы без ответа храним месяц, без автора
DRAFT_DAYS = 7  # ответ, который сотрудник не добавил в базу знаний, дольше не храним


@dataclass(frozen=True)
class Expert:
    user_id: int
    name: str
    contact: str
    skills: str
    tags: tuple[str, ...]
    industries: tuple[str, ...]
    formats: tuple[str, ...]
    hours: int


@dataclass(frozen=True)
class StoredPost:
    id: int
    text: str
    analysis: PostAnalysis


@dataclass(frozen=True)
class Queued:
    user_id: int
    post_id: int
    kind: str  # weekly или deadline


@dataclass(frozen=True)
class StaffAnswer:
    """Вопрос и ответ сотрудника без данных студента. Навигатор видит только одобренные."""
    id: int
    question: str
    answer: str
    date: dt.date


@dataclass(frozen=True)
class ChannelPost:
    id: int
    date: dt.date
    text: str


class Store(Protocol):
    async def get_user(self, user_id: int) -> User: ...
    async def save_user(self, user: User) -> None: ...
    async def list_users(self) -> list[User]: ...
    async def delete_user(self, user_id: int) -> None: ...
    async def save_expert(self, expert: Expert) -> None: ...
    async def list_experts(self) -> list[Expert]: ...
    async def add_post(self, text: str, analysis: PostAnalysis) -> StoredPost: ...
    async def get_posts(self, ids: Collection[int]) -> dict[int, StoredPost]: ...
    async def claim_post(self, post_id: int) -> bool: ...
    async def enqueue(self, item: Queued, due: float) -> None: ...
    async def due(self, now: float) -> list[Queued]: ...
    async def dequeue(self, item: Queued) -> None: ...
    async def add_answer(self, question: str, answer: str, date: dt.date) -> int: ...
    async def approve_answer(self, answer_id: int) -> bool: ...
    async def delete_answer(self, answer_id: int) -> None: ...
    async def list_answers(self) -> list[StaffAnswer]: ...
    async def save_channel_post(self, post: ChannelPost) -> None: ...
    async def list_channel_posts(self) -> list[ChannelPost]: ...
    async def add_gap(self, question: str, date: dt.date) -> None: ...
    async def list_gaps(self, limit: int) -> list[str]: ...
    async def add_offer(self, data: OfferDraft, date: dt.date) -> Offer: ...
    async def get_offer(self, offer_id: int) -> Offer | None: ...
    async def list_offers(self, limit: int) -> list[Offer]: ...
    async def count_offer(self, offer_id: int, *, sent: int = 0, interested: int = 0) -> None: ...
    async def delete_offer(self, offer_id: int) -> None: ...
    async def close(self) -> None: ...


OFFER_COLUMNS = "id, data, date, sent, interested"
USER, EXPERT = TypeAdapter(User), TypeAdapter(Expert)


async def open_store() -> Store:
    vault = Vault(os.getenv("DATA_KEY", "").strip())
    if url := os.getenv("DATABASE_URL", "").strip():
        from core.pg_store import PostgresStore
        return await PostgresStore.connect(url, vault)
    return SQLiteStore(os.getenv("BOT_DB", "").strip() or "data/bot.sqlite3", vault)


class SQLiteStore:
    def __init__(self, path: str | Path, vault: Vault | None = None) -> None:
        self._vault = vault or Vault()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # Каждая команда сохраняется сразу. Файл открывают и бот, и API: WAL и ожидание не дают им мешать друг другу.
        self._db = sqlite3.connect(path, isolation_level=None, timeout=10)
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS experts (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, analysis TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS queue (
                user_id INTEGER NOT NULL, post_id INTEGER NOT NULL, kind TEXT NOT NULL, due REAL NOT NULL,
                PRIMARY KEY (user_id, post_id));
            CREATE INDEX IF NOT EXISTS queue_due ON queue (due);
            CREATE TABLE IF NOT EXISTS answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, answer TEXT NOT NULL, date TEXT NOT NULL,
                approved INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS channel_posts (id INTEGER PRIMARY KEY, date TEXT NOT NULL, text TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS gaps (id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, date TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS offers (
                id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL, date TEXT NOT NULL,
                sent INTEGER NOT NULL DEFAULT 0, interested INTEGER NOT NULL DEFAULT 0);
        """)

    async def close(self) -> None:
        self._db.close()

    async def get_user(self, user_id: int) -> User:
        row = self._db.execute("SELECT data FROM users WHERE id = ?", (user_id,)).fetchone()
        return USER.validate_json(row[0]) if row else User(user_id)

    async def save_user(self, user: User) -> None:
        self._db.execute("INSERT OR REPLACE INTO users VALUES (?, ?)", (user.id, USER.dump_json(user).decode()))

    async def list_users(self) -> list[User]:
        return [USER.validate_json(row[0]) for row in self._db.execute("SELECT data FROM users ORDER BY id")]

    async def delete_user(self, user_id: int) -> None:
        self._db.execute("DELETE FROM queue WHERE user_id = ?", (user_id,))
        self._db.execute("DELETE FROM experts WHERE id = ?", (user_id,))
        self._db.execute("DELETE FROM users WHERE id = ?", (user_id,))

    async def save_expert(self, expert: Expert) -> None:
        self._db.execute("INSERT OR REPLACE INTO experts VALUES (?, ?)", (expert.user_id, self._vault.seal(EXPERT.dump_json(expert).decode())))

    async def list_experts(self) -> list[Expert]:
        return [EXPERT.validate_json(self._vault.open(row[0])) for row in self._db.execute("SELECT data FROM experts ORDER BY id")]

    async def add_post(self, text: str, analysis: PostAnalysis) -> StoredPost:
        cursor = self._db.execute("INSERT INTO posts (text, analysis) VALUES (?, ?)", (text, analysis.model_dump_json()))
        return StoredPost(cursor.lastrowid, text, analysis)

    async def get_posts(self, ids: Collection[int]) -> dict[int, StoredPost]:
        found = {}
        for post_id in ids:
            row = self._db.execute("SELECT text, analysis FROM posts WHERE id = ?", (post_id,)).fetchone()
            if row:
                found[post_id] = StoredPost(post_id, row[0], PostAnalysis.model_validate_json(row[1]))
        return found

    async def claim_post(self, post_id: int) -> bool:
        """True только один раз: двойное нажатие не отправит рассылку дважды."""
        return self._db.execute("UPDATE posts SET sent = 1 WHERE id = ? AND sent = 0", (post_id,)).rowcount == 1

    async def enqueue(self, item: Queued, due: float) -> None:
        self._db.execute("INSERT OR IGNORE INTO queue VALUES (?, ?, ?, ?)", (item.user_id, item.post_id, item.kind, due))

    async def due(self, now: float) -> list[Queued]:
        return [Queued(*row) for row in self._db.execute(
            "SELECT user_id, post_id, kind FROM queue WHERE due <= ? ORDER BY user_id, post_id", (now,))]

    async def dequeue(self, item: Queued) -> None:
        self._db.execute("DELETE FROM queue WHERE user_id = ? AND post_id = ?", (item.user_id, item.post_id))

    async def add_answer(self, question: str, answer: str, date: dt.date) -> int:
        self._db.execute("DELETE FROM answers WHERE approved = 0 AND date < ?", ((date - dt.timedelta(days=DRAFT_DAYS)).isoformat(),))
        return self._db.execute("INSERT INTO answers (question, answer, date) VALUES (?, ?, ?)", (question, answer, date.isoformat())).lastrowid

    async def approve_answer(self, answer_id: int) -> bool:
        return self._db.execute("UPDATE answers SET approved = 1 WHERE id = ?", (answer_id,)).rowcount == 1

    async def delete_answer(self, answer_id: int) -> None:
        self._db.execute("DELETE FROM answers WHERE id = ?", (answer_id,))

    async def list_answers(self) -> list[StaffAnswer]:
        return [StaffAnswer(row[0], row[1], row[2], dt.date.fromisoformat(row[3])) for row in self._db.execute(
            "SELECT id, question, answer, date FROM answers WHERE approved = 1 ORDER BY id DESC")]

    async def save_channel_post(self, post: ChannelPost) -> None:
        self._db.execute("INSERT OR REPLACE INTO channel_posts VALUES (?, ?, ?)", (post.id, post.date.isoformat(), post.text))

    async def list_channel_posts(self) -> list[ChannelPost]:
        return [ChannelPost(row[0], dt.date.fromisoformat(row[1]), row[2]) for row in self._db.execute(
            "SELECT id, date, text FROM channel_posts ORDER BY id")]

    async def add_gap(self, question: str, date: dt.date) -> None:
        self._db.execute("DELETE FROM gaps WHERE date < ?", ((date - dt.timedelta(days=GAP_DAYS)).isoformat(),))
        self._db.execute("INSERT INTO gaps (question, date) VALUES (?, ?)", (question, date.isoformat()))

    async def list_gaps(self, limit: int) -> list[str]:
        return [row[0] for row in self._db.execute("SELECT question FROM gaps ORDER BY id DESC LIMIT ?", (limit,))]

    async def add_offer(self, data: OfferDraft, date: dt.date) -> Offer:
        cursor = self._db.execute("INSERT INTO offers (data, date) VALUES (?, ?)", (data.model_dump_json(), date.isoformat()))
        return Offer(cursor.lastrowid, data, date)

    async def get_offer(self, offer_id: int) -> Offer | None:
        row = self._db.execute(f"SELECT {OFFER_COLUMNS} FROM offers WHERE id = ?", (offer_id,)).fetchone()
        return self._offer(row) if row else None

    async def list_offers(self, limit: int) -> list[Offer]:
        return [self._offer(row) for row in self._db.execute(f"SELECT {OFFER_COLUMNS} FROM offers ORDER BY id DESC LIMIT ?", (limit,))]

    @staticmethod
    def _offer(row: tuple) -> Offer:
        return Offer(row[0], OfferDraft.model_validate_json(row[1]), dt.date.fromisoformat(row[2]), row[3], row[4])

    async def count_offer(self, offer_id: int, *, sent: int = 0, interested: int = 0) -> None:
        self._db.execute("UPDATE offers SET sent = sent + ?, interested = interested + ? WHERE id = ?", (sent, interested, offer_id))

    async def delete_offer(self, offer_id: int) -> None:
        self._db.execute("DELETE FROM offers WHERE id = ?", (offer_id,))
