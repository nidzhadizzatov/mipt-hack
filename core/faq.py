"""Готовые ответы на частые вопросы, в том числе на вопросы с кнопок. Работают сразу и не тратят лимит модели."""

import json
import re
from pathlib import Path

from core.catalog import load_programs
from core.models import Answer

FAQ_PATH = Path(__file__).resolve().parents[1] / "data" / "faq.json"


def _key(question: str) -> str:
    return " ".join(re.findall(r"\w+", question.lower().replace("ё", "е")))


def load_faq() -> dict[str, Answer]:
    sources = {p.id: p.source for p in load_programs()}
    return {
        _key(question): Answer(text=item["answer"], sources=[sources[i] for i in item["programs"]], confidence=1)
        for item in json.loads(FAQ_PATH.read_text("utf-8")) for question in item["questions"]
    }


_faq = load_faq()
HELLO = "Здравствуйте! Я ИИ-ассистент Офиса студенческого предпринимательства МФТИ. Подскажу, куда пойти с идеей, что с грантами и когда наборы. С чего начнём?"
_SMALL_TALK = {
    HELLO: "привет приветик здравствуйте здравствуй хай hello hi добрый_день добрый_вечер доброе_утро доброго_времени_суток кто_ты что_ты_умеешь что_ты_можешь помощь ты_кто ты_бот ты_нейросеть ты_ии ты_робот",
    "Пожалуйста! Если появится ещё вопрос, пишите.": "спасибо спасибо_большое большое_спасибо спс благодарю ок окей ok хорошо понятно понял поняла ясно супер отлично круто",
    "До встречи! Напишите, когда понадоблюсь.": "пока до_свидания до_встречи",
}
_talk = {phrase.replace("_", " "): reply for reply, phrases in _SMALL_TALK.items() for phrase in phrases.split()}
_talk[""] = "Напишите вопрос словами, и я поищу ответ в материалах ОСП."  # одни смайлики или знаки


def ready_answer(question: str) -> Answer | None:
    """Только точное совпадение, без учёта регистра и знаков. Остальное решает модель."""
    return _faq.get(_key(question))


def small_talk(message: str) -> str | None:
    """«Привет» и «спасибо» не вопрос: лимит модели не тратим и сотрудника не беспокоим."""
    return _talk.get(_key(message))
