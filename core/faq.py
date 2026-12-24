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


def ready_answer(question: str) -> Answer | None:
    """Только точное совпадение, без учёта регистра и знаков. Остальное решает модель."""
    return _faq.get(_key(question))
