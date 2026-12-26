"""Предложения компаний: кому из студентов показать вакансию или задачу. Получают только те, кто сам включил."""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from core.reminders import User
from core.taxonomy import INDUSTRIES, TOPICS

KINDS = {"job": "Вакансия", "internship": "Стажировка", "task": "Задача для команды"}
FORMATS = {"hybrid": "гибрид", "office": "офис", "remote": "удалённо"}
ANY = "any"
SPHERES = {key: TOPICS[key] for key in INDUSTRIES} | {ANY: "Любая сфера"}
OFFERS_SHOWN = 20

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
Optional = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
Block = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=900)]


class OfferDraft(BaseModel):
    """Поля как в обычной вакансии. В больших полях каждая строка — отдельный пункт."""
    company: Line
    title: Line
    kind: Literal["job", "internship", "task"]
    topic: Literal["ai", "gametech", "energytech", "biotech", "fintech", "edtech", "any"]
    students: Line
    work_format: Literal["hybrid", "office", "remote"]
    place: Optional = ""
    schedule: Line
    pay: Optional = ""
    duties: Block
    skills: Block
    terms: Annotated[str, StringConstraints(strip_whitespace=True, max_length=900)] = ""


@dataclass(frozen=True)
class Offer:
    """Кто откликнулся, здесь не храним, только сколько их."""
    id: int
    data: OfferDraft
    date: dt.date
    sent: int = 0
    interested: int = 0


class SentOffer(BaseModel):
    company: str
    title: str
    kind: str
    topic: str
    date: dt.date
    sent: int
    interested: int

    @classmethod
    def of(cls, offer: Offer) -> "SentOffer":
        return cls(company=offer.data.company, title=offer.data.title, kind=KINDS[offer.data.kind], topic=SPHERES[offer.data.topic],
                   date=offer.date, sent=offer.sent, interested=offer.interested)


class OffersPage(BaseModel):
    """Для Офиса только количества: имя студента видно лишь после его «Интересно»."""
    audience: dict[str, int]
    offers: list[SentOffer]


def wants(user: User, topic: str) -> bool:
    return user.offers and (topic == ANY or topic in user.topics or bool(user.profile and user.profile.topic == topic))


def audience(users: Iterable[User]) -> dict[str, int]:
    users = list(users)
    return {topic: sum(wants(u, topic) for u in users) for topic in SPHERES}
