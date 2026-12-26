import asyncio
import csv
import datetime as dt
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.utils.web_app import safe_parse_webapp_init_data

from bot.offers import broadcast
from core import live
from core.catalog import load_programs
from core.faq import small_talk
from core.demo import DemoExperts, DemoReminder, DemoReviewer
from core.models import (
    ChatRequest, ChatResponse, Event, ExpertMatch, MatchRequest, MatchResponse, PitchReview,
    PitchReviewResponse, PitchTarget, Post, PostAnalysis, PostTags, Profile, RecommendationResponse,
    Review, ReviewResponse, SkillsResponse, Tag, TextRequest,
)
from core.modules import MLModule
from core.navigator import Navigator, build_navigator
from core.reminders import Frequency, User, opened_programs
from core.offers import OFFERS_SHOWN, OfferDraft, OffersPage, SentOffer, audience, wants
from core.office import MAX_BYTES, SAMPLE, ScreeningResponse, Stats, check, ordered, parse, stats
from core.security import INTERNAL_HEADER, OFFICE_HEADER, TELEGRAM_HEADER, RateLimit, app_token_user, office_code, same_key
from core.settings import Settings
from core.store import open_store
from core.taxonomy import TOPICS
from llm.client import stay_connected

logger = logging.getLogger(__name__)
MAX_PITCH_BYTES = 20 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024
AI_REQUESTS_PER_MINUTE = 15  # на один адрес: иначе один посетитель съест бесплатный лимит модели
WRONG_CODES_PER_MINUTE = 10
TALK_TURNS = 3
SESSION = dt.timedelta(hours=24)  # столько действует подпись, с которой Telegram открыл приложение
SITE_REQUESTS_PER_MINUTE = 60  # на весь сайт: адрес посетителя можно подделать
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff",
                    # Внутри себя сайт открывает только веб-версия Telegram: там живёт мини-приложение.
                    "Content-Security-Policy": "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org", "Referrer-Policy": "strict-origin-when-cross-origin"}


class Turn(BaseModel):
    question: str = Field(max_length=2000)
    answer: str = Field("", max_length=16000)


class ChatBody(ChatRequest):
    """Без прошлых реплик вопрос «а в пицца-питче?» не понять. Приходят от самого чата, сервер их не хранит."""
    history: list[Turn] = Field(default_factory=list, max_length=TALK_TURNS)


class Me(BaseModel):
    """То же, что «Мои напоминания» в боте. В PATCH меняются только присланные поля."""
    topics: set[Tag] = Field(default_factory=set)
    frequency: Frequency | None = None
    similar: bool = False
    offers: bool = False
    waitlist: set[str] = Field(default_factory=set)
    profile: Profile | None = None

    @classmethod
    def of(cls, user: User) -> "Me":
        return cls(topics=user.topics, frequency=user.frequency, similar=user.similar, offers=user.offers, waitlist=user.waitlist, profile=user.profile)


def hide_query(record: logging.LogRecord) -> bool:
    """В адресе приложения лежит личная подпись, в логе ей не место."""
    if isinstance(record.args, tuple) and len(record.args) == 5:  # формат строки доступа uvicorn
        record.args = (*record.args[:2], str(record.args[2]).split("?")[0], *record.args[3:])
    return True


logging.getLogger("uvicorn.access").addFilter(hide_query)


@asynccontextmanager
async def follow_database(app: FastAPI):
    """Ответы сотрудников и новые посты бот пишет в общую базу, отсюда их берёт навигатор. Заодно держим связь с нейросетью."""
    jobs = [asyncio.create_task(live.follow(open_store)), asyncio.create_task(stay_connected())]
    try:
        yield
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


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
        if request.url.path not in {"/api/review/pitch", "/api/office/applications"} and size.isdecimal() and int(size) > MAX_JSON_BYTES:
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

    wrong_codes, office_key = RateLimit(WRONG_CODES_PER_MINUTE), office_code(settings.internal_key)

    def office_only(key: str | None = Header(None, alias=INTERNAL_HEADER), code: str | None = Header(None, alias=OFFICE_HEADER)):
        if same_key(key, settings.internal_key) or same_key((code or "").strip().lower(), office_key):
            return
        if not wrong_codes.allow("office"):  # чтобы код нельзя было подобрать
            raise HTTPException(429, "Слишком много попыток. Подождите минуту.")
        raise HTTPException(403, "Код не подошёл. Получите его командой /office в служебном чате.")

    public_ai, internal = [Depends(not_too_often)], [Depends(bot_only)]

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": settings.mode}

    @app.get("/api/config")
    def config():
        return {"mode": settings.mode, "telegram_url": f"https://t.me/{settings.bot_username}" if settings.bot_username else None, "contact_email": "inc@mipt.ru", "ai_service": settings.ai_service or None, "topics": TOPICS}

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
    async def chat(request: ChatBody):
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "Напишите вопрос")
        if reply := small_talk(question):
            return ChatResponse(text=reply, confidence=1, needs_handoff=False, mode=settings.mode)
        try:
            async with asyncio.timeout(30):
                answer = await navigator.answer(question, request.profile, [(t.question, t.answer) for t in request.history])
            needs_handoff = answer.confidence < settings.handoff_threshold or not answer.sources
            # Unsourced/high-uncertainty drafts must never reach the user as answers.
            if needs_handoff:
                return ChatResponse(text="В материалах ОСП об этом ничего нет, а придумывать я не буду. Передайте вопрос сотруднику, он подскажет.", sources=[], confidence=answer.confidence, needs_handoff=True, mode=settings.mode)
            return ChatResponse(**answer.model_dump(), needs_handoff=False, mode=settings.mode)
        except Exception:
            logger.exception("Navigator unavailable")
            raise HTTPException(503, "Нейросеть сейчас не отвечает. Повторите вопрос через минуту или задайте его сотруднику ОСП.") from None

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

    # --- Мини-приложение в Telegram: свои напоминания человек настраивает там же ---
    def telegram_user(init_data: str = Header("", alias=TELEGRAM_HEADER)) -> int:
        """Кто открыл приложение, говорит подпись Telegram или бота, а не сам запрос."""
        if user_id := app_token_user(settings.internal_key, init_data):
            return user_id
        try:
            data = safe_parse_webapp_init_data(settings.bot_token, init_data) if settings.bot_token else None
        except (ValueError, KeyError, TypeError):
            data = None
        if not data or not data.user or dt.datetime.now(dt.timezone.utc) - data.auth_date > SESSION:
            raise HTTPException(401, "Не получилось узнать вас. Закройте приложение и откройте его из бота ещё раз.")
        return data.user.id

    @app.get("/api/me", response_model=Me)
    async def me(user_id: int = Depends(telegram_user)):
        store = await open_store()
        try:
            return Me.of(await store.get_user(user_id))
        finally:
            await store.close()

    @app.patch("/api/me", response_model=Me)
    async def change_me(change: Me, user_id: int = Depends(telegram_user)):
        store = await open_store()
        try:
            user = await store.get_user(user_id)
            for name in change.model_fields_set:
                setattr(user, name, getattr(change, name))
            user.waitlist &= {p.id for p in programs if p.status == "closed"}
            await store.save_user(user)
            return Me.of(user)
        finally:
            await store.close()

    # --- M6 и сводка: только для сотрудников. Заявки живут, пока идёт запрос ---
    async def screened(data: bytes, synthetic: bool) -> ScreeningResponse:
        try:
            applications = parse(data)
        except (ValueError, csv.Error) as error:
            raise HTTPException(422, str(error) if type(error) is ValueError else "Не получилось прочитать таблицу. Сохраните её как CSV.") from None
        if settings.ai_service:
            from llm.screener import screen
            items = await screen(applications)
        else:
            items = ordered(map(check, applications))
        return ScreeningResponse(items=items, scored=sum(i.average is not None for i in items), synthetic=synthetic)

    sample: list[ScreeningResponse] = []

    @app.post("/api/office/applications", response_model=ScreeningResponse, dependencies=[Depends(office_only)])
    async def screen_applications(request: Request):
        """Тело запроса — таблица CSV."""
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BYTES:
                raise HTTPException(413, "Файл больше 1 МБ. Разделите таблицу на части.")
        return await screened(bytes(body), synthetic=False)

    @app.post("/api/office/applications/sample", response_model=ScreeningResponse, dependencies=[Depends(office_only)])
    async def screen_sample():
        """Условные заявки для показа. Готовый разбор запоминаем, чтобы не тратить лимит модели."""
        if sample:
            return sample[0]
        result = await screened(SAMPLE.read_bytes(), synthetic=True)
        if result.scored == len(result.items):
            sample.append(result)
        return result

    @app.get("/api/office/stats", response_model=Stats, dependencies=[Depends(office_only)])
    async def office_stats():
        store = await open_store()
        try:
            return await stats(store, programs)
        finally:
            await store.close()

    @app.get("/api/office/offers", response_model=OffersPage, dependencies=[Depends(office_only)])
    async def office_offers():
        store = await open_store()
        try:
            return OffersPage(audience=audience(await store.list_users()), offers=[SentOffer.of(o) for o in await store.list_offers(OFFERS_SHOWN)])
        finally:
            await store.close()

    @app.post("/api/office/offers", response_model=SentOffer, dependencies=[Depends(office_only)])
    async def send_offer(draft: OfferDraft):
        """Запрос компании уходит тем, кто включил предложения и подходит по сфере."""
        if not settings.bot_token:
            raise HTTPException(503, "Бот не подключён, отправить некому.")
        store = await open_store()
        try:
            users = [u for u in await store.list_users() if wants(u, draft.topic)]
            if not users:
                raise HTTPException(422, "Пока никому не подходит. Выберите другую сферу.")
            offer = await store.add_offer(draft, dt.date.today())
            async with Bot(settings.bot_token, default=DefaultBotProperties(parse_mode="HTML", link_preview_is_disabled=True)) as bot:
                delivered = await broadcast(bot, offer, users)
            if not delivered:
                await store.delete_offer(offer.id)
                raise HTTPException(503, "Предложение никому не дошло. Попробуйте ещё раз.")
            await store.count_offer(offer.id, sent=delivered)
            return SentOffer.of(await store.get_offer(offer.id))
        finally:
            await store.close()

    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app(services=follow_database)
