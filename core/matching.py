"""Отбор экспертов под задачу без модели: общие темы и близость текста. Модель потом выбирает лучших и объясняет."""

from collections.abc import Collection, Iterable, Sequence
from typing import Protocol, TypeVar

from core.relevance import TextSimilarity

TAG_WEIGHT = 0.3  # на eval/experts.py значения от 0 до 1 дают один результат, выбрано среднее


class HasSkills(Protocol):
    @property
    def skills(self) -> str: ...
    @property
    def tags(self) -> Sequence[str]: ...


E = TypeVar("E", bound=HasSkills)


def rank(task: str, asked: Collection[str], sphere: str | None, experts: Iterable[E], model: TextSimilarity) -> list[tuple[float, E]]:
    """asked — темы самой задачи, sphere — сфера проекта студента: она важна меньше, чем просьба."""
    vector = model.vector(task)
    scored = []
    for expert in experts:
        role = getattr(expert, "role", "")
        score = model.cosine(vector, model.vector(f"{role} {role} {expert.skills}"))
        score += TAG_WEIGHT * len(set(asked) & set(expert.tags)) / max(1, len(asked))
        if sphere in expert.tags:
            score += TAG_WEIGHT / 3
        if score > 0:
            scored.append((score, expert))
    return sorted(scored, key=lambda pair: pair[0], reverse=True)
