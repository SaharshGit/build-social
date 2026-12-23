"""Database tables (SQLAlchemy models): the live state the API and worker work with.

    organizations  a workspace: each signed-in person gets their own; every row below belongs to one
    users          people who sign in with Google (and the workspace they use)
    login_sessions who is signed in: the session cookie's hashed token, until it expires
    spend          what each model call cost a workspace, in rupees (for the prototype's spending limit)
    brands         a brand profile (what examples/*.yaml hold today)
    runs           one pipeline job: the worker's queue and its progress
    posts          the output and its lifecycle (pending -> approved / rejected; later scheduled, published)
    conversations  one chat thread with the BuildSocial assistant
    messages       what was said in a conversation, in order, with attachments (run / post cards)
    assets         uploaded images (logo, product photos...): a row here, the file in the bucket
    schedules      a post brief built again on a timetable (once, or on chosen weekdays at a time)

Large, write-once data (traces, research cache, media) stays in the bucket, not here.
Schema changes go through Alembic migrations (migrations/), never by editing tables by hand.
"""

import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# JSONB on Postgres (stored efficiently, can be indexed later); plain JSON elsewhere (tests).
JsonDoc = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JsonDoc, list[Any]: JsonDoc}


class RunStatus(StrEnum):
    QUEUED = "queued"      # waiting for the worker
    RUNNING = "running"    # the worker is on it
    DONE = "done"          # finished; post_id points at the result
    FAILED = "failed"      # error holds why


class RunKind(StrEnum):
    PIPELINE = "pipeline"  # research -> strategy -> content -> review
    REVISION = "revision"  # a person's feedback on an existing post
    IMAGE = "image"        # design and render the post's image again (e.g. "try another layout")


class RunTrigger(StrEnum):
    """What started a run (shown in Pipelines). Runs from before this column existed have none."""

    CHAT = "chat"          # the chat assistant (conversation_id says which chat)
    FORM = "form"          # the app's New post form or a post's Revise button
    SCHEDULE = "schedule"  # a schedule (schedule_id says which)


class PostStatus(StrEnum):
    PENDING = "pending"    # waiting for a person
    APPROVED = "approved"
    REJECTED = "rejected"
    POSTED = "posted"      # live on the platform (posted by hand for now; direct publishing later)
    # later: SCHEDULED


def new_id() -> uuid.UUID:
    return uuid.uuid4()


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Organization(Timestamps, Base):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    # The most its model calls may cost in total, in rupees. None = no limit (the admin's workspace).
    spend_limit_inr: Mapped[float | None] = mapped_column(Float)

    brands: Mapped[list["Brand"]] = relationship(back_populates="organization")


class User(Timestamps, Base):
    """Someone who signs in with Google. Created at their first sign-in; Google keeps the password."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    # Google's permanent id for the account ("sub"): emails can change, this can't.
    google_sub: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    picture: Mapped[str | None] = mapped_column(String(1000))
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)  # by an admin: can't sign in or use the app
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    organization: Mapped[Organization] = relationship()


class LoginSession(Base):
    """One signed-in browser. The cookie holds a random token; only its SHA-256 is stored here, so a
    leaked database can't be used to sign in. Signing out deletes the row."""

    __tablename__ = "login_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SpendKind(StrEnum):
    BUILD = "build"  # a pipeline step (new post, revision or another image layout)
    CHAT = "chat"
    PHOTO = "photo"  # reading an uploaded photo
    STYLE = "style"  # reading a brand's style from its reference images


class Spend(Base):
    """What one model step cost a workspace. Summed for the spending limit."""

    __tablename__ = "spend"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # SpendKind
    ref_id: Mapped[uuid.UUID | None]  # the run, conversation, asset or brand it was for
    amount_inr: Mapped[float] = mapped_column(Float)  # converted at the configured dollar rate
    cost: Mapped[float] = mapped_column(Float)  # as the model's price list gave it...
    currency: Mapped[str | None] = mapped_column(String(10))  # ...in this currency
    web_searches: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # counted for the free allowance
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )


class Brand(Timestamps, Base):
    __tablename__ = "brands"
    __table_args__ = (UniqueConstraint("organization_id", "name"),)  # one "Mamaearth" per organization

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str] = mapped_column(String(200))  # with market: which shared market research
    market: Mapped[str] = mapped_column(String(200))
    profile: Mapped[dict[str, Any]]  # the full BrandProfile (voice, rules, products...), validated by Pydantic
    # The brand's visual style, read by a model from its reference images (kind=reference), plus which
    # images it used and what it cost. Kept outside the profile, so saving the profile never wipes it.
    # Only the design step reads it: reference posts can contain prices or offers, never a claims source.
    style: Mapped[dict[str, Any] | None]

    organization: Mapped[Organization] = relationship(back_populates="brands")


class AssetKind(StrEnum):
    LOGO = "logo"
    PRODUCT = "product"      # the product itself (packshot, in use)
    LIFESTYLE = "lifestyle"  # people, scenes, moods
    PLACE = "place"          # the shop, cafe, office
    REFERENCE = "reference"  # a past post or mood image that shows the brand's look (the reference board)
    OTHER = "other"


class Asset(Timestamps, Base):
    """An uploaded image. The file lives in the bucket at `key`; this row says what it is.

    in_library: part of the brand's reusable library (found by product). False for a photo attached to
    one post only, which can be saved to the library later.
    """

    __tablename__ = "assets"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("brands.id", ondelete="CASCADE", name="fk_assets_brand_id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default=AssetKind.OTHER)
    key: Mapped[str] = mapped_column(String(500))  # storage key of the file
    content_type: Mapped[str] = mapped_column(String(50))  # image/png, image/jpeg, image/webp
    size_bytes: Mapped[int] = mapped_column(Integer)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    original_name: Mapped[str | None] = mapped_column(String(255))
    product: Mapped[str | None] = mapped_column(String(200))  # the brand product it shows, by name
    # Written once by an image-reading model (what's in it, colours, where text fits); a person can edit it.
    # Never a source of product claims.
    description: Mapped[str | None] = mapped_column(Text)
    # The photo reader's full output (colours, where text fits, issues...) plus its cost, or {"error": ...}.
    analysis: Mapped[dict[str, Any] | None]
    in_library: Mapped[bool] = mapped_column(Boolean, default=True)


class Run(Timestamps, Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    brand_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brands.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default=RunKind.PIPELINE)
    # The worker looks for the oldest "queued" run, so this column is indexed.
    status: Mapped[str] = mapped_column(String(20), default=RunStatus.QUEUED, index=True)
    brief: Mapped[dict[str, Any]]  # the PostBrief
    feedback: Mapped[str | None] = mapped_column(Text)  # revision runs: what the person asked for
    # Revision runs: the post being revised. (use_alter: posts also point back at runs.)
    revises_post_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("posts.id", use_alter=True, name="fk_runs_revises_post_id")
    )
    current_step: Mapped[str | None] = mapped_column(String(50))  # progress, e.g. "strategy"
    steps: Mapped[list[Any]] = mapped_column(default=list)  # finished steps: agent, model, seconds, cost
    cost: Mapped[dict[str, Any]] = mapped_column(default=dict)  # totals per currency
    error: Mapped[str | None] = mapped_column(Text)
    trace_key: Mapped[str | None] = mapped_column(String(300))  # where the full trace is in storage
    trigger: Mapped[str | None] = mapped_column(String(20))  # RunTrigger; None for runs from before it existed
    # Chat runs: the chat that asked for it. Deleting the chat keeps the run.
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL", name="fk_runs_conversation_id"))
    # Schedule runs: the schedule that started it. Deleting the schedule keeps the run.
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("schedules.id", ondelete="SET NULL", name="fk_runs_schedule_id"), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScheduleRepeat(StrEnum):
    ONCE = "once"      # one build at run_at
    WEEKLY = "weekly"  # a build on each chosen weekday at time_of_day, in the schedule's time zone


class Schedule(Timestamps, Base):
    """The New post form's brief, built again on a timetable. Each time it comes due, the worker queues an
    ordinary pipeline run (trigger "schedule"), so its posts go through Reviews like any other."""

    __tablename__ = "schedules"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    brand_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brands.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    brief: Mapped[dict[str, Any]]  # the PostBrief, exactly as the New post form sends it
    repeat: Mapped[str] = mapped_column(String(10))  # ScheduleRepeat
    run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # once: when
    weekdays: Mapped[list[Any]] = mapped_column(default=list)  # weekly: 0 = Monday ... 6 = Sunday
    time_of_day: Mapped[str | None] = mapped_column(String(5))  # weekly: "HH:MM" in time_zone
    time_zone: Mapped[str] = mapped_column(String(50), default="Asia/Kolkata")
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # False = paused
    # When it next comes due. The worker looks for active schedules with this in the past, so it's indexed.
    # None = nothing left to do (a "once" schedule that has run).
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)  # why it couldn't start a build (it was paused)


class Post(Timestamps, Base):
    __tablename__ = "posts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    brand_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brands.id"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"))  # the run that produced it
    status: Mapped[str] = mapped_column(String(20), default=PostStatus.PENDING, index=True)
    platform: Mapped[str] = mapped_column(String(30))
    topic: Mapped[str] = mapped_column(Text)
    draft: Mapped[dict[str, Any]]  # PostDraft: hook, body, call to action, hashtags, image idea
    review: Mapped[dict[str, Any]]  # the latest Review (open issues)
    plan: Mapped[dict[str, Any]]  # ContentPlan
    facts: Mapped[list[Any]] = mapped_column(default=list)  # facts used, with their sources
    history: Mapped[list[Any]] = mapped_column(default=list)  # earlier drafts and their reviews
    feedback: Mapped[list[Any]] = mapped_column(default=list)  # what people asked to change
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # approved/rejected when
    # The post's designed image (single_image posts): where the PNG is stored, how it was designed, what the
    # checks found. {"error": ...} if making it failed. None for text posts. See imaging.py.
    image: Mapped[dict[str, Any] | None]
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # marked as posted when
    posted_url: Mapped[str | None] = mapped_column(String(500))  # the live post's link, if given


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class Conversation(Timestamps, Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    # The brand this chat is about (chosen at the top of the chat; the assistant can switch it).
    brand_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("brands.id"))
    title: Mapped[str] = mapped_column(String(200), default="New chat")

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", order_by="Message.created_at", cascade="all, delete-orphan"
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user / assistant
    content: Mapped[str] = mapped_column(Text)
    # Rich cards shown with the message, e.g. [{"type": "run", "id": "..."}, {"type": "post", "id": "..."}]
    attachments: Mapped[list[Any]] = mapped_column(default=list)
    # Stamped in Python, not by the database: Postgres's now() is the same for everything in one
    # transaction, so a question and its answer saved together would tie and could swap order.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), server_default=func.now()
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
