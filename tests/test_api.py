import datetime as dt
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from core.demo import DemoReminder
from core.models import Post, PostAnalysis, PostTags, Profile
from core.reminders import User, opened_programs, plan_delivery
from core.catalog import load_programs
from core.settings import Settings


@pytest.fixture
def client():
    return TestClient(create_app(Settings()))


def test_recommend_and_chat(client):
    matches = client.post("/api/recommendations", json={"stage": "idea", "topic": "ai"}).json()["matches"]
    assert 1 <= len(matches) <= 2
    assert client.post("/api/chat", json={"question": "Какая погода?"}).json()["needs_handoff"]


def test_real_module_replaces_demo(monkeypatch):
    async def extract_skills(text):
        return ["ИИ", "grants", "ai"]  # названия и id равноправны

    module = SimpleNamespace(extract_skills=extract_skills, match_experts=lambda text, profile: [
        {"expert_id": str(i), "score": 0.5, "reason": "ok"} for i in range(5)])
    monkeypatch.setitem(sys.modules, "fake_experts", module)
    client = TestClient(create_app(Settings(experts_module="fake_experts")))
    assert client.post("/api/experts/skills", json={"text": "x"}).json() == {"tags": ["ai", "grants"], "demo": False}
    assert len(client.post("/api/experts/match", json={"text": "x"}).json()["matches"]) == 3


def test_broken_module_gives_503_without_leaking_text(monkeypatch, caplog):
    def fail(text, *args):
        raise RuntimeError(text)

    monkeypatch.setitem(sys.modules, "fake_reviewer", SimpleNamespace(review_idea=fail, review_pitch=fail))
    client = TestClient(create_app(Settings(reviewer_module="fake_reviewer")))
    assert client.post("/api/review/idea", json={"text": "секрет"}).status_code == 503
    assert "секрет" not in caplog.text


def test_pitch_validation(client):
    url, pdf = "/api/review/pitch?target=umnik", {"Content-Type": "application/pdf"}
    assert client.post(url, content=b"not a pdf", headers=pdf).status_code == 422
    assert client.post(url, content=b"%PDF-1.4", headers=pdf).status_code == 200
    assert client.post(url, content="текст".encode()).status_code == 200
    assert client.post("/api/review/pitch?target=other", content=b"x").status_code == 422


@pytest.mark.parametrize(("text", "expected"), [
    ("Открыт набор на Физтех.Идею+", ["fiztekh-idea"]),
    ("Набор на Физтех.Идею закрыт", []),
    ("Физтех.Идея: приглашаем на встречу", []),
    ("Регистрация на Пицца-питч", ["pizza-pitch"]),
])
def test_opened_programs(text, expected):
    assert opened_programs(text, DemoReminder().classify(Post(text=text)), load_programs()) == expected


def test_dates():
    found = DemoReminder().extract_deadlines(Post(text="Заявки до 20 января, старт 5 марта 2027, 10 машин, 31 февраля", date=dt.date(2026, 12, 23)))
    assert [(e.date.isoformat(), e.kind) for e in found] == [("2027-01-20", "deadline"), ("2027-03-05", "event_start")]


def test_staff_posts_do_not_reach_students():
    user = User(1, Profile(stage="idea", topic="ai"), {"ai"}, "instant")
    tags = PostTags(topics=["ai"], type="announcement", audience="university_staff")
    assert plan_delivery(PostAnalysis(tags=tags, events=[], opened_program_ids=[], demo=True), [user]).instant == []


def test_office_is_closed_and_hides_personal_data():
    """Заявки видны только по коду, имена и контакты отбрасываем до разбора."""
    from core.office import SAMPLE, parse
    from core.security import OFFICE_HEADER, office_code

    client = TestClient(create_app(Settings(internal_key="key")))
    table = SAMPLE.read_bytes()
    assert client.post("/api/office/applications", content=table).status_code == 403
    items = client.post("/api/office/applications", content=table, headers={OFFICE_HEADER: office_code("key")}).json()["items"]
    assert len(items) == 6 and "Не указана команда" in str(items)
    assert not any("@" in app.model_dump_json() or "заявитель" in app.model_dump_json() for app in parse(table))
