import datetime as dt
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, HttpUrl

from core.taxonomy import normalize_topic

Stage = Literal["exploring", "idea", "prototype", "customers"]
Topic = Literal["ai", "gametech", "energytech", "biotech", "fintech", "edtech", "other"]
Tag = Annotated[str, AfterValidator(normalize_topic)]
PitchTarget = Literal["fiztekh_idea", "umnik", "student_startup"]


class Profile(BaseModel):
    stage: Stage
    topic: Topic


class Source(BaseModel):
    title: str
    url: HttpUrl


class Program(BaseModel):
    id: str
    title: str
    short_title: str
    category: str
    description: str
    details: str
    audience: str
    format: str
    status: Literal["closed", "check"]
    status_label: str
    stages: list[Stage]
    topics: list[Topic]
    image: str
    source: Source
    updated_at: str


class ProgramMatch(BaseModel):
    program_id: str
    reason: str


class Answer(BaseModel):
    text: str = Field(min_length=1, max_length=16000)
    sources: list[Source] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    profile: Profile | None = None


class ChatResponse(Answer):
    needs_handoff: bool
    mode: Literal["demo", "live"]


class RecommendationResponse(BaseModel):
    matches: list[ProgramMatch]
    mode: Literal["demo", "live"]


# --- M2: reminder.classify(post), reminder.extract_deadlines(post) ---
class Post(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    date: dt.date = Field(default_factory=dt.date.today)
    url: HttpUrl | None = None


class PostTags(BaseModel):
    topics: list[Tag] = Field(default_factory=list)
    audience: Literal["student", "university_staff", "all"] = "all"
    type: Literal["announcement", "report", "ad", "other"] = "other"


class Event(BaseModel):
    title: str
    date: dt.date
    kind: Literal["deadline", "event_start"]


class PostAnalysis(BaseModel):
    tags: PostTags
    events: list[Event]
    opened_program_ids: list[str]
    demo: bool


# --- M3: reviewer.review_idea(text), reviewer.review_pitch(pdf|text, target) ---
class Review(BaseModel):
    market: str
    competitors: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


class PitchReview(BaseModel):
    score_by_criterion: dict[str, float] = Field(default_factory=dict)
    fixes: list[str] = Field(default_factory=list)


class TextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


class ReviewResponse(Review):
    demo: bool


class PitchReviewResponse(PitchReview):
    demo: bool


# --- M4/M5: experts.match_experts(task_text, profile), experts.extract_skills(text) ---
class ExpertMatch(BaseModel):
    expert_id: str
    score: float
    reason: str
    # Необязательны: без них бот покажет expert_id.
    name: str | None = None
    role: str | None = None
    synthetic: bool = False  # условный эксперт: бот обязан об этом сказать


class MatchRequest(TextRequest):
    profile: Profile | None = None


class MatchResponse(BaseModel):
    matches: list[ExpertMatch]
    demo: bool


class SkillsResponse(BaseModel):
    tags: list[Tag]
    demo: bool
