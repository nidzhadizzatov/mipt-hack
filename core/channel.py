"""Публичная веб-версия канала ОСП: https://t.me/s/phystech_accelerators

Обновить сохранённый набор постов: python -m core.channel
"""

import asyncio
import datetime as dt
import json
import re
from html import unescape
from html.parser import HTMLParser

import httpx

from core.relevance import CORPUS_PATH
from core.store import ChannelPost

CHANNEL = "phystech_accelerators"
MAX_PAGES = 10


def post_url(post_id: int) -> str:
    return f"https://t.me/{CHANNEL}/{post_id}"


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.posts: list[ChannelPost] = []
        self._id: int | None = None
        self._text: list[str] = []
        self._links: list[str] = []
        self._depth = 0  # вложенность внутри блока с текстом поста

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("data-post"):
            self._id, self._text, self._links = int(values["data-post"].rsplit("/", 1)[1]), [], []
        if self._depth:
            if tag == "br":
                self._text.append("\n")
            elif tag == "div":
                self._depth += 1
            elif tag == "a" and (link := values.get("href") or "").startswith("http"):
                self._links.append(unescape(link))
        elif tag == "div" and "js-message_text" in (values.get("class") or "").split():
            self._depth = 1
        elif tag == "time" and values.get("datetime") and self._id and self._text:
            text = re.sub(r"\n{3,}", "\n\n", "".join(self._text)).strip()
            # Ссылка бывает спрятана под словом «Регистрация», без адреса она бесполезна.
            hidden = [link for link in dict.fromkeys(self._links) if link not in text and link.split("://", 1)[1].rstrip("/") not in text]
            self.posts.append(ChannelPost(self._id, dt.datetime.fromisoformat(values["datetime"]).date(), "\n".join([text, *hidden])))
            self._id = None

    def handle_endtag(self, tag: str) -> None:
        if self._depth and tag == "div":
            self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._depth:
            self._text.append(data)


def parse(html: str) -> list[ChannelPost]:
    page = _Page()
    page.feed(html)
    return page.posts


async def fetch_new(after: int, pages: int = MAX_PAGES, transport: httpx.AsyncBaseTransport | None = None) -> list[ChannelPost]:
    """Посты новее after, от старых к новым. Посты без текста пропускаем."""
    found: dict[int, ChannelPost] = {}
    before = ""
    async with httpx.AsyncClient(timeout=20, transport=transport, headers={"User-Agent": "Mozilla/5.0"}) as http:
        for _ in range(pages):
            response = await http.get(f"https://t.me/s/{CHANNEL}{before}")
            response.raise_for_status()
            ids = [int(i) for i in re.findall(rf'data-post="{CHANNEL}/(\d+)"', response.text)]
            found |= {post.id: post for post in parse(response.text) if post.id > after}
            if not ids or min(ids) <= after:
                break
            before = f"?before={min(ids)}"
    return [found[i] for i in sorted(found)]


def saved_posts() -> list[ChannelPost]:
    if not CORPUS_PATH.is_file():
        return []
    rows = map(json.loads, CORPUS_PATH.read_text("utf-8").splitlines())
    return [ChannelPost(row["id"], dt.date.fromisoformat(row["date"]), row["text"]) for row in rows]


async def _refresh_corpus() -> None:
    old = {post.id: post for post in saved_posts()}
    new = {post.id: post for post in await fetch_new(min(old, default=1) - 1, pages=40)}
    posts = old | new
    CORPUS_PATH.write_text("".join(
        json.dumps({"id": i, "date": posts[i].date.isoformat(), "text": posts[i].text}, ensure_ascii=False) + "\n" for i in sorted(posts)), "utf-8")
    print(f"Было {len(old)}, стало {len(posts)}, обновлено {sum(old[i] != posts[i] for i in old)}")


if __name__ == "__main__":
    asyncio.run(_refresh_corpus())
