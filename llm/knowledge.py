"""Материалы, по которым отвечает модель: каталог программ целиком, подходящие к вопросу посты канала и ответы сотрудников."""

import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass

from core.catalog import load_programs
from core.channel import post_url, saved_posts
from core.live import LiveKnowledge
from core.models import Source
from core.search import Search
from core.store import ChannelPost, StaffAnswer

SITE = "https://inc.mipt.ru/"
ANSWERS = 2
POSTS = 4
FULL_POSTS = 2  # самые близкие к вопросу даём почти целиком, от остальных — начало
POST_CHARS, EXTRA_CHARS = 1300, 700
CUT = " […текст обрезан]"  # без пометки модель дописывает оборванный список сама
FRESH_DAYS = 90
BEFORE_WEIGHT = 0.5
OLD_WEIGHT = 0.7  # старый пост весит на 30% меньше свежего


@dataclass(frozen=True)
class Document:
    id: str
    text: str
    source: Source
    date: dt.date | None = None
    words: str = ""  # по чему искать, если не по всему тексту


def _program_documents() -> list[Document]:
    return [Document(
        f"program:{p.id}",
        f"{p.title}. {p.details} Для кого: {p.audience}. Формат: {p.format}. Набор: {p.status_label}.", p.source) for p in load_programs()]


def _post_documents(posts: Iterable[ChannelPost]) -> list[Document]:
    documents = []
    for post in posts:
        source = Source(title=f"Пост ОСП от {post.date:%d.%m.%Y}", url=post_url(post.id))
        # Дайджест рассказывает о разных событиях, поэтому делим его на части.
        parts = re.split(r"🔄", post.text)[1:] if "Это дайджест" in post.text[:40] else [post.text]
        documents += [Document(f"post:{post.id}" + (f"-{i}" if len(parts) > 1 else ""), part.strip(), source, post.date)
                      for i, part in enumerate(parts, 1)]
    return documents


def _answer_document(item: StaffAnswer) -> Document:
    source = Source(title=f"Ответ сотрудника ОСП от {item.date:%d.%m.%Y}", url=SITE)
    return Document(f"answer:{item.id}", f"Вопрос студента: {item.question}\nОтвет сотрудника ОСП: {item.answer}", source, item.date,
                    f"{item.question} {item.answer}")


class Knowledge:
    def __init__(self, live: LiveKnowledge = LiveKnowledge()) -> None:
        self.live = live
        posts = {post.id: post for post in (*saved_posts(), *live.posts)}
        self.programs, self.posts = _program_documents(), _post_documents(posts.values())
        self.answers = [_answer_document(item) for item in live.answers]
        self._dated = [*self.answers, *self.posts]
        self._search = Search(d.words or d.text for d in self._dated)
        self._catalog = Search(d.text for d in self.programs)

    def search(self, question: str, today: dt.date, before: str = "") -> list[Document]:
        """Программ всего семь, их даём все. Остальное выбираем по близости к вопросу, свежему — преимущество."""
        found = []
        for own, earlier, document in zip(self._search.scores(question), self._search.scores(before), self._dated):
            score = own + earlier * BEFORE_WEIGHT  # прошлый вопрос подсказывает, о чём речь, но не перебивает новый
            if score:
                freshness = max(0.0, 1 - (today - document.date).days / FRESH_DAYS)
                found.append((score * (OLD_WEIGHT + (1 - OLD_WEIGHT) * freshness), document))
        found.sort(key=lambda pair: pair[0], reverse=True)
        answers = [d for _, d in found if d.id.startswith("answer:")][:ANSWERS]
        posts = [d for _, d in found if d.id.startswith("post:")][:POSTS]
        return [*self.programs, *answers, *posts]

    def excerpt(self, question: str) -> Document | None:
        """Самый близкий материал, если в нём есть две трети слов вопроса. Нужен, когда модель недоступна.

        Сначала каталог. Посту нужны два общих слова: по одному совпадение бывает случайным."""
        for search, documents, least in ((self._catalog, self.programs, 1), (self._search, self._dated, 2)):
            matched, total = search.matched(question)
            found = [(score, d) for score, count, d in zip(search.scores(question), matched, documents) if count >= max(least, total * 2 / 3)]
            if found:
                return max(found, key=lambda pair: pair[0])[1]
        return None


def render(documents: list[Document]) -> str:
    blocks, posts = [], 0
    for d in documents:
        if not d.id.startswith("post:"):
            blocks.append(f"[{d.id}]" + (f" от {d.date:%d.%m.%Y}" if d.date else "") + f"\n{d.text}")
            continue
        posts += 1
        limit = POST_CHARS if posts <= FULL_POSTS else EXTRA_CHARS
        text = d.text if len(d.text) <= limit else d.text[:limit].rsplit(" ", 1)[0] + CUT
        blocks.append(f"[{d.id}] опубликовано {d.date:%d.%m.%Y}\n{text}")
    return "\n\n".join(blocks)
