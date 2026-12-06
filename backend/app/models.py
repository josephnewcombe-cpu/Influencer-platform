"""Core data model.

Follows the build plan's table list: the chain concept -> brief -> slot -> clip, and
concept -> test -> variant -> post -> metric_snapshot / comment, with verdicts, audience
hypotheses, playbook entries and a log of every AI model call.

Enumerations are stored as constrained strings (not native Postgres enums) so new values
can be added with an ordinary migration.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.db import Base

# JSONB on Postgres, plain JSON elsewhere.
JSONType = JSON().with_variant(JSONB(), "postgresql")


def _enum(cls: type[enum.Enum]) -> Enum:
    return Enum(
        cls,
        native_enum=False,
        values_callable=lambda e: [m.value for m in e],
        length=32,
        validate_strings=True,
    )


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Enumerations ---------------------------------------------------------------------


class Goal(enum.StrEnum):
    GROW = "grow"
    SELL = "sell"
    BRAND = "brand"


class Mode(enum.StrEnum):
    EXPLORE = "explore"
    STRETCH = "stretch"


class TrialEligibility(enum.StrEnum):
    UNKNOWN = "unknown"
    YES = "yes"
    NO = "no"


class HypothesisSource(enum.StrEnum):
    ONBOARDING = "onboarding"
    COMMENTS = "comments"


class HypothesisStatus(enum.StrEnum):
    POSSIBLE = "possible"
    CONFIRMED = "confirmed"
    DROPPED = "dropped"


class SeriesStatus(enum.StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    WRAPPED = "wrapped"  # finished; kept for its learnings


class ConceptStatus(enum.StrEnum):
    ACTIVE = "active"
    WON = "won"
    PIVOTED = "pivoted"
    RETIRED = "retired"


class BriefFormat(enum.StrEnum):
    LIGHT = "light"
    FULL = "full"


class SlotKind(enum.StrEnum):
    OPENER = "opener"
    CORE = "core"
    ENDING = "ending"
    CUTAWAY = "cutaway"
    LIGHT_CLIP = "light_clip"


class ClipStatus(enum.StrEnum):
    PENDING_UPLOAD = "pending_upload"
    UPLOADED = "uploaded"
    READY = "ready"
    REJECTED = "rejected"


class TestStatus(enum.StrEnum):
    __test__ = False
    BUILDING = "building"
    SCHEDULED = "scheduled"
    LIVE = "live"
    PAUSED = "paused"
    READ = "read"


class LeadMetric(enum.StrEnum):
    SHARES_PER_REACH = "shares_per_reach"
    SAVES_PER_REACH = "saves_per_reach"
    WATCH_SHARE = "watch_share"


class VariantKind(enum.StrEnum):
    TEST = "test"
    REROLL = "reroll"


class PublishStatus(enum.StrEnum):
    SCHEDULED = "scheduled"
    CONTAINER_CREATED = "container_created"
    PUBLISHED = "published"
    FAILED = "failed"
    BLOCKED = "blocked"  # needs the creator: e.g. trial refused, token expired
    CANCELLED = "cancelled"


class SnapshotAge(enum.StrEnum):
    H24 = "24h"
    H72 = "72h"
    D7 = "7d"
    BACKFILL = "backfill"


class VerdictCall(enum.StrEnum):
    WINNER = "winner"
    KEEP_TESTING = "keep_testing"
    PIVOT = "pivot"


class Confidence(enum.StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


# --- Tables ---------------------------------------------------------------------------


class Creator(Base):
    __tablename__ = "creator"

    id: Mapped[uuid.UUID] = _uuid()
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    # The goal a new series starts with. Each series keeps its own goal and mode.
    goal: Mapped[Goal] = mapped_column(_enum(Goal), default=Goal.GROW)
    onboarding: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = _created()

    ig_accounts: Mapped[list[IgAccount]] = relationship(back_populates="creator")
    series: Mapped[list[Series]] = relationship(back_populates="creator")
    concepts: Mapped[list[Concept]] = relationship(back_populates="creator")
    hypotheses: Mapped[list[AudienceHypothesis]] = relationship(back_populates="creator")


class IgAccount(Base):
    __tablename__ = "ig_account"

    id: Mapped[uuid.UUID] = _uuid()
    creator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("creator.id", ondelete="CASCADE"))
    ig_user_id: Mapped[str] = mapped_column(String(64), unique=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/London")
    username: Mapped[str | None] = mapped_column(String(64))
    followers_count: Mapped[int | None] = mapped_column(Integer)
    token_ciphertext: Mapped[bytes | None] = mapped_column()
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_eligible: Mapped[TrialEligibility] = mapped_column(_enum(TrialEligibility), default=TrialEligibility.UNKNOWN)
    connected_at: Mapped[datetime] = _created()
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    creator: Mapped[Creator] = relationship(back_populates="ig_accounts")


class AudienceHypothesis(Base):
    __tablename__ = "audience_hypothesis"

    id: Mapped[uuid.UUID] = _uuid()
    creator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("creator.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(Text)
    source: Mapped[HypothesisSource] = mapped_column(_enum(HypothesisSource))
    status: Mapped[HypothesisStatus] = mapped_column(_enum(HypothesisStatus), default=HypothesisStatus.POSSIBLE)
    support_score: Mapped[float] = mapped_column(Float, default=0.0)
    evidence: Mapped[dict] = mapped_column(JSONType, default=dict)  # post ids, comment groups
    created_at: Mapped[datetime] = _created()

    creator: Mapped[Creator] = relationship(back_populates="hypotheses")


class Series(Base):
    """One account, one audience and one goal: a project that holds several ideas and keeps
    its own learnings. ``hypothesis_id`` empty means the series is still finding its audience
    and tests every hypothesis the creator holds."""

    __tablename__ = "series"

    id: Mapped[uuid.UUID] = _uuid()
    creator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("creator.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("audience_hypothesis.id", ondelete="SET NULL"))
    goal: Mapped[Goal] = mapped_column(_enum(Goal), default=Goal.GROW)
    mode: Mapped[Mode] = mapped_column(_enum(Mode), default=Mode.EXPLORE)
    status: Mapped[SeriesStatus] = mapped_column(_enum(SeriesStatus), default=SeriesStatus.ACTIVE)
    created_at: Mapped[datetime] = _created()

    creator: Mapped[Creator] = relationship(back_populates="series")
    concepts: Mapped[list[Concept]] = relationship(back_populates="series")


class Concept(Base):
    __tablename__ = "concept"

    id: Mapped[uuid.UUID] = _uuid()
    creator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("creator.id", ondelete="CASCADE"))
    # Set on insert to the creator's current series when left empty (see _ideas_belong_to_a_series).
    series_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)
    idea: Mapped[str] = mapped_column(Text)
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("audience_hypothesis.id", ondelete="SET NULL"))
    status: Mapped[ConceptStatus] = mapped_column(_enum(ConceptStatus), default=ConceptStatus.ACTIVE)
    # Archived ideas leave the lists but keep their results and learnings.
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()

    creator: Mapped[Creator] = relationship(back_populates="concepts")
    series: Mapped[Series] = relationship(back_populates="concepts")
    briefs: Mapped[list[Brief]] = relationship(back_populates="concept")
    tests: Mapped[list[Test]] = relationship(back_populates="concept")


class Brief(Base):
    __tablename__ = "brief"

    id: Mapped[uuid.UUID] = _uuid()
    concept_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("concept.id", ondelete="CASCADE"))
    format: Mapped[BriefFormat] = mapped_column(_enum(BriefFormat))
    mode: Mapped[Mode] = mapped_column(_enum(Mode))
    hooks: Mapped[list] = mapped_column(JSONType, default=list)  # on-screen hook options
    model_call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_call.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _created()

    concept: Mapped[Concept] = relationship(back_populates="briefs")
    slots: Mapped[list[Slot]] = relationship(back_populates="brief", order_by="Slot.position")


class Slot(Base):
    __tablename__ = "slot"
    __table_args__ = (UniqueConstraint("brief_id", "kind", "position"),)

    id: Mapped[uuid.UUID] = _uuid()
    brief_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("brief.id", ondelete="CASCADE"))
    kind: Mapped[SlotKind] = mapped_column(_enum(SlotKind))
    position: Mapped[int] = mapped_column(Integer, default=0)
    instruction: Mapped[str] = mapped_column(Text, default="")

    brief: Mapped[Brief] = relationship(back_populates="slots")
    clips: Mapped[list[Clip]] = relationship(back_populates="slot")


class Clip(Base):
    __tablename__ = "clip"

    id: Mapped[uuid.UUID] = _uuid()
    slot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("slot.id", ondelete="CASCADE"))
    storage_path: Mapped[str] = mapped_column(Text)
    duration_s: Mapped[float | None] = mapped_column(Float)
    probe: Mapped[dict] = mapped_column(JSONType, default=dict)
    status: Mapped[ClipStatus] = mapped_column(_enum(ClipStatus), default=ClipStatus.PENDING_UPLOAD)
    reject_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()

    slot: Mapped[Slot] = relationship(back_populates="clips")


class Test(Base):
    __tablename__ = "test"
    __test__ = False  # stop pytest collecting this class

    id: Mapped[uuid.UUID] = _uuid()
    concept_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("concept.id", ondelete="CASCADE"))
    brief_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("brief.id"))
    lead_metric: Mapped[LeadMetric] = mapped_column(_enum(LeadMetric))
    round_number: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[TestStatus] = mapped_column(_enum(TestStatus), default=TestStatus.BUILDING)
    paused_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()

    concept: Mapped[Concept] = relationship(back_populates="tests")
    variants: Mapped[list[Variant]] = relationship(back_populates="test")
    verdicts: Mapped[list[Verdict]] = relationship(back_populates="test")


class Variant(Base):
    __tablename__ = "variant"

    id: Mapped[uuid.UUID] = _uuid()
    test_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test.id", ondelete="CASCADE"))
    kind: Mapped[VariantKind] = mapped_column(_enum(VariantKind), default=VariantKind.TEST)
    recipe_version: Mapped[int] = mapped_column(Integer, default=1)
    recipe: Mapped[dict] = mapped_column(JSONType)  # validated by app.domain.recipe.Recipe
    render_path: Mapped[str | None] = mapped_column(Text)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()

    test: Mapped[Test] = relationship(back_populates="variants")
    publish_attempts: Mapped[list[PublishAttempt]] = relationship(back_populates="variant")
    posts: Mapped[list[Post]] = relationship(back_populates="variant")


class Post(Base):
    """A reel on Instagram. variant_id is null for the creator's back catalogue."""

    __tablename__ = "post"

    id: Mapped[uuid.UUID] = _uuid()
    ig_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ig_account.id", ondelete="CASCADE"))
    variant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("variant.id", ondelete="SET NULL"))
    ig_media_id: Mapped[str] = mapped_column(String(64), unique=True)
    permalink: Mapped[str | None] = mapped_column(Text)
    caption: Mapped[str | None] = mapped_column(Text)
    duration_s: Mapped[float | None] = mapped_column(Float)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_trial: Mapped[bool] = mapped_column(Boolean, default=False)
    # The API never reports graduation, so we record when the creator tells us.
    graduated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    variant: Mapped[Variant | None] = relationship(back_populates="posts")
    snapshots: Mapped[list[MetricSnapshot]] = relationship(back_populates="post")
    comments: Mapped[list[Comment]] = relationship(back_populates="post")


class PublishAttempt(Base):
    __tablename__ = "publish_attempt"

    id: Mapped[uuid.UUID] = _uuid()
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("variant.id", ondelete="CASCADE"))
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    as_trial: Mapped[bool] = mapped_column(Boolean, default=True)
    container_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[PublishStatus] = mapped_column(_enum(PublishStatus), default=PublishStatus.SCHEDULED)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    post_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("post.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    variant: Mapped[Variant] = relationship(back_populates="publish_attempts")


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshot"
    __table_args__ = (UniqueConstraint("post_id", "age"),)

    id: Mapped[uuid.UUID] = _uuid()
    post_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("post.id", ondelete="CASCADE"))
    age: Mapped[SnapshotAge] = mapped_column(_enum(SnapshotAge))
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # True when every view so far came from non-followers (trial reel, not yet graduated).
    non_follower_only: Mapped[bool] = mapped_column(Boolean, default=False)
    views: Mapped[int | None] = mapped_column(BigInteger)
    reach: Mapped[int | None] = mapped_column(BigInteger)
    likes: Mapped[int | None] = mapped_column(BigInteger)
    comments: Mapped[int | None] = mapped_column(BigInteger)
    saves: Mapped[int | None] = mapped_column(BigInteger)
    shares: Mapped[int | None] = mapped_column(BigInteger)
    total_interactions: Mapped[int | None] = mapped_column(BigInteger)
    avg_watch_time_ms: Mapped[int | None] = mapped_column(BigInteger)
    total_watch_time_ms: Mapped[int | None] = mapped_column(BigInteger)
    skip_rate: Mapped[float | None] = mapped_column(Float)
    raw: Mapped[dict] = mapped_column(JSONType, default=dict)

    post: Mapped[Post] = relationship(back_populates="snapshots")


class Comment(Base):
    """Third-party text: stored without the commenter's username."""

    __tablename__ = "comment"

    id: Mapped[uuid.UUID] = _uuid()
    post_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("post.id", ondelete="CASCADE"))
    ig_comment_hash: Mapped[str] = mapped_column(String(64), unique=True)
    text: Mapped[str] = mapped_column(Text)
    commented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    post: Mapped[Post] = relationship(back_populates="comments")


class TagSet(Base):
    __tablename__ = "tag_set"

    id: Mapped[uuid.UUID] = _uuid()
    post_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("post.id", ondelete="CASCADE"))
    variant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("variant.id", ondelete="CASCADE"))
    vocabulary_version: Mapped[int] = mapped_column(Integer)
    tags: Mapped[dict] = mapped_column(JSONType)
    model_call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("model_call.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _created()


class Verdict(Base):
    __tablename__ = "verdict"

    id: Mapped[uuid.UUID] = _uuid()
    test_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("test.id", ondelete="CASCADE"))
    call: Mapped[VerdictCall] = mapped_column(_enum(VerdictCall))
    confidence: Mapped[Confidence] = mapped_column(_enum(Confidence))
    evidence: Mapped[dict] = mapped_column(JSONType)
    explanation: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(200))
    # Null until a person approves it (phase 2 human review).
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()

    test: Mapped[Test] = relationship(back_populates="verdicts")


class PlaybookEntry(Base):
    __tablename__ = "playbook_entry"
    __table_args__ = (
        UniqueConstraint("creator_id", "series_id", "element_type", "key", "outcome", name="uq_playbook_entry_key"),
    )

    id: Mapped[uuid.UUID] = _uuid()
    creator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("creator.id", ondelete="CASCADE"))
    # Learnings belong to the series whose test found them.
    series_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)
    finding: Mapped[str] = mapped_column(Text)
    element_type: Mapped[str] = mapped_column(String(32))  # hook, opener, ending, clip, concept, audience
    # Normalised element description; a repeat finding updates the same entry.
    key: Mapped[str] = mapped_column(String(300), default="")
    label: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str] = mapped_column(String(16), default="works")  # works, avoid, spent
    supporting_test_ids: Mapped[list] = mapped_column(JSONType, default=list)
    strength: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Alert(Base):
    """Something the creator (and the team) must act on, e.g. a refused trial reel."""

    __tablename__ = "alert"

    id: Mapped[uuid.UUID] = _uuid()
    creator_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("creator.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    context: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = _created()
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelCall(Base):
    __tablename__ = "model_call"

    id: Mapped[uuid.UUID] = _uuid()
    # Outputs can hold the creator's own words, so they go when the creator is deleted.
    creator_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("creator.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    input_refs: Mapped[dict] = mapped_column(JSONType, default=dict)
    output: Mapped[dict] = mapped_column(JSONType, default=dict)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    # use_alter breaks the brief -> model_call -> test -> brief cycle when creating tables.
    test_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("test.id", ondelete="SET NULL", use_alter=True, name="fk_model_call_test")
    )
    created_at: Mapped[datetime] = _created()


# --- Invariants ---------------------------------------------------------------------------


def default_series(session: Session, creator_id: uuid.UUID) -> Series:
    """The series new ideas go into when none is named: the newest active one, or a new one."""
    with session.no_autoflush:
        pending = [o for o in session.new if isinstance(o, Series) and o.creator_id == creator_id]
        found = next((o for o in pending if o.status in (None, SeriesStatus.ACTIVE)), None) or session.scalar(
            select(Series)
            .where(Series.creator_id == creator_id, Series.status == SeriesStatus.ACTIVE)
            .order_by(Series.created_at.desc())
            .limit(1)
        )
        if found is not None:
            return found
        creator = session.get(Creator, creator_id)
        count = session.scalar(select(func.count()).select_from(Series).where(Series.creator_id == creator_id))
        series = Series(
            creator_id=creator_id,
            name="My first series" if not count else f"Series {count + 1}",
            goal=creator.goal if creator else Goal.GROW,
            mode=Mode.EXPLORE,
            status=SeriesStatus.ACTIVE,
        )
        session.add(series)
        return series


@event.listens_for(Session, "before_flush")
def _ideas_belong_to_a_series(session: Session, flush_context, instances) -> None:
    """Every idea belongs to a series. An idea saved without one joins the creator's current series."""
    for obj in list(session.new):
        if isinstance(obj, Concept) and obj.series_id is None and obj.series is None:
            obj.series = default_series(session, obj.creator_id)
