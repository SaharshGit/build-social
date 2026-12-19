"""Shapes of API responses. Requests reuse the agents' own types (e.g. BrandProfile)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, HttpUrl, field_validator

from buildsocial.agents.content import PLATFORM_RULES
from buildsocial.db.models import Asset, AssetKind, Brand, Conversation, Message, Post, Run
from buildsocial.schemas import BrandProfile, ContentPlan, PostDraft, Review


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
    steps: list[dict[str, Any]]  # finished steps: agent, model, attempts, seconds, cost, currency
    cost: dict[str, float]  # totals so far, per currency
    error: str | None
    post_id: uuid.UUID | None  # set when done
    trigger: str | None  # chat / form / schedule; None for old runs
    conversation_id: uuid.UUID | None  # chat runs: which chat
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def from_row(cls, r: Run, post_id: uuid.UUID | None = None) -> "RunOut":
        return cls(id=r.id, brand_id=r.brand_id, kind=r.kind, status=r.status, brief=r.brief,
                   current_step=r.current_step, steps=r.steps, cost=r.cost, error=r.error, post_id=post_id,
                   trigger=r.trigger, conversation_id=r.conversation_id,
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

    @classmethod
    def from_row(cls, p: Post) -> "PostSummary":
        return cls(id=p.id, brand_id=p.brand_id, status=p.status, platform=p.platform, topic=p.topic,
                   hook=p.draft.get("hook", ""), open_issues=len(p.review.get("issues", [])),
                   revisions=len(p.history), created_at=p.created_at, decided_at=p.decided_at,
                   posted_at=p.posted_at)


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
