import asyncio
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from core.catalog import load_programs
from core.demo import DemoExperts, DemoReminder, DemoReviewer
from core.models import (
    ChatRequest, ChatResponse, Event, ExpertMatch, MatchRequest, MatchResponse, PitchReview,
    PitchReviewResponse, PitchTarget, Post, PostAnalysis, PostTags, Profile, RecommendationResponse,
    Review, ReviewResponse, SkillsResponse, Tag, TextRequest,
)
from core.modules import MLModule
from core.navigator import Navigator, build_navigator
from core.reminders import opened_programs
from core.settings import Settings

logger = logging.getLogger(__name__)
MAX_PITCH_BYTES = 20 * 1024 * 1024


def create_app(settings: Settings | None = None, navigator: Navigator | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    navigator = navigator or build_navigator(settings)
    programs = load_programs()
    program_ids = {p.id for p in programs}
    reminder = MLModule(settings.reminder_module, DemoReminder(), ("classify", "extract_deadlines"))
    reviewer = MLModule(settings.reviewer_module, DemoReviewer(), ("review_idea", "review_pitch"))
    experts = MLModule(settings.experts_module, DemoExperts(), ("extract_skills", "match_experts"))
    app = FastAPI(title="ОСП МФТИ · общий API", version="0.1.0")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": settings.mode}

    @app.get("/api/config")
    def config():
        return {"mode": settings.mode, "telegram_url": f"https://t.me/{settings.bot_username}" if settings.bot_username else None, "contact_email": "inc@mipt.ru"}

    @app.get("/api/programs")
    def list_programs():
        return programs

    @app.post("/api/recommendations", response_model=RecommendationResponse)
    async def recommendations(profile: Profile):
        try:
            async with asyncio.timeout(12):
                matches = await navigator.recommend(profile)
            if any(m.program_id not in program_ids for m in matches):
                raise ValueError("Unknown program id returned by navigator")
            return RecommendationResponse(matches=matches, mode=settings.mode)
        except Exception:
            logger.exception("Recommendations unavailable")
            raise HTTPException(503, "Подбор временно недоступен. Попробуйте ещё раз или откройте каталог.") from None

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest):
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "Напишите вопрос")
        try:
            async with asyncio.timeout(12):
                answer = await navigator.answer(question, request.profile)
            needs_handoff = answer.confidence < settings.handoff_threshold or not answer.sources
            # Unsourced/high-uncertainty drafts must never reach the user as answers.
            if needs_handoff:
                return ChatResponse(text="В материалах ОСП нет достаточно точного ответа. Задайте вопрос сотруднику — он поможет разобраться.", sources=[], confidence=answer.confidence, needs_handoff=True, mode=settings.mode)
            return ChatResponse(**answer.model_dump(), needs_handoff=False, mode=settings.mode)
        except Exception:
            logger.exception("Navigator unavailable")
            raise HTTPException(503, "Ассистент временно недоступен. Попробуйте ещё раз или свяжитесь с ОСП.") from None

    async def run_module(module: MLModule, name: str, schema, *args, timeout: float):
        try:
            async with asyncio.timeout(timeout):
                return await module.call(name, schema, *args)
        except Exception as error:
            # Только тип ошибки: в тексте исключения может оказаться идея или презентация.
            logger.error("ML module call failed: %s (%s)", name, type(error).__name__)
            raise HTTPException(503, "Сервис временно недоступен. Попробуйте ещё раз или свяжитесь с ОСП.") from None

    @app.post("/api/review/idea", response_model=ReviewResponse)
    async def review_idea(request: TextRequest):
        review = await run_module(reviewer, "review_idea", Review, request.text, timeout=40)
        return ReviewResponse(**review.model_dump(), demo=reviewer.demo)

    @app.post("/api/review/pitch", response_model=PitchReviewResponse)
    async def review_pitch(request: Request, target: PitchTarget):
        """Тело запроса — PDF (application/pdf) или текст презентации в UTF-8."""
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_PITCH_BYTES:
                raise HTTPException(413, "Файл больше 20 МБ. Пришлите сжатую версию.")
        if request.headers.get("content-type", "").startswith("application/pdf"):
            if not body.startswith(b"%PDF-"):
                raise HTTPException(422, "Не получилось прочитать файл. Нужен PDF.")
            pitch: bytes | str = bytes(body)
        else:
            pitch = body.decode("utf-8", errors="replace").strip()
            if not pitch:
                raise HTTPException(422, "Пришлите PDF или текст презентации.")
        review = await run_module(reviewer, "review_pitch", PitchReview, pitch, target, timeout=40)
        return PitchReviewResponse(**review.model_dump(), demo=reviewer.demo)

    @app.post("/api/experts/skills", response_model=SkillsResponse)
    async def extract_skills(request: TextRequest):
        tags = await run_module(experts, "extract_skills", list[Tag], request.text, timeout=20)
        return SkillsResponse(tags=list(dict.fromkeys(tags)), demo=experts.demo)

    @app.post("/api/experts/match", response_model=MatchResponse)
    async def match_experts(request: MatchRequest):
        matches = await run_module(experts, "match_experts", list[ExpertMatch], request.text, request.profile, timeout=20)
        return MatchResponse(matches=matches[:3], demo=experts.demo)

    @app.post("/api/posts/analyze", response_model=PostAnalysis)
    async def analyze_post(post: Post):
        tags = await run_module(reminder, "classify", PostTags, post, timeout=20)
        events = await run_module(reminder, "extract_deadlines", list[Event], post, timeout=20)
        return PostAnalysis(tags=tags, events=events, opened_program_ids=opened_programs(post.text, tags, programs), demo=reminder.demo)

    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
