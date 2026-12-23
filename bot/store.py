"""Хранилище бота. MemoryStore живёт до перезапуска; команда бэкенда заменяет его SQLite с теми же методами."""

from dataclasses import dataclass
from typing import Protocol

from core.reminders import User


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


class Store(Protocol):
    async def get_user(self, user_id: int) -> User: ...
    async def save_user(self, user: User) -> None: ...
    async def list_users(self) -> list[User]: ...
    async def save_expert(self, expert: Expert) -> None: ...
    async def list_experts(self) -> list[Expert]: ...


class MemoryStore:
    def __init__(self) -> None:
        self._users: dict[int, User] = {}
        self._experts: dict[int, Expert] = {}

    async def get_user(self, user_id: int) -> User:
        return self._users.get(user_id) or User(user_id)

    async def save_user(self, user: User) -> None:
        self._users[user.id] = user

    async def list_users(self) -> list[User]:
        return list(self._users.values())

    async def save_expert(self, expert: Expert) -> None:
        self._experts[expert.user_id] = expert

    async def list_experts(self) -> list[Expert]:
        return list(self._experts.values())
