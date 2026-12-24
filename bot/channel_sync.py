"""Раз в час бот сам забирает новые посты канала ОСП: рассылает анонсы и пополняет материалы навигатора."""

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from bot import texts, ui
from bot.api import ApiClient, ApiError
from bot.delivery import MOSCOW, Publisher, headline, post_summary
from core import live
from core.channel import fetch_new, post_url, saved_posts
from core.reminders import DeliveryPlan
from core.store import ChannelPost, Store

logger = logging.getLogger(__name__)
EVERY = 3600
FRESH_DAYS = 3  # после долгого простоя старые новости рассылать поздно, навигатору они всё равно нужны
TEXT_LIMIT = 3300  # пост в канале бывает длиннее сообщения бота


class ChannelSync:
    def __init__(self, bot: Bot, api: ApiClient, store: Store, publisher: Publisher, staff_chat_id: int | None,
                 fetch: Callable[[int], Awaitable[list[ChannelPost]]] = fetch_new) -> None:
        self.bot, self.api, self.store, self.publisher, self.staff_chat_id, self.fetch = bot, api, store, publisher, staff_chat_id, fetch

    async def sync(self, now: dt.datetime | None = None) -> int:
        """Возвращает число новых постов."""
        today = (now or dt.datetime.now(MOSCOW)).astimezone(MOSCOW).date()
        after = max((post.id for post in (*saved_posts(), *await self.store.list_channel_posts())), default=0)
        new = await self.fetch(after)
        try:
            for post in new:
                await self._add(post, today, now)
        finally:
            if new:
                await live.refresh(self.store)
        return len(new)

    async def _add(self, post: ChannelPost, today: dt.date, now: dt.datetime | None) -> None:
        if (today - post.date).days > FRESH_DAYS:
            await self.store.save_channel_post(post)
            return
        # Сначала разметка: если модель недоступна, пост останется новым и через час попробуем снова.
        analysis = await self.api.analyze_post(post.text, post.date)
        news = await self.store.add_post(f"{ui.shorten(post.text, TEXT_LIMIT)}\n\n{post_url(post.id)}", analysis)
        await self.store.save_channel_post(post)  # до рассылки: лучше не отправить, чем отправить дважды
        await self.store.claim_post(news.id)
        plan = DeliveryPlan()
        if not analysis.demo:  # правила без модели ошибаются, по ним сами не рассылаем
            plan = await self.publisher.plan(news, manual=False, now=now)
            await self.publisher.deliver(news, plan, now=now)
        if self.staff_chat_id is not None:
            title = f"{texts.CHANNEL_POST}\n{escape(headline(post.text))}\n"
            if analysis.tags.type == "announcement":
                text = post_summary(title, news, plan)
            else:
                text = f"{title}\n{texts.CHANNEL_NOT_SENT.format(kind=texts.POST_TYPES[analysis.tags.type])}"
            try:
                await self.bot.send_message(self.staff_chat_id, text, reply_markup=ui.rows([ui.link(texts.CHANNEL_OPEN, post_url(post.id))]))
            except TelegramAPIError as error:
                logger.warning("Staff chat is unavailable: %s", type(error).__name__)

    async def run(self) -> None:
        while True:
            try:
                if count := await self.sync():
                    logger.info("New channel posts: %s", count)
            except ApiError:
                logger.warning("New channel post is not analyzed yet, will retry")
            except Exception as error:  # канал или база недоступны: повторим через час
                logger.warning("Channel is not synchronized: %s", type(error).__name__)
            await asyncio.sleep(EVERY)
