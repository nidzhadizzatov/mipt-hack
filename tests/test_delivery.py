import asyncio
import datetime as dt

import pytest
from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError
from aiogram.types import InlineKeyboardMarkup, MessageEntity

from bot import texts, ui
from bot.delivery import MOSCOW, snippet, weekly_due
from core.store import SQLiteStore
from core.models import Event, PostAnalysis, PostTags, Profile
from core.relevance import SIMILAR_FROM, TextSimilarity, load_corpus, relevance
from core.reminders import User
from tests.conftest import STAFF, buttons_of, texts_of

GRANT = "Открыт приём заявок на грант «Студенческий стартап». Фонд содействия инновациям даёт миллион рублей студентам."
GRANT_AGAIN = "Приём заявок на грант «Студенческий стартап» продолжается: фонд содействия инновациям ждёт заявки студентов."
GAME = "Приглашаем на вебинар GameTech про монетизацию мобильных игр и работу с издателями."
NOW = dt.datetime(2026, 12, 23, 12, tzinfo=MOSCOW)


async def subscribe(h, user_id, topics, frequency="instant", **kwargs):
    await h.store.save_user(User(user_id, topics=set(topics), frequency=frequency, **kwargs))


async def stored(h, text):
    return await h.store.add_post(text, await h.api.analyze_post(text))


def sent_to(calls):
    return [c.chat_id for c in calls if type(c).__name__ == "SendMessage" and c.chat_id != STAFF]


async def publish(h, text):
    """Сотрудник пишет /post и нажимает «Разослать». Возвращает сообщения после нажатия."""
    preview = await h.say(f"/post {text}", user=9, chat=STAFF)
    assert not sent_to(preview)  # до подтверждения ничего не уходит
    send = [b for b in buttons_of(preview) if b.startswith("post:send:")]
    return await h.tap(send[0], user=9, chat=STAFF) if send else preview


def test_similarity_on_real_corpus():
    model = TextSimilarity(load_corpus())
    a, b, c = map(model.vector, (GRANT, GRANT_AGAIN, GAME))
    assert model.cosine(a, a) == pytest.approx(1)
    assert model.cosine(a, b) > SIMILAR_FROM > model.cosine(a, c)
    assert model.vector("") == {} and TextSimilarity([]).vector(GRANT)


def test_relevance_rules():
    assert relevance({}, [], []).similar_to is None
    assert relevance({1: 0.9, 2: 0.4}, [1], [2]).similar_to == 1
    assert relevance({1: 0.3, 2: 0.8}, [1], [2]).unwanted
    assert not relevance({2: SIMILAR_FROM / 2}, [], [2]).unwanted
    assert relevance({1: 0.5}, [1], []).score > 0 > relevance({1: 0.5}, [], [1]).score


def test_publish_reaches_only_relevant_users(harness):
    async def run():
        h = harness()
        old = await stored(h, GRANT)
        await subscribe(h, 1, {"grants"})
        await subscribe(h, 2, {"gametech"})
        await subscribe(h, 3, {"grants"}, disliked={old.id})
        await subscribe(h, 4, {"gametech"}, liked={old.id}, similar=True)
        await subscribe(h, 5, {"gametech"}, liked={old.id})  # согласия на похожее не давал
        await subscribe(h, 6, {"grants"}, frequency=None)    # напоминания не включил
        await h.store.save_user(User(7, Profile(stage="idea", topic="ai")))
        calls = await publish(h, GRANT_AGAIN)
        assert sent_to(calls) == [1, 4]
        to_similar = next(c for c in calls if getattr(c, "chat_id", 0) == 4)
        assert to_similar.text.startswith(texts.NOTIFY["similar"]) and "Похоже на «Открыт приём" in to_similar.text
        assert "похожее им не интересно: 1" in texts_of(calls)[-1]
    asyncio.run(run())


def test_double_click_and_cancel(harness):
    async def run():
        h = harness()
        await subscribe(h, 1, {"grants"})
        preview = await h.say(f"/post {GRANT}", user=9, chat=STAFF)
        send, cancel = buttons_of(preview)
        assert sent_to(await h.tap(send, user=9, chat=STAFF)) == [1]
        assert sent_to(await h.tap(send, user=9, chat=STAFF)) == []
        send, cancel = buttons_of(await h.say(f"/post {GRANT}", user=9, chat=STAFF))
        await h.tap(cancel, user=9, chat=STAFF)
        assert sent_to(await h.tap(send, user=9, chat=STAFF)) == []
        # Из личного чата разослать нельзя, даже зная номер поста.
        send = buttons_of(await h.say(f"/post {GRANT}", user=9, chat=STAFF))[0]
        assert sent_to(await h.tap(send, user=1)) == []
        assert texts_of(await h.say(f"/post {GRANT}")) == [texts.STAFF_ONLY]
    asyncio.run(run())


def test_post_input(harness):
    async def run():
        h = harness()
        await subscribe(h, 1, {"grants"})
        assert texts_of(await h.say("/post", user=9, chat=STAFF)) == [texts.POST_EMPTY]
        assert "3500" in texts_of(await h.say("/post " + "а" * 3501, user=9, chat=STAFF))[0]
        text = "/post Новый грант: подать заявку"
        link = MessageEntity(type="text_link", offset=text.index("подать"), length=6, url="https://example.org/form")
        preview = await h.say(text, user=9, chat=STAFF, entities=[MessageEntity(type="bot_command", offset=0, length=5), link])
        calls = await h.tap(buttons_of(preview)[0], user=9, chat=STAFF)
        assert "https://example.org/form" in calls[1].text and "/post" not in calls[1].text
        assert texts.POST_NOBODY in texts_of(await h.say(f"/post {GAME}", user=9, chat=STAFF))[0]
    asyncio.run(run())


def test_reactions_and_consent(harness):
    async def run():
        h = harness()
        post = await stored(h, GRANT)
        await subscribe(h, 1, {"grants"})
        markup = ui.rows([ui.button(texts.LIKE, f"like:{post.id}"), ui.button(texts.DISLIKE, f"dislike:{post.id}")])
        calls = await h.tap(f"like:{post.id}", markup=markup)
        edited = next(c.reply_markup for c in calls if type(c).__name__ == "EditMessageReplyMarkup")
        assert [b.text for b in edited.inline_keyboard[0]] == ["✓ " + texts.LIKE, texts.DISLIKE]
        assert "similar:on" in buttons_of(calls) and not (await h.store.get_user(1)).similar
        await h.tap("similar:on")
        assert (await h.store.get_user(1)).similar
        await h.tap(f"dislike:{post.id}", markup=markup)
        user = await h.store.get_user(1)
        assert user.liked == set() and user.disliked == {post.id}
        await h.tap("forget:all")
        assert not (await h.store.get_user(1)).disliked
        await h.tap("stop")
        assert not (await h.store.get_user(1)).similar
    asyncio.run(run())


def test_mark_reaction_keeps_other_posts():
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [ui.button(f"{n}. {texts.LIKE}", f"like:{n}"), ui.button(f"{n}. ✓ {texts.DISLIKE}", f"dislike:{n}")] for n in (1, 2)])
    first, second = ui.mark_reaction(markup, "like:1").inline_keyboard
    assert [b.text for b in first] == ["1. ✓ Интересно", "1. Не интересно"]
    assert second == markup.inline_keyboard[1]


def test_waitlist_closes_only_after_real_post(harness):
    async def run():
        h = harness()
        await h.store.save_user(User(1, waitlist={"fiztekh-idea"}))
        await h.say("/simulate_post", user=9, chat=STAFF)
        assert (await h.store.get_user(1)).waitlist
        assert sent_to(await publish(h, "Открыт набор на Физтех.Идею+")) == [1]
        assert not (await h.store.get_user(1)).waitlist
    asyncio.run(run())


def test_weekly_digest(harness):
    async def run():
        h = harness()
        publisher = h.dp["publisher"]
        liked = await stored(h, GRANT)
        await subscribe(h, 1, {"grants", "gametech"}, "weekly", liked={liked.id})
        await subscribe(h, 2, {"grants"}, "weekly")
        for text in (GRANT_AGAIN, GAME):
            post = await stored(h, text)
            await publisher.deliver(post, await publisher.plan(post, manual=True, now=NOW), now=NOW)
        h.tg.calls.clear()
        await publisher.deliver_due(NOW)
        assert not h.tg.calls  # ещё среда
        await h.tap("stop", user=2)  # отписался до понедельника
        h.tg.calls.clear()
        monday = dt.datetime(2026, 12, 28, 10, tzinfo=MOSCOW)
        await publisher.deliver_due(monday)
        assert sent_to(h.tg.calls) == [1]
        assert h.tg.calls[0].text.index("грант") < h.tg.calls[0].text.index("GameTech")  # похожее на понравившееся выше
        await publisher.deliver_due(monday)
        assert len(h.tg.calls) == 1  # второй раз не приходит
    asyncio.run(run())


def test_deadline_reminder(harness):
    async def run():
        h = harness()
        publisher = h.dp["publisher"]
        await subscribe(h, 1, {"grants"}, "deadline")
        soon, later, none = [await stored(h, f"Грант: приём заявок {tail}") for tail in ("до 24 декабря 2026", "до 20 января 2027", "открыт")]
        for post in (soon, later, none):
            await publisher.deliver(post, await publisher.plan(post, manual=True, now=NOW), now=NOW)
        await publisher.deliver_due(NOW)
        assert ["24.12" in c.text for c in h.tg.calls] == [True]  # меньше трёх дней — сразу
        await publisher.deliver_due(dt.datetime(2027, 1, 17, 9, 59, tzinfo=MOSCOW))
        assert len(h.tg.calls) == 1
        await publisher.deliver_due(dt.datetime(2027, 1, 17, 10, tzinfo=MOSCOW))
        assert "20.01" in h.tg.calls[1].text
    asyncio.run(run())


def test_network_failure_keeps_queue_and_blocked_user_does_not(harness):
    async def run():
        h = harness()
        publisher = h.dp["publisher"]
        await subscribe(h, 1, {"grants"}, "deadline")
        post = await stored(h, "Грант: заявки до 24 декабря 2026")
        await publisher.deliver(post, await publisher.plan(post, manual=True, now=NOW), now=NOW)
        working = h.tg.make_request

        def failing(error):
            async def make_request(bot, method, timeout=None):
                raise error(method=method, message="x")
            return make_request

        h.tg.make_request = failing(TelegramNetworkError)
        await publisher.deliver_due(NOW)
        assert len(await h.store.due(NOW.timestamp())) == 1
        h.tg.make_request = failing(TelegramForbiddenError)
        await publisher.deliver_due(NOW)
        assert not await h.store.due(NOW.timestamp())
        h.tg.make_request = working
    asyncio.run(run())


def test_dpo_posts_reach_those_who_chose_them(harness):
    async def run():
        h = harness()
        await subscribe(h, 1, {"university_education"})
        await subscribe(h, 2, {"ai"})
        assert sent_to(await publish(h, "Открыт набор на программу ДПО про ИИ для сотрудников вузов")) == [1]
    asyncio.run(run())


def test_store_survives_restart(tmp_path):
    async def run():
        path = tmp_path / "nested" / "bot.sqlite3"
        store = SQLiteStore(path)
        user = User(1, Profile(stage="idea", topic="ai"), {"ai"}, "weekly", {"fiztekh-idea"}, {3}, {4}, True)
        await store.save_user(user)
        analysis = PostAnalysis(tags=PostTags(topics=["ai"]), events=[Event(title="x", date=NOW.date(), kind="deadline")], opened_program_ids=[], demo=True)
        post = await store.add_post("текст", analysis)
        await store.close()
        store = SQLiteStore(path)
        assert await store.get_user(1) == user and (await store.get_posts([post.id, 99])) == {post.id: post}
        await store.close()
    asyncio.run(run())


def test_dates_and_snippet():
    assert weekly_due(NOW) == dt.datetime(2026, 12, 28, 10, tzinfo=MOSCOW)
    assert weekly_due(dt.datetime(2026, 12, 28, 9, tzinfo=MOSCOW)).day == 28
    assert weekly_due(dt.datetime(2026, 12, 28, 10, tzinfo=MOSCOW)) == dt.datetime(2027, 1, 4, 10, tzinfo=MOSCOW)
    assert snippet("слово " * 100 + "https://example.org/a").endswith("https://example.org/a")
