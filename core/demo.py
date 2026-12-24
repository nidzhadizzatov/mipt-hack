"""Заглушки M2–M5 с теми же интерфейсами, что у будущих модулей. Это не ML: правила и шаблоны для показа сценариев."""

import datetime as dt
import re

from core.models import Event, ExpertMatch, PitchReview, Post, PostTags, Profile, Review
from core.taxonomy import TOPICS

_KEYWORDS = {
    "ai": r"\bии\b|искусственн\w+ интеллект|машинн\w+ обучен|нейросет|\bml\b|\bllm\b|data science",
    "gametech": r"gametech|геймтех|геймдев|\bигр[аыу]?\b|unity|unreal",
    "energytech": r"energytech|энергет",
    "biotech": r"biotech|биотех|медицин|биолог|фарм",
    "fintech": r"fintech|финтех|банк|платеж|платёж",
    "edtech": r"edtech|эдтех|онлайн-курс|обучающ\w+ платформ",
    "grants": r"грант|умник|студенческ\w+ стартап",
    "accelerator": r"акселерат|физтех\.?\s?иде",
    "pizza_pitch": r"пицца",
    "case_championship": r"кейс-чемпионат|физтех\.?\s?решени",
    "university_education": r"\bдпо\b|повышени\w+ квалификац|школ\w+ трекер",
    "networking": r"нетворк|знакомств",
}
_MONTHS = ("январ", "феврал", "март", "апрел", "мая", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
_DATE = re.compile(r"\b(\d{1,2})\s+(" + "|".join(_MONTHS) + r")[а-я]*(?:\s+(\d{4}))?", re.IGNORECASE)


def keyword_tags(text: str) -> list[str]:
    return [tag for tag in TOPICS if re.search(_KEYWORDS[tag], text, re.IGNORECASE)]


class DemoReminder:
    def classify(self, post: Post) -> PostTags:
        text = post.text.lower()
        if re.search(r"итог|завершил|завершён|закрыт|прошёл|прошел|прошла", text):
            kind = "report"
        elif re.search(r"набор|заявк|регистрац|приглаша|приходите", text):
            kind = "announcement"
        else:
            kind = "other"
        staff = re.search(r"преподавател|сотрудник\w+ вуз|\bдпо\b", text)
        return PostTags(topics=keyword_tags(text), type=kind, audience="university_staff" if staff else "all")

    def extract_deadlines(self, post: Post) -> list[Event]:
        events = []
        for match in _DATE.finditer(post.text):
            month = next(i for i, stem in enumerate(_MONTHS, 1) if stem == match[2].lower())
            try:
                date = dt.date(int(match[3] or post.date.year), month, int(match[1]))
                if not match[3] and date < post.date:
                    date = date.replace(year=date.year + 1)
            except ValueError:
                continue
            deadline = re.search(r"\b(до|по|дедлайн)\W*$", post.text[: match.start()], re.IGNORECASE)
            events.append(Event(title="Приём заявок" if deadline else "Событие", date=date, kind="deadline" if deadline else "event_start"))
        return events


class DemoReviewer:
    """Без LLM оценить проект нельзя, поэтому заглушка даёт список для самопроверки, а не выдуманный разбор."""

    def review_idea(self, text: str) -> Review:
        return Review(
            market="Опишите, у кого возникает проблема, как часто и сколько на неё тратят сейчас.",
            competitors=["Найдите 3–5 решений, которыми люди пользуются сегодня", "Запишите, чем вы лучше для одной конкретной группы"],
            risks=["Проблема важна вам, но не будущим клиентам", "Непонятно, кто платит"],
            next_steps=["Поговорите с пятью потенциальными пользователями", "Соберите простой прототип и покажите им"],
        )

    def review_pitch(self, pitch: bytes | str, target: str) -> PitchReview:
        return PitchReview(fixes=[
            "На первом слайде понятно, что вы делаете и для кого",
            "Проблема подтверждена цифрами или разговорами с клиентами",
            "Есть сравнение с тем, чем люди пользуются сейчас",
            "Показано, что уже сделано и кто в команде за что отвечает",
            "В конце написано, что вам нужно от программы",
        ])


_DEMO_EXPERTS = (
    ("demo-1", "Ментор по ИИ-продуктам", {"ai", "edtech"}),
    ("demo-2", "Продюсер игр", {"gametech"}),
    ("demo-3", "Инженер в энергетике", {"energytech"}),
    ("demo-4", "Трекер биотех-проектов", {"biotech"}),
    ("demo-5", "Продакт в финтехе", {"fintech", "ai"}),
    ("demo-6", "Консультант по заявкам на гранты", {"grants", "accelerator"}),
)


class DemoExperts:
    def extract_skills(self, text: str) -> list[str]:
        return keyword_tags(text)

    def match_experts(self, task_text: str, profile: Profile | None) -> list[ExpertMatch]:
        asked = set(keyword_tags(task_text))
        wanted = set(asked)
        if profile and profile.topic != "other":
            wanted.add(profile.topic)
        found, direct = [], {}  # сначала те, кто подходит под саму просьбу, а не только под сферу проекта
        for i, (expert_id, role, tags) in enumerate(_DEMO_EXPERTS, 1):
            if common := wanted & tags:
                direct[expert_id] = len(asked & tags)
                labels = ", ".join(TOPICS[t] for t in TOPICS if t in common)
                found.append(ExpertMatch(expert_id=expert_id, score=len(common) / len(wanted), reason=f"Совпали темы: {labels}", name=f"Условный эксперт {i}", role=role))
        return sorted(found, key=lambda m: (-direct[m.expert_id], -m.score))[:3]
