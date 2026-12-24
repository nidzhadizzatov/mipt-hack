"""То, что навигатор узнаёт на ходу: одобренные ответы сотрудников и новые посты канала.

Бот пишет их в базу, API раз в полминуты перечитывает (follow). Если бот и API работают в одном процессе,
бот обновляет сам (refresh). Модуль навигатора берёт свежую версию через current().
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from core.store import ChannelPost, StaffAnswer, Store

logger = logging.getLogger(__name__)
EVERY = 30


@dataclass(frozen=True)
class LiveKnowledge:
    answers: tuple[StaffAnswer, ...] = ()
    posts: tuple[ChannelPost, ...] = ()


_current = LiveKnowledge()


def current() -> LiveKnowledge:
    return _current


def update(knowledge: LiveKnowledge) -> None:
    global _current
    if knowledge != _current:
        _current = knowledge


async def refresh(store: Store) -> None:
    update(LiveKnowledge(tuple(await store.list_answers()), tuple(await store.list_channel_posts())))


async def follow(connect: Callable[[], Awaitable[Store]], every: float = EVERY) -> None:
    """База может быть недоступна: тогда навигатор работает по сохранённым материалам, а мы пробуем ещё раз."""
    store, broken = None, False
    try:
        while True:
            try:
                store = store or await connect()
                await refresh(store)
                broken = False
            except Exception as error:
                if not broken:  # одна запись в лог на сбой, а не каждые полминуты
                    logger.warning("Live knowledge is not refreshed: %s", type(error).__name__)
                broken = True
            await asyncio.sleep(every)
    finally:
        if store:
            await store.close()
