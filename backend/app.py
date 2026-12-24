import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from core import live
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
from core.security import INTERNAL_HEADER, RateLimit, same_key
from core.settings import Settings
from core.store import open_store

logger = logging.getLogger(__name__)
MAX_PITCH_BYTES = 20 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024
AI_REQUESTS_PER_MINUTE = 15  # на один адрес: иначе один посетитель съест бесплатный лимит модели
SITE_REQUESTS_PER_MINUTE = 60  # на весь сайт: адрес посетителя можно подделать
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "strict-origin-when-cross-origin"}


@asynccontextmanager
async def follow_database(app: FastAPI):
    """Ответы сотрудников и новые посты бот пишет в общую базу, отсюда их берёт навигатор."""
    job = asyncio.create_task(live.follow(open_store))
    try:
        yield
    finally:
        job.cancel()
        with suppress(asyncio.CancelledError):
            await job


def create_app(settings: Settings | None = None, navigator: Navigator | None = None, services=None) -> FastAPI:
    settings = settings or Settings.from_env()
    navigator = navigator or build_navigator(settings)
    programs = load_programs()
    program_ids = {p.id for p in programs}
    reminder = MLModule(settings.reminder_module, DemoReminder(), ("classify", "extract_deadlines"))
    reviewer = MLModule(settings.reviewer_module, DemoReviewer(), ("review_idea", "review_pitch"))
    experts = MLModule(settings.experts_module, DemoExperts(), ("extract_skills", "match_experts"))
    app = FastAPI(title="ОСП МФТИ · общий API", version="0.1.0", lifespan=services)
    limit, site_limit = RateLimit(AI_REQUESTS_PER_MINUTE), RateLimit(SITE_REQUESTS_PER_MINUTE)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        size = request.headers.get("content-length", "0")
        if request.url.path != "/api/review/pitch" and size.isdecimal() and int(size) > MAX_JSON_BYTES:
            response = JSONResponse({"detail": "Слишком большой запрос"}, 413)
        else:
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    def not_too_often(request: Request, key: str | None = Header(None, alias=INTERNAL_HEADER)):
        """Бот ограничивает людей сам, поэтому его запросы проходят."""
        if same_key(key, settings.internal_key):
            return
        if not limit.allow(request.client.host if request.client else "") or not site_limit.allow("site"):
            raise HTTPException(429, "Слишком много запросов. Подождите минуту.", headers={"Retry-After": "60"})

    def bot_only(key: str | None = Header(None, alias=INTERNAL_HEADER)):
        if settings.internal_key and not same_key(key, settings.internal_key):
            raise HTTPException(403, "Доступно только боту")

    public_ai, internal = [Depends(not_too_often)], [Depends(bot_only)]

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": settings.mode}

    @app.get("/api/config")
    def config():
        return {"mode": settings.mode, "telegram_url": f"https://t.me/{settings.bot_username}" if settings.bot_username else None, "contact_email": "inc@mipt.ru", "ai_service": settings.ai_service or None}

    @app.get("/api/programs")
    def list_programs():
        return programs

    @app.post("/api/recommendations", response_model=RecommendationResponse)  # без лимита: разных профилей всего 28, ответы на них кэшируются
    async def recommendations(profile: Profile):
        try:
            async with asyncio.timeout(30):
                matches = await navigator.recommend(profile)
            if any(m.program_id not in program_ids for m in matches):
                raise ValueError("Unknown program id returned by navigator")
            return RecommendationResponse(matches=matches, mode=settings.mode)
        except Exception:
            logger.exception("Recommendations unavailable")
            raise HTTPException(503, "Подбор временно недоступен. Попробуйте ещё раз или откройте каталог.") from None

    @app.post("/api/chat", response_model=ChatResponse, dependencies=public_ai)
    async def chat(request: ChatRequest):
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "Напишите вопрос")
        try:
            async with asyncio.timeout(30):
                answer = await navigator.answer(question, request.profile)
            needs_handoff = answer.confidence < settings.handoff_threshold or not answer.sources
            # Unsourced/high-uncertainty drafts must never reach the user as answers.
            if needs_handoff:
                return ChatResponse(text="В материалах ОСП нет достаточно точного ответа. Задайте вопрос сотруднику — он поможет разобраться.", sources=[], confidence=answer.confidence, needs_handoff=True, mode=settings.mode)
            return ChatResponse(**answer.model_dump(), needs_handoff=False, mode=settings.mode)
        except Exception:
            logger.exception("Navigator unavailable")
            raise HTTPException(503, "Нейросеть сейчас занята. Повторите вопрос через минуту или задайте его сотруднику ОСП.") from None

    async def run_module(module: MLModule, name: str, schema, *args, timeout: float):
        try:
            async with asyncio.timeout(timeout):
                return await module.call(name, schema, *args)
        except Exception as error:
            # Только тип ошибки: в тексте исключения может оказаться идея или презентация.
            logger.error("ML module call failed: %s (%s)", name, type(error).__name__)
            raise HTTPException(503, "Сервис временно недоступен. Попробуйте ещё раз или свяжитесь с ОСП.") from None

    @app.post("/api/review/idea", response_model=ReviewResponse, dependencies=public_ai)
    async def review_idea(request: TextRequest):
        review = await run_module(reviewer, "review_idea", Review, request.text, timeout=40)
        return ReviewResponse(**review.model_dump(), demo=reviewer.demo)

    @app.post("/api/review/pitch", response_model=PitchReviewResponse, dependencies=public_ai)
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

    @app.post("/api/experts/skills", response_model=SkillsResponse, dependencies=internal)
    async def extract_skills(request: TextRequest):
        tags = await run_module(experts, "extract_skills", list[Tag], request.text, timeout=40)
        return SkillsResponse(tags=list(dict.fromkeys(tags)), demo=experts.demo)

    @app.post("/api/experts/match", response_model=MatchResponse, dependencies=internal)
    async def match_experts(request: MatchRequest):
        matches = await run_module(experts, "match_experts", list[ExpertMatch], request.text, request.profile, timeout=40)
        return MatchResponse(matches=matches[:3], demo=experts.demo or any(m.synthetic for m in matches))

    @app.post("/api/posts/analyze", response_model=PostAnalysis, dependencies=internal)
    async def analyze_post(post: Post):
        tags = await run_module(reminder, "classify", PostTags, post, timeout=40)
        events = await run_module(reminder, "extract_deadlines", list[Event], post, timeout=40)
        return PostAnalysis(tags=tags, events=events, opened_program_ids=opened_programs(post.text, tags, programs), demo=reminder.demo)

    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app(services=follow_database)
