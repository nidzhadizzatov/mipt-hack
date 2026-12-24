"""M2: рассылка новых постов тем, кому они подходят, сразу или по расписанию."""

import asyncio
import datetime as dt
import logging
import re
import time
from contextlib import suppress
from html import escape
from itertools import groupby

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup

from bot import texts, ui
from core.store import Queued, Store, StoredPost
from core.models import PostAnalysis
from core.relevance import TextSimilarity, load_corpus
from core.reminders import Delivery, DeliveryPlan, User, match_subscriber, next_deadline, plan_delivery
from core.taxonomy import TOPICS

logger = logging.getLogger(__name__)
MOSCOW = dt.timezone(dt.timedelta(hours=3))
SEND_AT = dt.time(10, tzinfo=MOSCOW)
DAYS_BEFORE = 3
DIGEST_SIZE = 5
POST_LIMIT = 3500
CHECK_EVERY = 1800  # все сроки приходятся на 10:00. Чаще нельзя: бесплатная база засыпает только без запросов
_URL = re.compile(r"https?://\S+")


def headline(text: str, limit: int = 80) -> str:
    line = text.strip().splitlines()[0]
    return line if len(line) <= limit else line[:limit].rsplit(" ", 1)[0] + "…"


def snippet(text: str, limit: int = 400) -> str:
    """Короткий пересказ для дайджеста. Ссылку сохраняем, даже если она была в конце поста."""
    if len(text) <= limit:
        return text
    short = text[:limit].rsplit(" ", 1)[0] + "…"
    link = _URL.search(text)
    return f"{short}\n{link[0]}" if link and link[0] not in short else short


def weekly_due(now: dt.datetime) -> dt.datetime:
    """Ближайший понедельник, 10:00 по Москве."""
    today = now.astimezone(MOSCOW).date()
    due = dt.datetime.combine(today + dt.timedelta(days=-today.weekday() % 7), SEND_AT)
    return due if due > now else due + dt.timedelta(days=7)


def feedback_keyboard(posts: list[StoredPost], user: User) -> InlineKeyboardMarkup:
    rows = []
    for number, post in enumerate(posts, 1):
        prefix = f"{number}. " if len(posts) > 1 else ""
        rows.append([
            ui.button(prefix + ("✓ " if post.id in chosen else "") + label, f"{action}:{post.id}")
            for action, label, chosen in (("like", texts.LIKE, user.liked), ("dislike", texts.DISLIKE, user.disliked))
        ])
    return ui.rows(*rows, [ui.button(texts.REMINDERS_STOP, "stop")])


def post_summary(title: str, post: StoredPost, plan: DeliveryPlan) -> str:
    """Отчёт для служебного чата: как разметили пост и сколько человек его получат."""
    analysis = post.analysis
    topics = ", ".join(TOPICS[t] for t in analysis.tags.topics) or "не определены"
    dates = ", ".join(f"{'дедлайн' if e.kind == 'deadline' else 'событие'} {e.date:%d.%m.%Y}" for e in analysis.events) or "нет"
    similar = sum(d.reason == "similar" for d in (*plan.instant, *plan.weekly, *plan.deadline))
    lines = [
        title, f"Темы: {topics}", f"Даты: {dates}", "",
        f"Лист ожидания, первыми: {len(plan.waitlist)}",
        f"Подписчикам сразу: {len(plan.instant)}",
        f"В недельную подборку: {len(plan.weekly)}",
        f"За 3 дня до дедлайна: {len(plan.deadline)}",
    ]
    if similar:
        lines.append(f"Из них по похожим интересам: {similar}")
    if plan.hidden:
        lines.append(f"Не отправим, похожее им не интересно: {len(plan.hidden)}")
    if analysis.demo:
        lines += ["", texts.DEMO]
    return "\n".join(lines)


class Publisher:
    def __init__(self, bot: Bot, store: Store, model: TextSimilarity | None = None) -> None:
        self.bot, self.store = bot, store
        self.model = model or TextSimilarity(load_corpus())
        self._wake = asyncio.Event()

    async def _similarity(self, post: StoredPost, users: list[User]) -> tuple[dict[int, float], dict[int, StoredPost]]:
        """Близость поста ко всем постам, на которые кто-то реагировал. Считается один раз на рассылку."""
        ids = {i for user in users for i in user.liked | user.disliked} - {post.id}
        rated, vector = await self.store.get_posts(ids), self.model.vector(post.text)
        return {i: self.model.cosine(vector, self.model.vector(p.text)) for i, p in rated.items()}, rated

    async def plan(self, post: StoredPost, *, manual: bool, now: dt.datetime | None = None) -> DeliveryPlan:
        users = await self.store.list_users()
        similarity, _ = await self._similarity(post, users)
        today = (now or dt.datetime.now(MOSCOW)).astimezone(MOSCOW).date()
        return plan_delivery(post.analysis, users, similarity, today=today, manual=manual)

    async def _send(self, user_id: int, text: str, markup: InlineKeyboardMarkup) -> bool:
        """False — получатель недоступен. Временный сбой пробрасываем выше."""
        for attempt in range(2):
            try:
                await self.bot.send_message(user_id, text, reply_markup=markup)
                await asyncio.sleep(0.04)  # лимит Telegram — около 30 сообщений в секунду
                return True
            except TelegramRetryAfter as error:
                if attempt:
                    raise
                await asyncio.sleep(error.retry_after)
            except (TelegramForbiddenError, TelegramBadRequest):
                return False
        return False

    async def _send_post(self, delivery: Delivery, post: StoredPost) -> bool:
        text = f"{texts.NOTIFY[delivery.reason]}\n\n{escape(post.text)}"
        if delivery.similar_to is not None:
            origin = (await self.store.get_posts([delivery.similar_to])).get(delivery.similar_to)
            if origin:
                text += f"\n\n<i>{escape(texts.SIMILAR_TO.format(title=headline(origin.text)))}</i>"
        user = await self.store.get_user(delivery.user_id)
        return await self._send(delivery.user_id, text, feedback_keyboard([post], user))

    async def deliver(self, post: StoredPost, plan: DeliveryPlan, *, test: bool = False, now: dt.datetime | None = None) -> int:
        """Возвращает число недоставленных. Тестовый пост не попадает в расписание и не закрывает лист ожидания."""
        failed = 0
        for delivery in (*plan.waitlist, *plan.instant):  # лист ожидания получает сообщение первым
            try:
                sent = await self._send_post(delivery, post)
            except TelegramAPIError as error:
                logger.warning("Post %s was not delivered: %s", post.id, type(error).__name__)
                sent = False
            failed += not sent
            if sent and delivery.reason == "waitlist" and not test:
                user = await self.store.get_user(delivery.user_id)
                user.waitlist -= set(post.analysis.opened_program_ids)
                await self.store.save_user(user)
        if test:
            return failed
        now = now or dt.datetime.now(MOSCOW)
        for delivery in plan.weekly:
            await self.store.enqueue(Queued(delivery.user_id, post.id, "weekly"), weekly_due(now).timestamp())
        deadline = next_deadline(post.analysis, now.astimezone(MOSCOW).date())
        if deadline:
            due = dt.datetime.combine(deadline - dt.timedelta(days=DAYS_BEFORE), SEND_AT)
            for delivery in plan.deadline:
                await self.store.enqueue(Queued(delivery.user_id, post.id, "deadline"), max(due, now).timestamp())
            if plan.deadline and due <= now:  # до дедлайна меньше трёх дней, ждать нечего
                self._wake.set()
        return failed

    async def deliver_due(self, now: dt.datetime | None = None) -> None:
        """Отправляет то, чей срок подошёл. Интересы проверяем заново: за неделю их могли поменять."""
        now = now or dt.datetime.now(MOSCOW)
        for user_id, group in groupby(await self.store.due(now.timestamp()), key=lambda item: item.user_id):
            items = list(group)
            try:
                await self._deliver_user(await self.store.get_user(user_id), items, now)
            except TelegramAPIError as error:
                logger.warning("Scheduled delivery postponed: %s", type(error).__name__)
                continue  # останется в очереди до следующей проверки
            for item in items:
                await self.store.dequeue(item)

    async def _deliver_user(self, user: User, items: list[Queued], now: dt.datetime) -> None:
        posts = await self.store.get_posts([item.post_id for item in items])
        digest: list[tuple[Delivery, StoredPost]] = []
        for item in items:
            post = posts.get(item.post_id)
            if not post:
                continue
            similarity, _ = await self._similarity(post, [user])
            match = match_subscriber(user, post.analysis, similarity)
            if not isinstance(match, Delivery):
                continue
            if item.kind == "weekly":
                digest.append((match, post))
            elif deadline := next_deadline(post.analysis, now.astimezone(MOSCOW).date()):
                text = f"{texts.NOTIFY_DEADLINE.format(date=f'{deadline:%d.%m}')}\n\n{escape(post.text)}"
                await self._send(user.id, text, feedback_keyboard([post], user))
                await self.store.dequeue(item)  # сбой на дайджесте не должен повторить это сообщение
        if not digest:
            return
        # Сначала самое близкое к интересам, при равенстве — самое новое.
        digest.sort(key=lambda pair: (pair[0].score, pair[1].id), reverse=True)
        best = [post for _, post in digest[:DIGEST_SIZE]]
        blocks = [f"<b>{i}. {escape(headline(p.text))}</b>\n{escape(snippet(p.text.strip()[len(p.text.strip().splitlines()[0]):].strip()))}".strip()
                  for i, p in enumerate(best, 1)]
        await self._send(user.id, "\n\n".join([texts.NOTIFY_DIGEST, *blocks]), feedback_keyboard(best, user))

    async def run(self) -> None:
        while True:
            self._wake.clear()
            try:
                await self.deliver_due()
            except Exception as error:  # планировщик должен пережить любую разовую ошибку
                logger.error("Scheduler iteration failed: %s", type(error).__name__)
            with suppress(asyncio.TimeoutError):  # просыпаемся ровно в :00 и :30
                await asyncio.wait_for(self._wake.wait(), CHECK_EVERY - time.time() % CHECK_EVERY + 1)
