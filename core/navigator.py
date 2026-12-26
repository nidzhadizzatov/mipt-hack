"""UI bridge. The ML team replaces the adapter, not the web or bot handlers."""

import asyncio
import importlib
import inspect
from collections.abc import Sequence
from typing import Protocol

from core.catalog import load_programs
from core.models import Answer, Profile, ProgramMatch
from core.settings import Settings


Talk = Sequence[tuple[str, str]]  # прошлые вопросы и ответы этой переписки, от старых к новым


class Navigator(Protocol):
    async def answer(self, question: str, profile: Profile | None, talk: Talk = ()) -> Answer: ...
    async def recommend(self, profile: Profile) -> list[ProgramMatch]: ...


class DemoNavigator:
    """Deterministic UI fixtures grounded in the saved catalog. No ML claims."""

    def __init__(self) -> None:
        self.programs = load_programs()

    async def recommend(self, profile: Profile) -> list[ProgramMatch]:
        # Demonstrates the contract. Quality/evaluation belongs to the ML module.
        choices = [p for p in self.programs if profile.stage in p.stages]
        if profile.stage in {"idea", "prototype"}:
            priority = ["fiztekh-idea", "grant-support", "pizza-pitch"]
        elif profile.stage == "customers":
            priority = ["pizza-pitch", "grant-support", "fiztekh-idea"]
        else:
            priority = ["fiztekh-idea", "pizza-pitch", "grant-support"]
        choices.sort(key=lambda p: priority.index(p.id) if p.id in priority else 99)
        return [ProgramMatch(program_id=p.id, reason=p.description) for p in choices[:2]]

    async def answer(self, question: str, profile: Profile | None, talk: Talk = ()) -> Answer:
        q = question.lower()
        keys = {
            "fiztekh-idea": ("иде", "акселера", "начать", "бесплат", "другого вуза", "без команд"),
            "grant-support": ("грант", "финанс", "стартап", "денег", "деньги"),
            "pizza-pitch": ("питч", "пицц", "эксперт", "инвестор", "встреч"),
            "tracker-school": ("трекер", "ментор"),
        }
        selected = next((p for p in self.programs if any(k in q for k in keys.get(p.id, ()))), None)
        if selected:
            return Answer(text=f"{selected.title}\n\n{selected.details}\n\n{selected.status_label}.", sources=[selected.source], confidence=0.8)
        return Answer(text="В сохранённых материалах нет точного ответа на этот вопрос. Его можно задать сотруднику ОСП — он поможет разобраться.", confidence=0)


class ModuleNavigator:
    def __init__(self, module: str) -> None:
        self.module = importlib.import_module(module)
        for name in ("answer", "recommend"):
            if not callable(getattr(self.module, name, None)):
                raise ValueError(f"{module} must expose {name}()")
        self._takes_talk = "talk" in inspect.signature(self.module.answer).parameters  # старым модулям переписку не передаём

    async def _invoke(self, name: str, *args):
        fn = getattr(self.module, name)
        if inspect.iscoroutinefunction(fn):
            return await fn(*args)
        result = await asyncio.to_thread(fn, *args)
        return await result if inspect.isawaitable(result) else result

    async def answer(self, question: str, profile: Profile | None, talk: Talk = ()) -> Answer:
        result = await self._invoke("answer", question, profile, *([talk] if self._takes_talk else []))
        return result if isinstance(result, Answer) else Answer.model_validate(result)

    async def recommend(self, profile: Profile) -> list[ProgramMatch]:
        result = await self._invoke("recommend", profile)
        return [item if isinstance(item, ProgramMatch) else ProgramMatch.model_validate(item) for item in result]


def build_navigator(settings: Settings) -> Navigator:
    return DemoNavigator() if settings.mode == "demo" else ModuleNavigator(settings.navigator_module)
