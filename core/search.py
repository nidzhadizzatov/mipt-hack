"""Поиск по словам (BM25): находит посты и ответы сотрудников, близкие к вопросу. Сравнение вариантов — eval/navigator.py."""

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence

K1, B = 1.2, 0.4  # B меньше обычных 0,75: иначе короткие анонсы из дайджестов вытесняют подробные посты
_NOISE = re.compile(r"https?://\S+|[#@]\w+")
_WORD = re.compile(r"[а-яa-z]{3,}")
_ENDING = re.compile(r"[аеиоуыэюяйь]+$")
_COMMON = frozenset(
    "как что где или для это эта этот когда который есть можно мне мой моя меня нужно надо будет был была были если пока "
    "такое чтобы при над под без все его она они нам вам ваш кто".split())


def terms(text: str) -> list[str]:
    """Пять букв без гласных на конце: «гранты» и «грантов», «книги» и «книг» считаются одним словом."""
    words = _WORD.findall(_NOISE.sub(" ", text.lower().replace("ё", "е")))
    return [(_ENDING.sub("", word) or word)[:5] for word in words if word not in _COMMON]


class Search:
    def __init__(self, texts: Iterable[str]) -> None:
        self._documents = [Counter(terms(text)) for text in texts]
        self._lengths = [sum(document.values()) for document in self._documents]
        self._average = sum(self._lengths) / len(self._lengths) if self._lengths else 1
        self._frequency = Counter(term for document in self._documents for term in document)

    def matched(self, question: str) -> tuple[Sequence[int], int]:
        """Сколько слов вопроса есть в каждом тексте и сколько их всего."""
        query = set(terms(question))
        return [len(query & document.keys()) for document in self._documents], len(query)

    def scores(self, question: str) -> Sequence[float]:
        """Оценка каждого текста в том порядке, в котором их передали. Ноль — общих слов нет."""
        size, query = len(self._documents), set(terms(question))
        weights = {t: math.log(1 + (size - self._frequency[t] + 0.5) / (self._frequency[t] + 0.5)) for t in query}
        return [
            sum(weights[t] * document[t] * (K1 + 1) / (document[t] + K1 * (1 - B + B * length / self._average)) for t in query if t in document)
            for document, length in zip(self._documents, self._lengths)
        ]
