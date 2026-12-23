"""Кому и когда уходит напоминание. Разметку поста даёт M2, здесь только правила доставки."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from core.models import PostAnalysis, PostTags, Profile, Program

Frequency = Literal["instant", "weekly", "deadline"]
_ENROLLMENT = re.compile(r"набор|заявк|регистрац", re.IGNORECASE)


@dataclass
class User:
    id: int
    profile: Profile | None = None
    topics: set[str] = field(default_factory=set)
    frequency: Frequency | None = None
    waitlist: set[str] = field(default_factory=set)

    @property
    def subscribed(self) -> bool:
        return bool(self.topics and self.frequency)


@dataclass
class DeliveryPlan:
    waitlist: list[int] = field(default_factory=list)
    instant: list[int] = field(default_factory=list)
    weekly: list[int] = field(default_factory=list)
    deadline: list[int] = field(default_factory=list)


def opened_programs(text: str, tags: PostTags, programs: list[Program]) -> list[str]:
    """Программы, о наборе на которые сообщает анонс."""
    if tags.type != "announcement" or not _ENROLLMENT.search(text):
        return []
    # «Физтех.Идею+», «Физтех Идея» и «Физтех.Идея» — одна программа: сравниваем без окончания.
    flat = re.sub(r"[^а-яёa-z]", "", text.lower())
    return [p.id for p in programs if re.sub(r"[^а-яёa-z]", "", p.short_title.lower())[:-1] in flat]


def plan_delivery(analysis: PostAnalysis, users: Iterable[User]) -> DeliveryPlan:
    plan = DeliveryPlan()
    opened, topics = set(analysis.opened_program_ids), set(analysis.tags.topics)
    for user in users:
        if user.waitlist & opened:
            plan.waitlist.append(user.id)
        elif (
            user.subscribed
            and user.topics & topics
            and analysis.tags.type == "announcement"
            and analysis.tags.audience != "university_staff"
        ):
            if user.frequency == "deadline" and not any(e.kind == "deadline" for e in analysis.events):
                continue
            getattr(plan, user.frequency).append(user.id)
    return plan
