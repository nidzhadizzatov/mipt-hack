"""То, что попадает в навигатор и рассылку на ходу: ответы сотрудников и новые посты канала."""

import asyncio
import datetime as dt

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import hosted
from bot import texts
from bot.api import ApiError
from bot.channel_sync import ChannelSync
from bot.delivery import MOSCOW
from bot.handoff import student_question
from core import channel, live
from core.reminders import User
from core.store import ChannelPost, Expert, SQLiteStore, StaffAnswer
from llm.knowledge import Knowledge, render
from tests.conftest import STAFF, buttons_of, texts_of
from tests.test_bot import bot_message

NOW = dt.datetime(2026, 12, 24, 12, tzinfo=MOSCOW)
TODAY = NOW.date()


@pytest.fixture(autouse=True)
def clean_live():
    live.update(live.LiveKnowledge())
    yield
    live.update(live.LiveKnowledge())


def html(*posts):
    return "".join(
        f'<div class="tgme_widget_message" data-post="{channel.CHANNEL}/{i}"><div class="tgme_widget_message_text js-message_text" dir="auto">'
        f'{text}</div><time datetime="2026-12-{day}T10:00:00+03:00">10:00</time></div>' for i, day, text in posts)


def test_channel_page_is_parsed():
    posts = channel.parse(html(
        (5, 20, 'Набор <b>открыт</b>!<br/><a href="https://example.org/form?a=1&amp;b=2">Регистрация</a>'),
        (6, 21, '<div>внутри</div> и после'), (7, 22, '<a href="https://osp.ru/">osp.ru</a>')))
    assert posts[0] == ChannelPost(5, dt.date(2026, 12, 20), "Набор открыт!\nРегистрация\nhttps://example.org/form?a=1&b=2")
    assert [p.text for p in posts[1:]] == ["внутри и после", "osp.ru"]


def test_only_new_posts_are_fetched():
    asked = []

    def page(request):
        asked.append(request.url.query.decode())
        return httpx.Response(200, text=html((3, 20, "три"), (4, 21, "четыре")) if "before=5" in asked[-1] else html((5, 22, "пять"), (6, 23, "шесть")))
    posts = asyncio.run(channel.fetch_new(3, transport=httpx.MockTransport(page)))
    assert [p.id for p in posts] == [4, 5, 6] and asked == ["", "before=5"]


def sync_with(h, *posts):
    async def fetch(after):
        return [p for p in posts if p.id > after]
    return ChannelSync(h.bot, h.api, h.store, h.dp["publisher"], STAFF, fetch)


def trust(h):
    """Разметка будто от настоящей модели, а не от демо-правил."""
    original = h.api.analyze_post

    async def analyze(text, date=None):
        return (await original(text, date)).model_copy(update={"demo": False})
    h.api.analyze_post = analyze


def test_new_announcement_reaches_subscribers_once(harness):
    async def run():
        h = harness()
        trust(h)
        await h.store.save_user(User(1, topics={"grants"}, frequency="instant"))
        await h.store.save_user(User(2, waitlist={"fiztekh-idea"}))
        posts = [ChannelPost(9001, TODAY, "Открыт набор на Физтех.Идею+. " + "Подробности. " * 400),
                 ChannelPost(9002, TODAY, "Прошёл вебинар про гранты"),
                 ChannelPost(9003, TODAY - dt.timedelta(days=9), "Открыт приём заявок на грант")]
        assert await sync_with(h, *posts).sync(NOW) == 3
        assert [c.chat_id for c in h.tg.calls] == [2, STAFF, STAFF]  # отчёт и старая новость подписчику не нужны
        assert "https://t.me/phystech_accelerators/9001" in h.tg.calls[0].text and len(h.tg.calls[0].text) < 4096
        assert "Лист ожидания, первыми: 1" in h.tg.calls[1].text and "Открыт набор на Физтех.Идею+" in h.tg.calls[1].text
        assert "Прошёл вебинар про гранты" in h.tg.calls[2].text and texts.POST_TYPES["report"] in h.tg.calls[2].text
        assert [p.id for p in live.current().posts] == [9001, 9002, 9003]
        h.tg.calls.clear()
        assert await sync_with(h, *posts).sync(NOW) == 0 and not h.tg.calls
    asyncio.run(run())


def test_post_waits_until_the_model_is_back(harness):
    async def run():
        h = harness()
        await h.store.save_user(User(1, topics={"grants"}, frequency="instant"))
        post = ChannelPost(9001, TODAY, "Открыт приём заявок на грант")
        original = h.api.analyze_post

        async def down(text, date=None):
            raise ApiError("x")
        h.api.analyze_post = down
        with pytest.raises(ApiError):
            await sync_with(h, post).sync(NOW)
        assert not await h.store.list_channel_posts() and not h.tg.calls
        h.api.analyze_post = original
        await sync_with(h, post).sync(NOW)
        assert [c.chat_id for c in h.tg.calls] == [STAFF]  # разметили правила без модели: подписчикам сами не шлём
    asyncio.run(run())


def plain(text):
    return text.replace("<i>", "").replace("</i>", "")


def test_staff_answer_becomes_knowledge(harness):
    async def run():
        h = harness()
        await h.say("Сколько стоит обед в столовой?")
        await h.say(texts.BTN_HUMAN)
        asked = "Можно ли прийти\n\nс собакой? Мой ник @student_anna, тел. +7 (999) 123-45-67"
        question = next(t for t in texts_of(await h.say(asked)) if t.startswith("Вопрос"))
        assert "столовой" in question
        calls = await h.say("Да, на пицца-питч можно с собакой.", user=9, chat=STAFF, reply_to_message=bot_message(plain(question)))
        add = buttons_of(calls)[0]
        assert not await h.store.list_answers()  # пока сотрудник не подтвердил, бот этого не знает
        assert not texts_of(await h.tap(add)) and not await h.store.list_answers()  # студент подтвердить не может
        calls = await h.tap(add, user=9, chat=STAFF)
        assert texts_of(calls) == [texts.ANSWER_ADDED]
        saved = live.current().answers[0]
        assert saved.question == "Можно ли прийти\n\nс собакой? Мой ник [контакт], тел. [контакт]"
        assert "с собакой" in texts_of(await h.say("/answers", user=9, chat=STAFF))[0]
        assert texts_of(await h.tap(f"answer:drop:{saved.id}", user=9, chat=STAFF)) == [texts.ANSWERS_EMPTY]
        assert not live.current().answers and texts_of(await h.say("/answers")) == [texts.STAFF_ONLY]
        await h.store.delete_answer(saved.id)
        assert not texts_of(await h.tap(add, user=9, chat=STAFF))  # уже удалено
    asyncio.run(run())


def test_question_is_cut_out_of_the_staff_message():
    text = "Вопрос #u1\nПрофиль: не заполнен\n\nГде офис?\n\nОтветьте реплаем, и студент получит ответ."
    assert student_question(text) == "Где офис?"
    assert student_question("Вопрос #u1\nчто-то другое") is None and student_question(None) is None


def test_navigator_sees_staff_answers_and_new_posts():
    old = Knowledge()
    fresh = Knowledge(live.LiveKnowledge(
        (StaffAnswer(3, "Можно ли прийти с собакой?", "Да, если она на поводке.", TODAY),),
        (ChannelPost(9001, TODAY, "Конкурс роботов-собак пройдёт в январе"),)))
    ids = [d.id for d in fresh.search("Можно ли с собакой?", TODAY)]
    assert ids[7] == "answer:3" and "post:9001" in ids and "answer:3" not in [d.id for d in old.search("Можно ли с собакой?", TODAY)]
    assert "[answer:3] от 24.12.2026\nВопрос студента" in render(fresh.search("собакой", TODAY))


def test_api_survives_a_broken_database():
    attempts = []

    async def connect():
        attempts.append(1)
        if len(attempts) < 3:
            raise OSError("база недоступна")
        store = SQLiteStore(":memory:")
        await store.save_channel_post(ChannelPost(1, TODAY, "x"))
        return store

    async def run():
        job = asyncio.create_task(live.follow(connect, every=0.001))
        while not live.current().posts:
            await asyncio.sleep(0.001)
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
    asyncio.run(asyncio.wait_for(run(), 5))
    assert len(attempts) == 3


def test_staff_finds_a_real_expert(harness):
    async def run():
        h = harness()
        await h.store.save_expert(Expert(1, "Анна <Пример>", "@anna", "Проверяю заявки на гранты", ("grants",), ("ai",), ("mentor",), 5))
        await h.store.save_expert(Expert(2, "Олег Пример", "@oleg", "Делаю мобильные игры", ("gametech",), ("gametech",), ("mentor",), 5))
        found = texts_of(await h.say("/match проверить заявку на грант", user=9, chat=STAFF))[0]
        assert "Анна &lt;Пример&gt;" in found and "@anna" in found and "Олег" not in found
        assert texts_of(await h.say("/match", user=9, chat=STAFF)) == [texts.MATCH_EMPTY]
        assert texts_of(await h.say("/match заявка")) == [texts.STAFF_ONLY]
    asyncio.run(run())


def test_one_process_for_hosting(monkeypatch, tmp_path):
    """Сайт, API и бот вместе. Бот ходит в API без сети, его поломка сайт не роняет."""
    seen = {}

    async def fake_bot(token, staff, api, store, *, handle_signals):
        seen.update(programs=len(await api.programs()), signals=handle_signals, posts=await store.list_channel_posts())
        raise RuntimeError("бот сломался")
    for name, value in {"BOT_TOKEN": "42:TEST", "STAFF_CHAT_ID": "", "DATABASE_URL": "", "DATA_KEY": "", "BOT_DB": str(tmp_path / "b.sqlite3"), "RENDER_EXTERNAL_URL": ""}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(hosted, "run_bot", fake_bot)
    with TestClient(hosted.app) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/programs").status_code == 200
    assert seen == {"programs": 7, "signals": False, "posts": []}
