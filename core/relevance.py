"""Рекомендалка: насколько новый пост близок к тому, на что пользователь уже реагировал.

Формула профиля взята из прошлого хакатона (ysda-hack, recommended.py): положительный ответ весит 1,
отрицательный — 0,35. Новый пост оценивается сразу, без истории просмотров. Дообучение весов (BPR)
не перенесено: на постах ОСП оно не улучшило подбор, см. eval/relevance.py.
"""

import json
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

CORPUS_PATH = Path(__file__).resolve().parents[1] / "data" / "channel_posts.jsonl"
DISLIKE_STRENGTH = 0.35
SIMILAR_FROM = 0.25  # выбран по eval/relevance.py: лишнее уведомление хуже пропущенного

_NOISE = re.compile(r"https?://\S+|[#@]\w+")
_WORD = re.compile(r"[а-яa-z]{3,}")
Vector = dict[str, float]


def _terms(text: str) -> Counter[str]:
    """Первые пять букв слова: «гранты» и «грантов» считаются одним словом."""
    return Counter(word[:5] for word in _WORD.findall(_NOISE.sub(" ", text.lower().replace("ё", "е"))))


def load_corpus(path: Path = CORPUS_PATH) -> list[str]:
    if not path.is_file():
        return []
    return [json.loads(line)["text"] for line in path.read_text("utf-8").splitlines() if line.strip()]


class TextSimilarity:
    """TF-IDF. Редкость слов считается по постам канала, поэтому работает с первого же нового поста."""

    def __init__(self, corpus: Iterable[str]) -> None:
        documents = [set(_terms(text)) for text in corpus]
        self._size = len(documents)
        self._frequency = Counter(term for document in documents for term in document)

    def vector(self, text: str) -> Vector:
        raw = {
            term: (1 + math.log(count)) * (math.log((1 + self._size) / (1 + self._frequency[term])) + 1)
            for term, count in _terms(text).items()
        }
        norm = math.sqrt(sum(value * value for value in raw.values()))
        return {term: value / norm for term, value in raw.items()} if norm else {}

    @staticmethod
    def cosine(a: Vector, b: Vector) -> float:
        if len(a) > len(b):
            a, b = b, a
        return sum(value * b.get(term, 0.0) for term, value in a.items())


@dataclass(frozen=True)
class Relevance:
    score: float = 0.0             # порядок в дайджесте
    similar_to: int | None = None  # понравившийся пост, на который похож новый
    unwanted: bool = False         # ближе к тому, что пользователь отметил как неинтересное


def relevance(similarity: Mapping[int, float], liked: Iterable[int], disliked: Iterable[int]) -> Relevance:
    """similarity — близость нового поста к прошлым постам по их id."""
    plus = {i: similarity[i] for i in liked if i in similarity}
    minus = {i: similarity[i] for i in disliked if i in similarity}
    mass = 1 + len(plus) + DISLIKE_STRENGTH * len(minus)
    score = (sum(plus.values()) - DISLIKE_STRENGTH * sum(minus.values())) / mass
    closest = max(plus, key=plus.get, default=None)
    best, worst = plus.get(closest, 0.0), max(minus.values(), default=0.0)
    unwanted = worst >= SIMILAR_FROM and worst > best
    return Relevance(score, closest if best >= SIMILAR_FROM and not unwanted else None, unwanted)
