import asyncio
import dataclasses
import datetime as dt
import json
import re
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from backend.app import create_app
from bot import texts
from core.faq import ready_answer
from core.models import Post, Profile
from core.settings import Settings
from core.search import Search, terms
from core.security import INTERNAL_HEADER
from llm import client, experts, navigator, reminder, reviewer
from llm.knowledge import CUT, Knowledge, render

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def qwen(monkeypatch):
    """Подменяет сеть: replies — ответы сервисов по порядку, calls — что им отправили."""
    class Fake:
        replies, calls = [], []

        def handler(self, request):
            self.calls.append(request)
            reply = self.replies.pop(0)
            if isinstance(reply, httpx.Response):
                return reply
            content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    fake = Fake()
    fake.replies, fake.calls = [], []
    for name, value in {"LLM_API_KEY": "k1", "CLOUDFLARE_ACCOUNT_ID": "acc", "CLOUDFLARE_API_TOKEN": "k2", "LLM_MODEL": "", "LLM_BASE_URL": "", "CLOUDFLARE_MODEL": "", "LLM_BACKUP_MODEL": "off"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(client, "_resting", {})
    original = client.ask
    monkeypatch.setattr(client, "ask", lambda *a, **kw: original(*a, **kw, transport=httpx.MockTransport(fake.handler)))
    monkeypatch.setattr(navigator, "cache", navigator.Cache())
    monkeypatch.setattr(reminder, "_cache", navigator.Cache())
    monkeypatch.setattr(navigator, "today", lambda: dt.date(2026, 12, 23))
    return fake


def draft(text="ОСП помогает подготовить заявку.", kind="answer", sources=("program:grant-support",)):
    return {"kind": kind, "text": text, "sources": list(sources)}


def test_answer_has_source_and_is_cached(qwen):
    qwen.replies = [draft()]
    result = asyncio.run(navigator.answer("Как оформить грант?", None))
    assert str(result.sources[0].url) == "https://inc.mipt.ru/support" and result.confidence >= 0.6
    assert asyncio.run(navigator.answer("как оформить  грант?", None)) == result and len(qwen.calls) == 1
    body = json.loads(qwen.calls[0].content)
    assert body["model"] == "qwen/qwen3.8-27b" and body["response_format"]["json_schema"]["strict"]
    assert "23.12.2026" in body["messages"][0]["content"]


@pytest.mark.parametrize("bad", [
    draft(kind="unknown"),
    draft(sources=["program:nope"]),
    draft(sources=[]),
    draft(text="Грант 777 000 рублей, заявки до 31 февраля."),
])
def test_unproven_answers_go_to_staff(qwen, bad):
    qwen.replies = [bad]
    app = TestClient(create_app(Settings(mode="live")))
    reply = app.post("/api/chat", json={"question": "Есть ли у Офиса столовая?"}).json()
    assert reply["needs_handoff"] and "777" not in reply["text"]


def test_numbers_are_compared_by_value():
    known = "Победители получат 1 000 000 рублей, приём до 01.12.2026"
    assert not navigator.invented_numbers("1. Дают 1000000 рублей.\n2. Приём до 1 декабря 2026.", known)
    assert navigator.invented_numbers("Дают 2 000 000", known) == {"2000000"}


def test_fallback_when_limit_is_over(qwen):
    qwen.replies = [httpx.Response(429, headers={"retry-after": "900"}), "<think>\n</think>\n" + json.dumps(draft())]
    result = asyncio.run(navigator.answer("Грант?", None))
    assert result.sources and [c.url.host for c in qwen.calls] == ["api.groq.com", "api.cloudflare.com"]


def test_button_questions_are_answered_without_the_model(qwen):
    """Вопросы, которые предлагают сайт и бот, обязаны работать всегда."""
    site = re.search(r"const prompts = \[(.+?)\];", (ROOT / "web/src/App.tsx").read_text("utf-8"))[1]
    questions = {*re.findall(r"'(.+?)'", site), *texts.SAMPLE_QUESTIONS}
    app = TestClient(create_app(Settings(mode="live")))
    for question in questions:
        reply = app.post("/api/chat", json={"question": f" {question.upper()} "}).json()
        assert not reply["needs_handoff"] and reply["sources"], question
    assert len(questions) >= 4 and not qwen.calls
    assert ready_answer("Что такое пицца-питч и сколько стоит вход?") is None


def test_follow_up_question_keeps_the_talk(qwen):
    qwen.replies = [draft()] * 2
    app = TestClient(create_app(Settings(mode="live")))
    ask = lambda history: app.post("/api/chat", json={"question": "а в пицца-питче?", "history": history})  # noqa: E731
    assert ask([{"question": "Какие вузы могут участвовать?", "answer": "Студенты любых вузов."}]).status_code == 200
    assert ask([]).status_code == 200 and len(qwen.calls) == 2  # без переписки это другой вопрос, память не путает их
    first, second = (json.loads(call.content)["messages"][1]["content"] for call in qwen.calls)
    assert "Студент: Какие вузы могут участвовать?" in first and "Переписка" not in second


def test_talk_goes_on_without_any_model(monkeypatch):
    """Сеть на показе может пропасть: продолжения и опечатки понимаем и сами."""
    monkeypatch.setattr(client, "providers", lambda: [])
    talk = []
    for question, expected in (("с каких вузов можно участвовать", "разных университетов"), ("а в пицца путче", "зрителем"),
                               ("а это платно?", "не сказано"), ("а когда ближайший?", "17 декабря")):
        reply = asyncio.run(navigator.answer(question, None, talk))
        assert expected in reply.text and reply.sources, question
        talk.append((question, reply.text))


def test_free_price_is_not_invented(qwen):
    qwen.replies = [draft("Пицца-питч бесплатный, приходите.", sources=["program:pizza-pitch"])]
    assert "не сказано" in asyncio.run(navigator.answer("Пицца-питч платный?", None)).text


def test_silence_in_the_materials_is_not_a_no(qwen):
    for question, text in (("ОСП оплачивает проживание?", "ОСП не оплачивает проживание."), ("Все бесплатно?", "Все программы ОСП бесплатные.")):
        qwen.replies = [draft(text, sources=["program:fiztekh-idea"])]
        result = asyncio.run(navigator.answer(question, None))
        assert result.confidence < 0.6 or text not in result.text, question
    assert "не сказано" in asyncio.run(navigator.answer("Вы берёте долю в стартапе?", None)).text  # без модели


def test_partial_answer_is_shown_without_guesses(qwen):
    qwen.replies = [draft("Пицца-питч для основателей. Вероятно, можно всем.", kind="partial", sources=["program:pizza-pitch"])]
    result = asyncio.run(navigator.answer("Кому можно на питч?", None))
    assert result.text == "Пицца-питч для основателей." and result.confidence >= 0.6


def test_busy_model_is_replaced_by_an_excerpt(qwen):
    def ask(question):
        qwen.replies = [httpx.Response(429, headers={"retry-after": "900"}), httpx.Response(500)]
        return app.post("/api/chat", json={"question": question})
    app = TestClient(create_app(Settings(mode="live")))
    reply = ask("Участие в акселераторе платное?").json()
    assert "бесплатное" in reply["text"]
    assert ask("Кто победил в игровом треке?").json()["text"].startswith(navigator.EXCERPT_NOTE)
    assert reply["sources"][0]["url"] == "https://inc.mipt.ru/fi11"
    assert "1 000 000" in ask("Сколько денег дают в Студенческом стартапе?").json()["text"]
    for question in ("Какая погода будет завтра?", "Дадут ли мне общежитие?"):
        assert ask(question).status_code == 503
    assert ask("Привет").json()["needs_handoff"] is False  # на приветствие модель не нужна
    client._resting.clear()
    qwen.replies = [draft()]  # лимит вернулся: выдержка не застряла в памяти
    assert app.post("/api/chat", json={"question": "Участие в акселераторе платное?"}).json()["text"] == draft()["text"]


def test_all_services_down(qwen, caplog):
    qwen.replies = [httpx.Response(500), httpx.Response(500)]
    app = TestClient(create_app(Settings(mode="live")))
    assert app.post("/api/chat", json={"question": "секретный дрон"}).status_code == 503
    assert "секретный" not in caplog.text and "k1" not in caplog.text
    qwen.replies = [httpx.Response(500), httpx.Response(500)]
    assert app.post("/api/recommendations", json={"stage": "idea", "topic": "ai"}).json()["matches"]


def test_recommend_ignores_unknown_programs(qwen):
    qwen.replies = [{"matches": [{"program_id": "nope", "reason": "x"}, {"program_id": "program:pizza-pitch", "reason": "Получите отзывы."}]}]
    result = asyncio.run(navigator.recommend(Profile(stage="customers", topic="fintech")))
    assert [m.program_id for m in result] == ["pizza-pitch"]


def test_posts_are_found_and_fresh_ones_win():
    found = [d.id for d in Knowledge().search("Когда пицца-питч?", dt.date(2026, 12, 23)) if d.date]
    assert found[0] == "post:1967"  # декабрьский анонс важнее октябрьского


def test_search_ignores_endings_and_common_words():
    assert terms("Посоветуйте книги, где есть гранты") == terms("посоветую книг: грантов") == ["посов", "книг", "грант"]
    assert Search(["книга о стартапах", "аренда зала"]).scores("Какие книги прочесть?")[1] == 0
    assert list(Search([]).scores("книги")) == [] and list(Search(["", "x"]).scores("книги")) == [0, 0]


def test_pitch_scores_follow_criteria(qwen):
    names = reviewer.TARGETS["umnik"][1]
    qwen.replies = [{"scores": [{"criterion": names[0], "score": 14}, {"criterion": "Выдуманный", "score": 5}], "fixes": ["Добавьте план"]}]
    review = asyncio.run(reviewer.review_pitch("Текст", "umnik"))
    assert review.score_by_criterion == {names[0]: 10}


def test_pdf_without_text_does_not_reach_the_model(qwen):
    writer, out = PdfWriter(), BytesIO()
    writer.add_blank_page(100, 100)
    writer.write(out)
    for data in (out.getvalue(), b"%PDF-1.4 broken"):
        assert asyncio.run(reviewer.review_pitch(data, "umnik")).fixes == [reviewer.NO_TEXT]
    assert not qwen.calls


def test_post_is_marked_in_one_request(qwen):
    qwen.replies = [{"topics": ["grants"], "audience": "student", "type": "announcement", "events": [
        {"title": "Приём заявок", "date": "2027-01-20", "kind": "deadline"}, {"title": "Выдумка", "date": "2027-03-08", "kind": "event_start"}]}]
    post = Post(text="Заявки на грант до 20 января", date=dt.date(2026, 12, 23))

    async def run():
        return await reminder.classify(post), await reminder.extract_deadlines(post)
    tags, events = asyncio.run(run())
    assert tags.topics == ["grants"] and [e.date.isoformat() for e in events] == ["2027-01-20"] and len(qwen.calls) == 1


def test_model_picks_from_the_shortlist(qwen):
    qwen.replies = [{"experts": [
        {"expert_id": "[syn-25]", "reason": "Проверит смету заявки."}, {"expert_id": "syn-25", "reason": "повтор"},
        {"expert_id": "syn-06", "reason": "Не из списка."}, {"expert_id": "syn-26", "reason": " "}]}]
    app = TestClient(create_app(Settings(experts_module="llm.experts", internal_key="k")))
    reply = app.post("/api/experts/match", json={"text": "Проверить заявку на грант УМНИК"}, headers={INTERNAL_HEADER: "k"}).json()
    assert [(m["expert_id"], m["reason"]) for m in reply["matches"]] == [("syn-25", "Проверит смету заявки.")]
    assert reply["demo"] and reply["matches"][0]["synthetic"]  # бот обязан сказать, что люди условные


def test_experts_are_found_without_the_model(qwen):
    qwen.replies = [httpx.Response(500), httpx.Response(500)]
    found = asyncio.run(experts.match_experts("Проверить заявку на грант УМНИК", None))
    assert found[0].expert_id in {"syn-25", "syn-26"} and len(found) == 3
    qwen.replies = [httpx.Response(500), httpx.Response(500)]
    assert asyncio.run(experts.match_experts("абракадабра", None)) == []


def test_skills_are_limited_to_known_topics(qwen):
    qwen.replies = [{"tags": ["ai", "grants"]}, {"tags": ["кулинария"]}, {"tags": ["кулинария"]}]
    assert asyncio.run(experts.extract_skills("Учу нейросети")) == ["ai", "grants"]
    with pytest.raises(client.LLMError):
        asyncio.run(experts.extract_skills("Готовлю"))


def test_synthetic_experts_are_marked_as_such():
    assert len({e.id for e in experts.experts}) == 36 and all(e.name.startswith("Условный эксперт") for e in experts.experts)


def test_key_turns_ai_on(monkeypatch):
    for name in ("APP_MODE", "REMINDER_MODULE", "REVIEWER_MODULE", "EXPERTS_MODULE", "NAVIGATOR_MODULE", "LLM_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"):
        monkeypatch.setenv(name, "")
    assert Settings.from_env().mode == "demo"
    monkeypatch.setenv("LLM_API_KEY", "k")
    settings = Settings.from_env()
    assert (settings.mode, settings.reviewer_module, settings.experts_module, settings.ai_service) == ("live", "llm.reviewer", "llm.experts", "Groq")
    assert "'k'" not in repr(client.providers())


def test_cut_post_is_marked():
    knowledge = Knowledge()
    text = render(knowledge.search("Какие кейсы в чемпионате Физтех.Решение?", dt.date(2026, 12, 23)))
    assert "3. Цифровые продукты и ИИ" in text  # список кейсов целиком
    assert CUT in render([dataclasses.replace(knowledge.posts[0], text="слово " * 1000)])
