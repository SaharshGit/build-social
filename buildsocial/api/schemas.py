"""Shapes of API responses. Requests reuse the agents' own types (e.g. BrandProfile)."""

import uuid
import re
from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator

from buildsocial.agents.content import PLATFORM_RULES
from buildsocial.db.spend import run_cost_inr, step_cost_inr
from buildsocial.db.models import Asset, AssetKind, Brand, Conversation, Message, Post, Run, Schedule
from buildsocial.schemas import BrandProfile, ContentPlan, PostBrief, PostDraft, Review


class BrandSummary(BaseModel):
    """One row in a brand list."""

    id: uuid.UUID
    name: str
    industry: str
    market: str
    products: int
    updated_at: datetime

    @classmethod
    def from_row(cls, b: Brand) -> "BrandSummary":
        return cls(id=b.id, name=b.name, industry=b.industry, market=b.market,
                   products=len(b.profile.get("products", [])), updated_at=b.updated_at)


class BrandOut(BaseModel):
    """One brand in full."""

    id: uuid.UUID
    profile: BrandProfile
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, b: Brand) -> "BrandOut":
        return cls(id=b.id, profile=BrandProfile.model_validate(b.profile),
                   created_at=b.created_at, updated_at=b.updated_at)


class Health(BaseModel):
    status: str  # "ok" or "degraded"
    database: str  # "ok" or "unreachable"


class RunOut(BaseModel):
    """A pipeline job and its progress. Poll GET /runs/{id} until status is done or failed."""

    id: uuid.UUID
    brand_id: uuid.UUID
    kind: str
    status: str  # queued -> running -> done / failed
    brief: dict[str, Any]
    current_step: str | None  # the step running now, e.g. "strategy"
    # finished steps: agent, model, attempts, seconds, cost and currency (as priced), cost_inr; and for research,
    # web_searches and free_web_searches (inside the monthly allowance, so not charged)
    steps: list[dict[str, Any]]
    cost: dict[str, float]  # totals so far, per currency, as the models' price lists gave them
    cost_inr: float  # the same total in rupees: what's shown, and what counts toward the spending limit
    error: str | None
    post_id: uuid.UUID | None  # set when done
    trigger: str | None  # chat / form / schedule; None for old runs
    conversation_id: uuid.UUID | None  # chat runs: which chat
    schedule_id: uuid.UUID | None  # schedule runs: which schedule
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def from_row(cls, r: Run, post_id: uuid.UUID | None = None) -> "RunOut":
        return cls(id=r.id, brand_id=r.brand_id, kind=r.kind, status=r.status, brief=r.brief,
                   current_step=r.current_step, cost=r.cost, cost_inr=round(run_cost_inr(r), 6),
                   steps=[{**st, "cost_inr": round(step_cost_inr(st), 6)} for st in r.steps],
                   error=r.error, post_id=post_id,
                   trigger=r.trigger, conversation_id=r.conversation_id, schedule_id=r.schedule_id,
                   created_at=r.created_at, started_at=r.started_at, finished_at=r.finished_at)


class PostSummary(BaseModel):
    """One row in the review queue."""

    id: uuid.UUID
    brand_id: uuid.UUID
    status: str  # pending / approved / rejected / posted
    platform: str
    topic: str
    hook: str
    open_issues: int  # reviewer issues still open on the current draft
    revisions: int  # how many earlier drafts there are
    created_at: datetime
    decided_at: datetime | None
    posted_at: datetime | None = None
    image_url: str | None = None  # the designed image, for a thumbnail (None: a text post, or no image yet)

    @classmethod
    def from_row(cls, p: Post) -> "PostSummary":
        image = PostImageOut.from_row(p)
        return cls(id=p.id, brand_id=p.brand_id, status=p.status, platform=p.platform, topic=p.topic,
                   hook=p.draft.get("hook", ""), open_issues=len(p.review.get("issues", [])),
                   revisions=len(p.history), created_at=p.created_at, decided_at=p.decided_at,
                   posted_at=p.posted_at, image_url=(image.url or None) if image else None)


class PostImageOut(BaseModel):
    """A single-image post's designed image: where to get it, how it was made, what the checks found."""

    url: str  # GET it here (the version is in the query so a new image isn't served from the browser cache)
    version: int
    layout: str | None = None
    width: int | None = None
    height: int | None = None
    status: str | None = None  # "ok", or "needs_attention" (a check still fails: look at it)
    headline_px: float | None = None
    checks: list[dict[str, Any]] = []   # measured checks: name, passed, detail
    visual: dict[str, Any] | None = None  # the model's judgement: checks + the words it read
    words: dict[str, Any] | None = None
    attempts: list[dict[str, Any]] = []
    skipped_photos: list[dict[str, Any]] = []
    error: str | None = None  # making it failed (an earlier image, if any, is still served)

    @classmethod
    def from_row(cls, p: Post) -> "PostImageOut | None":
        img = p.image
        if not img:
            return None
        has_file = bool(img.get("key"))
        return cls(url=f"/posts/{p.id}/image?v={img.get('version', 0)}" if has_file else "",
                   version=img.get("version", 0), layout=img.get("layout"), width=img.get("width"),
                   height=img.get("height"), status=img.get("status"), headline_px=img.get("headline_px"),
                   checks=img.get("checks", []), visual=img.get("visual"), words=img.get("words"),
                   attempts=img.get("attempts", []), skipped_photos=img.get("skipped_photos", []),
                   error=img.get("error"))


class PostOut(BaseModel):
    """One post in full: what a reviewer needs to decide."""

    id: uuid.UUID
    brand_id: uuid.UUID
    run_id: uuid.UUID
    status: str
    platform: str
    topic: str
    full_text: str  # exactly as it would be published
    caption_max: int  # the platform's caption limit (characters)
    draft: PostDraft
    review: Review  # open issues on the current draft
    plan: ContentPlan
    facts: list[dict[str, Any]]  # facts the post may use, each with its sources
    history: list[dict[str, Any]]  # earlier drafts, their reviews and the feedback that changed them
    feedback: list[dict[str, Any]]  # what people asked for (revise / approve / reject notes)
    created_at: datetime
    updated_at: datetime
    decided_at: datetime | None
    image: PostImageOut | None = None  # single_image posts: the designed image
    posted_at: datetime | None = None
    posted_url: str | None = None  # the live post, if the person gave its link

    @classmethod
    def from_row(cls, p: Post) -> "PostOut":
        draft = PostDraft.model_validate(p.draft)
        return cls(id=p.id, brand_id=p.brand_id, run_id=p.run_id, status=p.status, platform=p.platform,
                   topic=p.topic, full_text=draft.full_text, caption_max=PLATFORM_RULES[p.platform].post_max, draft=draft, review=Review.model_validate(p.review),
                   plan=ContentPlan.model_validate(p.plan), facts=p.facts, history=p.history,
                   feedback=p.feedback, created_at=p.created_at, updated_at=p.updated_at,
                   decided_at=p.decided_at, image=PostImageOut.from_row(p), posted_at=p.posted_at,
                   posted_url=p.posted_url)


class PostedIn(BaseModel):
    url: HttpUrl | None = Field(default=None, description="Link to the live post (optional)")

    @field_validator("url")
    @classmethod
    def _https_and_short(cls, v: HttpUrl | None) -> HttpUrl | None:
        if v is not None and (v.scheme != "https" or len(str(v)) > 500):
            raise ValueError("the link must be an https address of at most 500 characters")
        return v


class DecisionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=2000, description="Optional note, kept with the post")


class ReviseIn(BaseModel):
    feedback: str = Field(min_length=3, max_length=2000, description="What should change, in plain words")


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str  # user / assistant
    content: str
    attachments: list[dict[str, Any]]  # e.g. {"type": "run", "id": ...}, {"type": "post", "id": ...}
    created_at: datetime

    @classmethod
    def from_row(cls, m: Message) -> "MessageOut":
        return cls(id=m.id, role=m.role, content=m.content, attachments=m.attachments, created_at=m.created_at)


class ConversationSummary(BaseModel):
    id: uuid.UUID
    title: str
    brand_id: uuid.UUID | None
    updated_at: datetime

    @classmethod
    def from_row(cls, c: Conversation) -> "ConversationSummary":
        return cls(id=c.id, title=c.title, brand_id=c.brand_id, updated_at=c.updated_at)


class ConversationOut(ConversationSummary):
    messages: list[MessageOut]
    created_at: datetime

    @classmethod
    def from_row(cls, c: Conversation) -> "ConversationOut":
        return cls(id=c.id, title=c.title, brand_id=c.brand_id, updated_at=c.updated_at, created_at=c.created_at,
                   messages=[MessageOut.from_row(m) for m in c.messages])


class ConversationIn(BaseModel):
    brand_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=200)


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    # Images attached to this message (asset ids, e.g. uploaded "for one post"). A post created from it
    # is built around them.
    photo_ids: list[uuid.UUID] = Field(default_factory=list, max_length=4)


class ChatTurnOut(BaseModel):
    """One exchange: the user's saved message and the assistant's reply."""

    user: MessageOut
    assistant: MessageOut


class AssetOut(BaseModel):
    """An uploaded image. `url` serves the file through the API (the bucket itself stays private)."""

    id: uuid.UUID
    brand_id: uuid.UUID
    kind: AssetKind
    url: str
    content_type: str
    size_bytes: int
    width: int | None
    height: int | None
    original_name: str | None
    product: str | None
    description: str | None
    analysis: dict[str, Any] | None  # the photo reader's findings (colours, text_space, issues...) or {"error"}
    in_library: bool
    created_at: datetime

    @classmethod
    def from_row(cls, a: Asset) -> "AssetOut":
        return cls(id=a.id, brand_id=a.brand_id, kind=AssetKind(a.kind), url=f"/assets/{a.id}/file",
                   content_type=a.content_type, size_bytes=a.size_bytes, width=a.width, height=a.height,
                   original_name=a.original_name, product=a.product, description=a.description,
                   analysis=a.analysis, in_library=a.in_library, created_at=a.created_at)


class AssetUpdate(BaseModel):
    """Change what an image is. Only the fields sent are changed; send product: null to unlink it."""

    kind: AssetKind | None = None
    product: str | None = None
    description: str | None = Field(default=None, max_length=2000)
    in_library: bool | None = None


SCHEDULE_ZONE = "Asia/Kolkata"  # India time, for now the only time zone schedules use
TIME_OF_DAY = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ScheduleIn(BaseModel):
    """A new or edited schedule: the New post form's brief, plus when to build it."""

    brand_id: uuid.UUID
    name: str | None = Field(None, max_length=200)  # defaults to the brief's topic
    brief: PostBrief
    repeat: Literal["once", "weekly"]
    run_at: datetime | None = None  # once: when (without an offset it's read as India time)
    weekdays: list[int] = Field(default_factory=list)  # weekly: 0 = Monday ... 6 = Sunday
    time_of_day: str | None = None  # weekly: "HH:MM", India time

    @model_validator(mode="after")
    def _timing(self) -> "ScheduleIn":
        if self.repeat == "once":
            if self.run_at is None:
                raise ValueError("a one-off schedule needs run_at")
            if self.run_at.tzinfo is None:
                self.run_at = self.run_at.replace(tzinfo=ZoneInfo(SCHEDULE_ZONE))
            self.run_at = self.run_at.astimezone(timezone.utc)
            if self.run_at <= datetime.now(timezone.utc):
                raise ValueError("run_at is in the past")
            self.weekdays, self.time_of_day = [], None
        else:
            if not self.weekdays or any(d not in range(7) for d in self.weekdays):
                raise ValueError("a weekly schedule needs weekdays, each 0 (Monday) to 6 (Sunday)")
            if not self.time_of_day or not TIME_OF_DAY.match(self.time_of_day):
                raise ValueError("time_of_day must be HH:MM (24-hour)")
            self.weekdays, self.run_at = sorted(set(self.weekdays)), None
        return self


class LastRun(BaseModel):
    id: uuid.UUID
    status: str
    post_id: uuid.UUID | None
    post_status: str | None  # the post it built: pending / approved / rejected / posted
    created_at: datetime


class ScheduleOut(BaseModel):
    id: uuid.UUID
    brand_id: uuid.UUID
    name: str
    brief: PostBrief
    repeat: str
    run_at: datetime | None
    weekdays: list[int]
    time_of_day: str | None
    time_zone: str
    active: bool
    state: Literal["active", "paused", "finished"]  # finished: a one-off that has run
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_error: str | None
    last_run: LastRun | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, s: Schedule, last: LastRun | None = None) -> "ScheduleOut":
        state = "paused" if not s.active else "active" if s.next_run_at else "finished"
        def utc(t: datetime | None) -> datetime | None:  # always with its offset (SQLite drops it)
            return t if t is None or t.tzinfo else t.replace(tzinfo=timezone.utc)
        return cls(id=s.id, brand_id=s.brand_id, name=s.name, brief=PostBrief.model_validate(s.brief),
                   repeat=s.repeat, run_at=utc(s.run_at), weekdays=s.weekdays, time_of_day=s.time_of_day,
                   time_zone=s.time_zone, active=s.active, state=state, next_run_at=utc(s.next_run_at),
                   last_run_at=utc(s.last_run_at), last_error=s.last_error, last_run=last,
                   created_at=s.created_at, updated_at=s.updated_at)
