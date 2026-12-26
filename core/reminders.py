"""Кому и когда уходит напоминание. Разметку поста даёт M2, здесь только правила доставки."""

import datetime as dt
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from core.models import PostAnalysis, PostTags, Profile, Program
from core.relevance import relevance

Frequency = Literal["instant", "weekly", "deadline"]
_ENROLLMENT = re.compile(r"набор|заявк|регистрац", re.IGNORECASE)


@dataclass
class User:
    id: int
    profile: Profile | None = None
    topics: set[str] = field(default_factory=set)
    frequency: Frequency | None = None
    waitlist: set[str] = field(default_factory=set)
    liked: set[int] = field(default_factory=set)      # id постов с ответом «Интересно»
    disliked: set[int] = field(default_factory=set)   # id постов с ответом «Не интересно»
    similar: bool = False                             # присылать похожее и по другим темам
    offers: bool = False                              # присылать задачи и вакансии компаний
    answered: set[int] = field(default_factory=set)   # id предложений, на которые ответил «Интересно»

    @property
    def subscribed(self) -> bool:
        return bool(self.topics and self.frequency)

    def react(self, post_id: int, interesting: bool) -> None:
        chosen, other = (self.liked, self.disliked) if interesting else (self.disliked, self.liked)
        chosen.add(post_id)
        other.discard(post_id)


@dataclass(frozen=True)
class Delivery:
    user_id: int
    reason: Literal["waitlist", "topic", "similar"]
    score: float = 0.0
    similar_to: int | None = None


@dataclass
class DeliveryPlan:
    waitlist: list[Delivery] = field(default_factory=list)
    instant: list[Delivery] = field(default_factory=list)
    weekly: list[Delivery] = field(default_factory=list)
    deadline: list[Delivery] = field(default_factory=list)
    hidden: list[int] = field(default_factory=list)  # тема подходит, но пост похож на неинтересные

    @property
    def total(self) -> int:
        return len(self.waitlist) + len(self.instant) + len(self.weekly) + len(self.deadline)


def opened_programs(text: str, tags: PostTags, programs: list[Program]) -> list[str]:
    """Программы, о наборе на которые сообщает анонс."""
    if tags.type != "announcement" or not _ENROLLMENT.search(text):
        return []
    # «Физтех.Идею+», «Физтех Идея» и «Физтех.Идея» — одна программа: сравниваем без окончания.
    flat = re.sub(r"[^а-яёa-z]", "", text.lower())
    return [p.id for p in programs if re.sub(r"[^а-яёa-z]", "", p.short_title.lower())[:-1] in flat]


def next_deadline(analysis: PostAnalysis, today: dt.date) -> dt.date | None:
    return min((e.date for e in analysis.events if e.kind == "deadline" and e.date >= today), default=None)


def reaches_students(analysis: PostAnalysis, manual: bool) -> bool:
    """Из канала рассылаем только анонсы. Пост, который отправляет сотрудник, уже отобран человеком."""
    return manual or analysis.tags.type == "announcement"


def match_subscriber(user: User, analysis: PostAnalysis, similarity: Mapping[int, float]) -> Delivery | Literal["hidden"] | None:
    """Тема решает, подходит ли пост. Реакции убирают ненужное, а с согласия пользователя добавляют похожее."""
    if not user.subscribed:
        return None
    common = user.topics & set(analysis.tags.topics)
    if analysis.tags.audience == "university_staff" and "university_education" not in common:
        return None  # для сотрудников вузов; студенту — только если он сам выбрал эту тему
    found = relevance(similarity, user.liked, user.disliked)
    if found.unwanted:
        return "hidden" if common else None
    if common:
        return Delivery(user.id, "topic", found.score, found.similar_to)
    if user.similar and found.similar_to is not None:
        return Delivery(user.id, "similar", found.score, found.similar_to)
    return None


def plan_delivery(
    analysis: PostAnalysis, users: Iterable[User], similarity: Mapping[int, float] | None = None,
    *, today: dt.date | None = None, manual: bool = False,
) -> DeliveryPlan:
    plan = DeliveryPlan()
    opened = set(analysis.opened_program_ids)
    deadline = next_deadline(analysis, today or dt.date.today())
    for user in users:
        if user.waitlist & opened:
            plan.waitlist.append(Delivery(user.id, "waitlist"))
            continue
        if not reaches_students(analysis, manual) or (user.frequency == "deadline" and not deadline):
            continue
        match = match_subscriber(user, analysis, similarity or {})
        if match == "hidden":
            plan.hidden.append(user.id)
        elif match:
            getattr(plan, user.frequency).append(match)
    return plan
