"""Клиент общего API: сайт и бот получают одинаковые ответы."""

import datetime as dt

import httpx

from core.models import (
    ChatResponse, MatchResponse, PitchReviewResponse, PostAnalysis, Profile, Program,
    RecommendationResponse, ReviewResponse, SkillsResponse,
)
from core.office import ScreeningResponse
from core.security import INTERNAL_HEADER


class ApiError(Exception):
    """API недоступен или вернул ошибку. hint — готовое объяснение для человека, если оно есть."""

    hint = ""


class ApiClient:
    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None, key: str = "") -> None:
        # trust_env=False: системный прокси не должен перехватывать запросы к localhost.
        self._http = httpx.AsyncClient(base_url=base_url, timeout=45, transport=transport, trust_env=False,
                                       headers={INTERNAL_HEADER: key} if key else {})
        self._programs: dict[str, Program] = {}

    async def close(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs):
        try:
            response = await self._http.request(method, f"/api{path}", **kwargs)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            # Только тип ошибки: тело запроса может содержать идею студента.
            failure = ApiError(f"{path}: {type(error).__name__}")
            if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in {413, 422}:
                detail = error.response.json().get("detail")
                failure.hint = detail if isinstance(detail, str) else ""
            raise failure from None

    async def programs(self) -> dict[str, Program]:
        if not self._programs:
            self._programs = {row["id"]: Program.model_validate(row) for row in await self._request("GET", "/programs")}
        return self._programs

    async def ai_service(self) -> str | None:
        """Сервис, куда уходят тексты. None — работает демо."""
        return (await self._request("GET", "/config")).get("ai_service")

    async def recommend(self, profile: Profile) -> RecommendationResponse:
        return RecommendationResponse.model_validate(await self._request("POST", "/recommendations", json=profile.model_dump()))

    async def ask(self, question: str, profile: Profile | None, talk: list[tuple[str, str]] | None = None) -> ChatResponse:
        body = {"question": question, "profile": profile.model_dump() if profile else None,
                "history": [{"question": q, "answer": a} for q, a in talk or []]}
        return ChatResponse.model_validate(await self._request("POST", "/chat", json=body))

    async def review_idea(self, text: str) -> ReviewResponse:
        return ReviewResponse.model_validate(await self._request("POST", "/review/idea", json={"text": text}))

    async def review_pitch(self, pitch: bytes | str, target: str) -> PitchReviewResponse:
        is_pdf = isinstance(pitch, bytes)
        return PitchReviewResponse.model_validate(await self._request(
            "POST", "/review/pitch", params={"target": target},
            content=pitch if is_pdf else pitch.encode(),
            headers={"Content-Type": "application/pdf" if is_pdf else "text/plain; charset=utf-8"},
        ))

    async def screen_applications(self, table: bytes | None) -> ScreeningResponse:
        """None — условные заявки для показа."""
        path = "/office/applications" + ("" if table is not None else "/sample")
        return ScreeningResponse.model_validate(await self._request("POST", path, content=table or b"", headers={"Content-Type": "text/csv"}))

    async def extract_skills(self, text: str) -> SkillsResponse:
        return SkillsResponse.model_validate(await self._request("POST", "/experts/skills", json={"text": text}))

    async def match_experts(self, text: str, profile: Profile | None) -> MatchResponse:
        body = {"text": text, "profile": profile.model_dump() if profile else None}
        return MatchResponse.model_validate(await self._request("POST", "/experts/match", json=body))

    async def analyze_post(self, text: str, date: dt.date | None = None) -> PostAnalysis:
        """date — день публикации: от него считаются сроки вроде «до 20 января»."""
        body = {"text": text} | ({"date": date.isoformat()} if date else {})
        return PostAnalysis.model_validate(await self._request("POST", "/posts/analyze", json=body))
