import asyncio

import httpx
import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Chat, Document, Message, User

from bot import texts
from bot.api import ApiClient
from bot.staff import experts_csv
from core.store import Expert
from tests.conftest import NOW, STAFF, buttons_of, texts_of


def bot_message(text, sender=42):
    return Message(message_id=7, date=NOW, chat=Chat(id=STAFF, type="supergroup"), text=text, from_user=User(id=sender, is_bot=True, first_name="B"))


def test_demo_scenario(harness):
    """Сценарий из ТЗ: старт → 2 вопроса → рекомендация → лист ожидания → подписка → пост о наборе."""
    async def run():
        h = harness()
        assert texts_of(await h.say("/start")) == [texts.WELCOME, texts.ASK_STAGE]
        assert "topic:idea:ai" in buttons_of(await h.tap("stage:idea"))
        calls = await h.tap("topic:idea:ai")
        assert "Физтех.Идея+" in texts_of(calls)[0] and "wait:fiztekh-idea" in buttons_of(calls)
        user = await h.store.get_user(1)
        assert not user.subscribed  # по умолчанию ничего не шлём
        await h.tap("wait:fiztekh-idea")

        await h.tap("topic:idea:ai", user=2)
        await h.tap("offer:yes", user=2)
        assert not (await h.store.get_user(2)).subscribed  # пока не выбрана частота
        await h.tap("freq:instant", user=2)
        await h.tap("sub:biotech", user=3)
        await h.tap("freq:instant", user=3)

        calls = await h.say("/simulate_post", user=9, chat=STAFF)
        assert [c.chat_id for c in calls] == [1, 2, STAFF]  # ждавший первым, BioTech не получает
        assert calls[0].text.startswith(texts.NOTIFY["waitlist"]) and "20.01.2027" in calls[-1].text

        await h.tap("stop")
        await h.tap("stop", user=2)
        calls = await h.say("/simulate_post", user=9, chat=STAFF)
        assert [c.chat_id for c in calls] == [STAFF]
    asyncio.run(run())


def test_question_and_handoff(harness):
    async def run():
        h = harness()
        calls = await h.say("Как получить грант?")
        assert "https://inc.mipt.ru/support" in buttons_of(calls) and "human" in buttons_of(calls)
        calls = await h.say("Какая <b>погода</b> на Марсе?")
        to_staff = next(c for c in calls if getattr(c, "chat_id", None) == STAFF)
        assert to_staff.text.startswith("Вопрос #u1\n") and "&lt;b&gt;" in to_staff.text and "Как получить грант?" in to_staff.text
        assert texts.HANDOFF_AUTO in texts_of(calls)

        calls = await h.say("Пишите на почту", user=9, chat=STAFF, reply_to_message=bot_message(to_staff.text))
        assert calls[0].chat_id == 1 and "Пишите на почту" in calls[0].text
        # Поддельный адрес из чужого сообщения или внутри вопроса не работает.
        assert not await h.say("x", user=9, chat=STAFF, reply_to_message=bot_message("Вопрос #u5\nx", sender=8))
        assert not await h.say("x", user=9, chat=STAFF, reply_to_message=bot_message("Привет\nВопрос #u5\n"))
    asyncio.run(run())


def test_human_button_and_no_staff_chat(harness):
    async def run():
        h = harness()
        assert texts_of(await h.say(texts.BTN_HUMAN)) == [texts.HANDOFF_ASK]
        assert texts.HANDOFF_SENT in texts_of(await h.say("Нужна встреча"))
        offline = harness(staff=None)
        assert texts_of(await offline.say(texts.BTN_HUMAN)) == [texts.HANDOFF_OFFLINE]
        assert texts.NO_ANSWER_OFFLINE in texts_of(await offline.say("Какая погода?"))
    asyncio.run(run())


def test_review_does_not_keep_the_idea(harness):
    async def run():
        h = harness()
        secret = "Секретная идея про дроны"
        await h.tap("review:idea")
        assert "Разбор идеи" in "".join(texts_of(await h.say(secret)))
        state = h.dp.fsm.get_context(h.bot, 1, 1)
        assert await state.get_state() is None and secret not in str(await state.get_data())
        await h.say(texts.BTN_HUMAN)
        assert secret not in str(await h.say("Помогите"))
    asyncio.run(run())


def test_pitch_file(harness):
    async def run():
        h = harness()
        await h.tap("review:umnik")
        docx = Document(file_id="1", file_unique_id="1", mime_type="application/msword", file_size=10)
        assert texts_of(await h.say(document=docx)) == [texts.PITCH_WRONG_FILE]
        assert "Презентацию для УМНИКа" in "".join(texts_of(await h.say("Текст презентации")))
        await h.tap("review:umnik")
        pdf = Document(file_id="1", file_unique_id="1", mime_type="application/pdf", file_size=10)
        assert "Презентацию для УМНИКа" in "".join(texts_of(await h.say(document=pdf)))
    asyncio.run(run())


def test_expert_form_and_export(harness):
    async def run():
        h = harness()
        for text in ("/expert", "Условный Эксперт", "@example"):
            await h.say(text)
        await h.say("Обучаю нейросети, помогал с заявкой на грант")
        assert texts_of(await h.say("текст вместо кнопки")) == [texts.USE_BUTTONS]
        await h.tap("form:industries:done")  # без выбора дальше не пускает
        assert await h.dp.fsm.get_context(h.bot, 1, 1).get_state() == "Form:industries"
        for data in ("form:industries:ai", "form:industries:done", "form:formats:mentor", "form:formats:done"):
            await h.tap(data)
        assert texts_of(await h.say("много")) == [texts.FORM_HOURS_WRONG]
        assert texts_of(await h.say("5")) == [texts.FORM_TAGS]
        assert texts_of(await h.tap("form:tags:done")) == [texts.FORM_DONE]
        expert = (await h.store.list_experts())[0]
        assert expert.tags == ("ai", "grants") and expert.hours == 5
        assert type((await h.say("/experts", user=9, chat=STAFF))[0]).__name__ == "SendDocument"
        assert texts_of(await h.say("/experts")) == [texts.STAFF_ONLY]
    asyncio.run(run())


def test_csv_neutralizes_formulas():
    row = experts_csv([Expert(1, "=1+1", "+7", "x", ("ai",), ("ai",), ("mentor",), 5)]).decode("utf-8-sig").splitlines()[1]
    assert row.startswith("'=1+1;'+7;x;ИИ")


def test_find_expert_and_menu_interrupts_dialog(harness):
    async def run():
        h = harness()
        await h.say(texts.BTN_EXPERT)
        assert texts_of(await h.say(texts.BTN_ASK)) == [texts.ASK_QUESTION]
        await h.say(texts.BTN_EXPERT)
        answer = "".join(texts_of(await h.say("Нужен человек из FinTech")))
        assert "Продакт в финтехе" in answer and texts.EXPERT_DEMO in answer
    asyncio.run(run())


def test_site_deep_link(harness):
    async def run():
        h = harness()
        assert "Записал" in texts_of(await h.say("/start wait_fiztekh-idea"))[-1]
        assert texts_of(await h.say("/start wait_nope"))[-1] == texts.PROGRAM_GONE
        assert (await h.store.get_user(1)).waitlist == {"fiztekh-idea"}
        assert texts_of(await h.say("/start human"))[-1] == texts.HANDOFF_ASK
        assert texts.HANDOFF_SENT in texts_of(await h.say("Вопрос с сайта"))
    asyncio.run(run())


@pytest.mark.parametrize("action", ["say", "tap"])
def test_api_down_is_reported(harness, action):
    def down(request):
        raise httpx.ConnectError("down")

    async def run():
        h = harness(api=ApiClient("http://test", httpx.MockTransport(down)))
        calls = await (h.say("Что такое пицца-питч?") if action == "say" else h.tap("topic:idea:ai"))
        assert texts.FAILED in texts_of(calls) and "human" in buttons_of(calls)
    asyncio.run(run())


def test_long_answer_is_split(harness):
    async def run():
        h = harness()
        original = h.api.ask

        async def long_answer(question, profile, talk):
            return (await original("грант", profile)).model_copy(update={"text": "слово <&> " * 1500})
        h.api.ask = long_answer
        calls = [c for c in await h.say("грант") if type(c).__name__ == "SendMessage"]
        assert len(calls) == 4 and all(c.reply_markup is None for c in calls[:-1])
    asyncio.run(run())


def test_catalog_cards(harness):
    async def run():
        h = harness()
        programs = await h.api.programs()
        assert buttons_of(await h.say("/programs")) == [f"program:{i}" for i in programs]
        for program in programs.values():
            card = next(c for c in await h.tap(f"program:{program.id}") if type(c).__name__ == "EditMessageMedia")
            assert program.short_title.split()[0] in card.media.caption and len(card.media.caption) <= 1024
            assert (f"wait:{program.id}" in buttons_of([card])) == (program.status == "closed")
        assert not any(type(c).__name__ == "EditMessageMedia" for c in await h.tap("program:nope"))
        assert texts_of(await h.say("/help")) == [texts.HELP]
    asyncio.run(run())


def test_bot_profile_fits_telegram_limits():
    assert len(texts.ABOUT) <= 512 and len(texts.ABOUT_SHORT) <= 120


def test_cancel_button_only_stops_its_own_dialog(harness):
    async def run():
        h = harness()
        state = h.dp.fsm.get_context(h.bot, 1, 1)
        assert "cancel:Dialog:idea" in buttons_of(await h.tap("review:idea"))
        await h.say("/expert")
        await h.tap("cancel:Dialog:idea")  # кнопка под старым сообщением
        assert await state.get_state() == "Form:name"
        assert texts_of(await h.tap("cancel:Form")) == [texts.CANCELLED]
        assert await state.get_state() is None
    asyncio.run(run())


def test_reminders_say_what_is_missing(harness):
    async def run():
        h = harness()
        assert "✓ ИИ" in str(await h.tap("sub:ai"))
        assert texts.REMINDERS_NEED_FREQUENCY in texts_of(await h.tap("reminders"))[0]
        assert "Включены" in texts_of(await h.tap("freq:weekly"))[0]
        await h.tap("sub:ai")
        assert texts.REMINDERS_NEED_TOPICS in texts_of(await h.tap("reminders"))[0]
        await h.tap("wait:fiztekh-idea")
        calls = await h.tap("stop:view")
        assert texts.REMINDERS_OFF in texts_of(calls)[0] and "stop:view" not in buttons_of(calls)
        assert not (await h.store.get_user(1)).waitlist
    asyncio.run(run())


def test_one_person_can_check_everything(harness):
    """Служебный чат — личный чат с ботом: подписка, рассылка и ответ на вопрос в одном окне."""
    async def run():
        h = harness(staff=1)
        assert "stages" in buttons_of(await h.tap("stage:idea"))
        assert texts_of(await h.tap("stages")) == [texts.ASK_STAGE]
        await h.tap("sub:grants")
        await h.tap("freq:instant")
        calls = await h.say("/post Открыт приём заявок на грант до 20 января")
        send = next(b for b in buttons_of(calls) if b.startswith("post:send"))
        assert any(t.startswith(texts.NOTIFY["topic"]) for t in texts_of(await h.tap(send)))
        await h.say(texts.BTN_HUMAN)
        calls = await h.say("Нужна встреча")
        question = next(t for t in texts_of(calls) if t.startswith("Вопрос #u1"))
        answer = texts_of(await h.say("Приходите завтра", reply_to_message=bot_message(question)))
        assert answer[0].startswith(texts.HANDOFF_REPLY) and answer[1] == texts.REPLY_SENT
        assert "STAFF_CHAT_ID" not in texts_of(await h.say("/id"))[0]
        assert "STAFF_CHAT_ID=2" in texts_of(await h.say("/id", user=2))[0]
    asyncio.run(run())


def test_recommendations_are_flipped_in_one_message(harness):
    async def run():
        h = harness()
        first = await h.tap("topic:idea:ai")
        assert "Физтех.Идея+" in texts_of(first)[0] and "offer:yes" in buttons_of(first)
        assert not any(type(c).__name__ == "SendMessage" for c in first)
        following = next(b for b in reversed(buttons_of(first)) if b.startswith("match:"))
        second = await h.tap(following)
        assert texts_of(second)[0].startswith(texts.RECOMMEND_TITLE) and texts_of(second) != texts_of(first)
        await h.say("/cancel")
        assert "programs" in buttons_of(await h.tap(following))  # подборка забыта, показываем карточку каталога
    asyncio.run(run())


def test_broken_picture_does_not_hide_the_card(harness):
    async def run():
        h = harness()
        original = h.tg.make_request

        async def refuse(bot, method, timeout=None):
            if type(method).__name__ in {"SendPhoto", "EditMessageMedia"}:
                raise TelegramBadRequest(method=method, message="wrong file")
            return await original(bot, method, timeout)
        h.tg.make_request = refuse
        assert texts_of(await h.say("/start")) == [texts.WELCOME, texts.ASK_STAGE]
        assert "Физтех.Идея+" in texts_of(await h.tap("program:fiztekh-idea"))[0]
    asyncio.run(run())


def test_expert_for_the_request_comes_first(harness):
    async def run():
        h = harness()
        await h.tap("topic:idea:ai")
        await h.say(texts.BTN_EXPERT)
        answer = texts_of(await h.say("Проверить заявку на грант"))[0]
        assert answer.index("Консультант по заявкам") < answer.index("Ментор по ИИ")
        await h.tap("review:idea")
        assert "<b>Рынок</b>" in texts_of(await h.say("Идея"))[-1]
    asyncio.run(run())


def test_company_offer_reaches_only_those_who_agreed(harness):
    """Контакт уходит Офису только после «Интересно», повторное нажатие не считается."""
    async def run():
        from bot.offers import broadcast
        from core.offers import OfferDraft, wants
        h = harness()
        for user in (1, 2):
            await h.tap("sub:ai", user=user)
        await h.tap("offers:toggle")
        offer = await h.store.add_offer(OfferDraft(
            company="Завод <1>", title="ML-инженер", kind="job", topic="ai", students="3–4 курс, технические направления", work_format="hybrid",
            schedule="20 часов в неделю", duties="- Обучать модели\n• Проверять качество", skills="Python и основы ML"), NOW.date())
        users = [u for u in await h.store.list_users() if wants(u, "ai")]
        assert [u.id for u in users] == [1] and not wants(users[0], "biotech")
        assert await broadcast(h.bot, offer, users) == 1 and "&lt;1&gt;" in h.tg.calls[-1].text and "• Обучать модели\n• Проверять" in h.tg.calls[-1].text

        assert STAFF not in [getattr(c, "chat_id", None) for c in await h.tap("deal:no:1")]
        to_staff = next(c for c in await h.tap("deal:yes:1") if getattr(c, "chat_id", None) == STAFF)
        assert "tg://user?id=1" in to_staff.text
        assert STAFF not in [getattr(c, "chat_id", None) for c in await h.tap("deal:yes:1")]
        assert (await h.store.get_offer(1)).interested == 1
        assert (await h.say("Созвонимся", user=9, chat=STAFF, reply_to_message=bot_message(to_staff.text)))[0].chat_id == 1
        await h.tap("deal:off:1")
        assert not (await h.store.get_user(1)).offers
    asyncio.run(run())


def test_thanks_is_not_a_question(harness):
    async def run():
        h = harness()
        for text in ("Спасибо!", "привет", "👍"):
            calls = await h.say(text)
            assert [c.chat_id for c in calls] == [1]  # сотруднику не пересылаем
        assert not await h.store.list_gaps(10)
    asyncio.run(run())
