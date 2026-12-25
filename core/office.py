"""Инструменты Офиса: таблица заявок (M6) и сводка по боту. Заявки нигде не сохраняем."""

import csv
import io
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path

from pydantic import BaseModel, Field

from core.models import Program
from core.store import Store
from core.taxonomy import INDUSTRIES, TOPICS

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "synthetic" / "applications.csv"
MAX_BYTES, MAX_ROWS = 1024 * 1024, 500
CRITERIA = ("Соответствие треку", "Потенциал", "Опыт команды")
SHORT = 120  # символов: по такому описанию проект не понять
GAPS_SHOWN = 10
# Столбцы узнаём по словам в заголовке: в выгрузках из форм они называются по-разному.
COLUMNS = {
    "title": r"назван|проект(?!а\b)|project",
    "description": r"описан|суть|иде[яи]|проблем|решени",
    "team": r"команд|участник|опыт",
    "track": r"трек|направлен|сфер",
    "pitch": r"презентац|pitch|deck",
}
_PERSONAL = re.compile(r"фио|имя|фамил|почт|mail|телефон|telegram|телеграм|контакт|отметка времени", re.IGNORECASE)


class Application(BaseModel):
    number: int
    title: str
    description: str = ""
    team: str = ""
    track: str = ""
    pitch: str = ""


class Screening(BaseModel):
    number: int
    title: str
    summary: str = ""
    track: str = ""
    scores: dict[str, int] = Field(default_factory=dict)  # пусто — нейросеть заявку не оценила
    average: float | None = None
    flags: list[str] = Field(default_factory=list)
    question: str = ""


class ScreeningResponse(BaseModel):
    items: list[Screening]
    scored: int
    synthetic: bool = False


class Count(BaseModel):
    label: str
    count: int


class Stats(BaseModel):
    users: int
    subscribed: int
    experts: int
    answers: int
    waiting: list[Count]
    stages: list[Count]
    interests: list[Count]
    gaps: list[str]


def parse(data: bytes) -> list[Application]:
    """Таблица CSV из Google Форм или Excel. Имена и контакты отбрасываем сразу: для разбора они не нужны."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1251", errors="replace")
    head = text.split("\n", 1)[0]
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=head.count)))
    if len(rows) < 2:
        raise ValueError("В таблице нет заявок. Нужна строка с заголовками и хотя бы одна заявка.")
    columns: dict[str, int] = {}
    for i, name in enumerate(rows[0]):
        if _PERSONAL.search(name):
            continue
        # «Описание проекта» — это описание, поэтому название проверяем последним.
        for field in ("pitch", "team", "track", "description", "title"):
            if field not in columns and re.search(COLUMNS[field], name, re.IGNORECASE):
                columns[field] = i
                break
    if "description" not in columns:
        raise ValueError("Не нашёл столбец с описанием проекта. Назовите его «Описание».")
    found = []
    for number, row in enumerate(rows[1:MAX_ROWS + 1], 1):
        values = {field: row[i].strip() for field, i in columns.items() if i < len(row)}
        if any(values.values()):
            found.append(Application(number=number, **{"title": f"Заявка {number}"} | {k: v for k, v in values.items() if v}))
    if not found:
        raise ValueError("В таблице нет заполненных заявок.")
    return found


def check(app: Application) -> Screening:
    """То, что видно без нейросети: чего не хватает в заявке."""
    empty = {"", "-", "—", "нет"}
    flags = [flag for flag, missing in (
        ("Нет презентации", app.pitch.lower() in empty),
        ("Не указана команда", app.team.lower() in empty),
        ("Короткое описание", len(app.description) < SHORT),
    ) if missing]
    return Screening(number=app.number, title=app.title, track=app.track, flags=flags)


def ordered(items: Iterable[Screening]) -> list[Screening]:
    """Сначала высокие оценки, неоценённые в конце. Это порядок чтения, а не решение об отборе."""
    return sorted(items, key=lambda s: (s.average is None, -(s.average or 0), len(s.flags), s.number))


def to_csv(items: Iterable[Screening]) -> bytes:
    def cell(value: object) -> str:
        text = str(value)
        return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text  # Excel не должен исполнять формулы

    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["№ в таблице", "Проект", "Кратко", "Трек", *CRITERIA, "Средняя", "Чего не хватает", "Что спросить"])
    for s in items:
        writer.writerow(map(cell, (s.number, s.title, s.summary, s.track, *(s.scores.get(c, "") for c in CRITERIA),
                                   "" if s.average is None else str(s.average).replace(".", ","), "; ".join(s.flags), s.question)))
    return out.getvalue().encode("utf-8-sig")


def _top(values: Iterable[str], labels: Mapping[str, str]) -> list[Count]:
    return [Count(label=labels[key], count=n) for key, n in Counter(v for v in values if v in labels).most_common()]


STAGES = {"exploring": "Пока нет идеи", "idea": "Есть идея", "prototype": "Команда и прототип", "customers": "Есть клиенты"}


async def stats(store: Store, programs: Iterable[Program]) -> Stats:
    """Только количества: кто именно ждёт набор, отсюда не узнать."""
    users = await store.list_users()
    return Stats(
        users=len(users), subscribed=sum(u.subscribed for u in users),
        experts=len(await store.list_experts()), answers=len(await store.list_answers()),
        waiting=_top((p for u in users for p in u.waitlist), {p.id: p.short_title for p in programs}),
        stages=_top((u.profile.stage for u in users if u.profile), STAGES),
        # Один человек — один голос за тему, даже если она и в профиле, и в подписке.
        interests=_top((t for u in users for t in u.topics | ({u.profile.topic} if u.profile else set())), {k: TOPICS[k] for k in INDUSTRIES}),
        gaps=await store.list_gaps(GAPS_SHOWN))
