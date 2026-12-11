"""HTTP API for the phone web app and the review console. Sign-in lives in app.api.auth."""

from __future__ import annotations

import datetime as dt
import re
import statistics
import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import current_creator, end_session, is_reviewer, require_reviewer
from app.config import get_settings
from app.db import get_session
from app.domain import render
from app.domain.fingerprint import video_fingerprint
from app.domain.verdict import LEAD_METRIC_FOR_GOAL, boost_candidates, build_baseline
from app.integrations.crypto import get_cipher
from app.integrations.instagram import InstagramError, get_instagram_client
from app.integrations.model_client import get_model_client, logged_call
from app.integrations.storage import LocalStorage, get_storage
from app.models import (
    Alert,
    AudienceHypothesis,
    Brief,
    BriefFormat,
    Clip,
    ClipStatus,
    Concept,
    Creator,
    FollowerDay,
    Goal,
    HypothesisSource,
    HypothesisStatus,
    IgAccount,
    PlannedPost,
    PlaybookEntry,
    Post,
    PublishAttempt,
    Question,
    Slot,
    SnapshotAge,
    TagSet,
    Test,
    TestStatus,
    Variant,
    Verdict,
)
from app.services import (
    accounts,
    audience,
    backtest,
    builder,
    creative,
    deck,
    growth,
    moments,
    nextup,
    numbers,
    patterns,
    planner,
    plans,
    publisher,
    questions,
    remix,
    setup,
    similar,
    themes,
    today,
    trials,
    verdicts,
)
from app.services.verdicts import _snapshot, _value
from app.worker import jobs

router = APIRouter()

MAX_CLIP_BYTES = 2 * 1024**3
UPLOAD_LINK_TTL_S = 6 * 3600


# --- Dependencies -----------------------------------------------------------------------


def _owned(session: Session, model, obj_id: uuid.UUID, creator: Creator):
    """Load a record and check it belongs to the creator, walking up the ownership chain."""
    obj = session.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, "Not found.")
    node = obj
    chain = {
        Clip: ("slot_id", Slot),
        Slot: ("brief_id", Brief),
        Brief: ("concept_id", Concept),
        Variant: ("test_id", Test),
        Test: ("concept_id", Concept),
    }
    while type(node) in chain:
        attr, parent = chain[type(node)]
        node = session.get(parent, getattr(node, attr))
    owner = getattr(node, "creator_id", None)
    if owner != creator.id:
        raise HTTPException(404, "Not found.")
    return obj


# --- Schemas ------------------------------------------------------------------------------


class CreatorIn(BaseModel):
    email: EmailStr | None = None
    display_name: str | None = None
    goal: Goal = Goal.GROW


class ProfileIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    goal: Goal | None = None
    follower_goal: int | None = Field(default=None, ge=0, le=100_000_000)  # 0 clears it
    voice: str | None = Field(default=None, max_length=400)  # how they describe the way they write
    adult: bool | None = None  # "I am 18 or over"; once confirmed it stays confirmed


class OptionsIn(BaseModel):
    kind: str = Field(pattern="^(hook|caption)$")
    nudge: str | None = Field(default=None, pattern="^(shorter|bolder|warmer|funnier|plainer)$")
    current: str | None = Field(default=None, max_length=2200)


class InviteIn(BaseModel):
    email: EmailStr
    display_name: str | None = None


class OnboardingIn(BaseModel):
    viewer: str = Field(min_length=2, description="The one viewer the content is for")
    feeling: str = Field(default="", description="What is on that viewer's mind (optional)")
    when: str | None = None
    stops_to_watch: str | None = None
    goal: Goal | None = None


class HypothesesIn(BaseModel):
    labels: list[str] = Field(min_length=1, max_length=3)


class ConceptIn(BaseModel):
    idea: str = Field(min_length=2)
    hypothesis_id: uuid.UUID | None = None


class BriefIn(BaseModel):
    format: BriefFormat = BriefFormat.LIGHT


class ApproveIn(BaseModel):
    caption: str | None = None
    hook_text: str | None = None


class TextStyleIn(BaseModel):
    style: str


class ScheduleIn(BaseModel):
    start: date
    time: dt.time = dt.time(18, 0)
    per_day: int = Field(default=2, ge=1, le=6)


class ResumeIn(BaseModel):
    as_ordinary_reels: bool = False


class ReleaseIn(BaseModel):
    explanation: str | None = None
    reviewer: str = "reviewer"


def _row(obj, *fields) -> dict:
    out = {}
    for f in fields:
        v = getattr(obj, f)
        out[f] = v.value if hasattr(v, "value") else v
    return out


# --- Creator and onboarding -----------------------------------------------------------------


@router.get("/health")
def health():
    return {"ok": True}


@router.post("/creators", status_code=201)
def create_creator(body: CreatorIn, session: Session = Depends(get_session)):
    if get_settings().is_prod:
        raise HTTPException(404)  # hosted, people join by emailed link or Instagram
    c = Creator(email=body.email and body.email.lower(), display_name=body.display_name, goal=body.goal)
    session.add(c)
    session.commit()
    return {"id": str(c.id)}


@router.get("/me")
def me(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    acct = session.scalar(
        select(IgAccount).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
    )
    return {
        **_row(creator, "id", "email", "display_name", "goal", "mode", "onboarding", "follower_goal"),
        "reviewer": is_reviewer(creator),
        "adult_confirmed": creator.adult_confirmed_at is not None,
        "instagram": None
        if acct is None
        else {
            **_row(acct, "username", "followers_count", "trial_eligible"),
            "trial_min_followers": get_settings().trial_min_followers,
        },
    }


@router.delete("/me", status_code=204)
def delete_me(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    accounts.disconnect_and_delete(session, creator, get_storage())
    session.commit()
    response = Response(status_code=204)
    end_session(response)
    return response


@router.patch("/me")
def update_me(body: ProfileIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    if body.display_name is not None:
        creator.display_name = body.display_name.strip() or None
    if body.goal is not None:
        creator.goal = body.goal
    if body.follower_goal is not None:
        creator.follower_goal = body.follower_goal or None
    if body.voice is not None:
        creator.onboarding = {**(creator.onboarding or {}), "voice": body.voice.strip()}
    if body.adult and creator.adult_confirmed_at is None:
        creator.adult_confirmed_at = datetime.now(UTC)
    session.commit()
    return _row(creator, "id", "display_name", "goal", "follower_goal")


@router.post("/me/instagram/disconnect", status_code=204)
def disconnect_instagram(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Stop using Instagram for this account. Nothing is deleted; connecting again picks up where it left off."""
    for acct in session.scalars(
        select(IgAccount).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
    ):
        acct.token_ciphertext, acct.token_expires_at, acct.disconnected_at = None, None, datetime.now(UTC)
    session.commit()


@router.put("/me/onboarding")
def onboarding(
    body: OnboardingIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    creator.onboarding = body.model_dump(mode="json", exclude_none=True)
    if body.goal:
        creator.goal = body.goal
    # With Instagram connected first, what the creator already posts sharpens the suggestions.
    captions = session.scalars(
        select(Post.caption)
        .join(IgAccount, Post.ig_account_id == IgAccount.id)
        .where(IgAccount.creator_id == creator.id, Post.variant_id.is_(None), Post.caption.is_not(None))
        .order_by(Post.published_at.desc())
        .limit(12)
    ).all()
    suggestions, _ = logged_call(
        session,
        get_model_client(),
        "audience_expand",
        {"creator_id": str(creator.id)},
        "expand_audience",
        creator_id=creator.id,
        viewer=body.viewer,
        feeling=body.feeling,
        captions=[c[:200] for c in captions if c.strip()],
    )
    session.commit()
    return {"suggestions": suggestions}


@router.post("/me/hypotheses", status_code=201)
def set_hypotheses(
    body: HypothesesIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    rows = [
        AudienceHypothesis(creator_id=creator.id, label=label, source=HypothesisSource.ONBOARDING)
        for label in body.labels
    ]
    session.add_all(rows)
    session.commit()
    return [{"id": str(h.id), "label": h.label} for h in rows]


@router.get("/me/hypotheses")
def list_hypotheses(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    rows = session.scalars(select(AudienceHypothesis).where(AudienceHypothesis.creator_id == creator.id))
    out = []
    for h in rows:
        ev = h.evidence or {}
        c = ev.get("comments") or {}
        tests = ev.get("tests") or {}
        out.append(
            {
                **_row(h, "id", "label", "source", "status", "support_score"),
                "comment_posts": c.get("posts", 0),
                "comment_count": c.get("comments", 0),
                "comment_group": c.get("group_label"),
                "tests_won": sum(1 for d in tests.values() if d > 0),
                "tests_flat": sum(1 for d in tests.values() if d < 0),
            }
        )
    out.sort(key=lambda r: (r["status"] == "dropped", -r["support_score"]))
    return out


@router.post("/me/hypotheses/refresh")
def refresh_hypotheses(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Re-read recent comments for audience signals now, instead of waiting for the background run."""
    model = get_model_client()
    found = audience.detect_audiences(session, creator, model)
    session.commit()
    said = themes.detect_themes(session, creator, model)
    session.commit()
    # Also fetch anything new from Instagram in the background: new reels, new comments, videos to watch.
    for acct_id in session.scalars(
        select(IgAccount.id).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
    ):
        jobs.defer("ingest_account", account_id=str(acct_id))
    return {"updated": len(found), "themes": len(said)}


@router.post("/hypotheses/{hypothesis_id}/drop", status_code=204)
def drop_hypothesis(
    hypothesis_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    h = session.get(AudienceHypothesis, hypothesis_id)
    if h is None or h.creator_id != creator.id:
        raise HTTPException(404)
    h.status = HypothesisStatus.DROPPED
    session.commit()
    return Response(status_code=204)


@router.get("/me/playbook")
def my_playbook(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    rows = session.scalars(
        select(PlaybookEntry).where(PlaybookEntry.creator_id == creator.id).order_by(PlaybookEntry.strength.desc())
    )
    return [
        {
            **_row(p, "id", "element_type", "label", "outcome", "finding", "strength"),
            "tests": len(p.supporting_test_ids),
        }
        for p in rows
    ]


@router.get("/me/audit")
def audit(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """A first read of the back catalogue: what has shown signal so far."""
    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    rows = []
    # The audit covers what the creator posted on their own, not this product's test variants.
    own = select(Post).where(Post.ig_account_id.in_(acct_ids), Post.variant_id.is_(None))
    # Trial reels only reach strangers, so they have their own card; this one is the main reels.
    # With no main reels at all (an account that only posts trials) the trials stand in.
    main = list(session.scalars(own.where(Post.is_trial.is_(False))))
    for post in main or session.scalars(own):
        val, reach = _value(metric, _snapshot(session, post), post)
        if val is not None:
            rows.append((post, val, reach))
    if not rows:
        return {"status": "waiting", "message": "Still reading your reels. Check back in a few minutes."}
    t = verdicts.get_thresholds()
    baseline = build_baseline([v for _, v, _ in rows], t=t)
    top = boost_candidates([(str(p.id), v, r) for p, v, r in rows], baseline, t=t)
    by_id = {str(p.id): p for p, _, _ in rows}
    return {
        "status": "ready",
        "lead_metric": metric.value,
        "reels_read": len(rows),
        "typical": baseline.median,
        "spread": baseline.spread,
        "median_reach": statistics.median(r for _, _, r in rows),
        "stand_outs": [
            {**t, "caption": by_id[t["post_id"]].caption, "permalink": by_id[t["post_id"]].permalink} for t in top
        ],
        "patterns": patterns.find(session, creator)[:5],
        "reels_watched": _watched(session, acct_ids),
    }


@router.get("/me/trials")
def my_trials(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """What the creator's trial reels have shown, including those posted before they joined."""
    return trials.summary(session, creator) or {"trials": 0}


@router.get("/me/setup")
def my_setup(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """How far the first read of a newly connected account has got."""
    return setup.status(session, _live_account(session, creator))


@router.post("/me/setup/retry", status_code=202)
def retry_setup(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Start the first read again after it failed or stalled."""
    acct = _live_account(session, creator)
    if acct is None:
        raise HTTPException(400, "Connect Instagram first.")
    if not (acct.setup or {}).get("ready_at"):
        acct.setup = {}
        setup.begin(acct)
        session.commit()
    jobs.defer("ingest_account", account_id=str(acct.id))
    return setup.status(session, acct)


def _live_account(session: Session, creator: Creator) -> IgAccount | None:
    return session.scalar(
        select(IgAccount).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
    )


@router.get("/me/creative")
def my_creative(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """How the page comes across as a whole: what is steady, what pulls in different directions."""
    if creator.creative_audit:
        return {"status": "ready", **creator.creative_audit}
    described = len(creative.reels_for(session, creator))
    return {"status": "waiting", "reels": described, "needed": creative.MIN_REELS}


@router.post("/me/creative", status_code=202)
def redo_creative(creator: Creator = Depends(current_creator)):
    """Read the page again, for instance after a run of new reels."""
    jobs.defer("creative_audit", creator_id=str(creator.id))
    return {"queued": True}


class PlanIn(BaseModel):
    idea: str = Field(min_length=2, max_length=400)
    first_line: str = Field(min_length=2, max_length=200)
    format: str | None = None
    why: str | None = Field(default=None, max_length=600)


@router.post("/me/plans", status_code=201)
def make_plan(body: PlanIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Turn an idea into what to put on screen, what to film and what to write, in the creator's voice."""
    try:
        concept = plans.make(
            session, creator, get_model_client(),
            idea=body.idea, first_line=body.first_line, fmt=body.format, why=body.why,
        )  # fmt: skip
    except Exception as exc:
        session.rollback()
        raise HTTPException(502, "We couldn't write the plan just now. Try again in a moment.") from exc
    session.commit()
    return {"id": concept.id}


@router.get("/plans/{concept_id}")
def get_plan(
    concept_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    concept = _owned(session, Concept, concept_id, creator)
    if not concept.plan:
        raise HTTPException(404, "No plan for this idea yet")
    return {"id": concept.id, **concept.plan}


@router.get("/me/working")
def my_working(creator: Creator = Depends(current_creator)):
    """Which subjects and caption habits go with better results, from the creator's own reels."""
    return creator.working or {"subjects": [], "captions": []}


@router.get("/me/next")
def my_next(creator: Creator = Depends(current_creator)):
    """A few reels to make next, each with the evidence it rests on."""
    return creator.next_reels or {"ideas": [], "learned": []}


@router.post("/me/next", status_code=202)
def redo_next(creator: Creator = Depends(current_creator)):
    """Fresh ideas, for instance once these have been used."""
    jobs.defer("next_reels", creator_id=str(creator.id))
    return {"queued": True}


# --- Try this today ---------------------------------------------------------------------------------


@router.get("/me/today")
def my_today(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """The one thing to make today: clip, words, overlay, caption and how many versions, with why.

    Refreshed each morning. If the stored one is from an earlier day, a fresh one is queued and the
    old one is shown until it lands."""
    if today.claim_refresh(creator):
        session.commit()
        jobs.defer("today_pick", creator_id=str(creator.id))
    if today.mark_seen(creator):
        session.commit()
    out = today.public(creator.today)
    if out and not out.get("summary"):  # picked before the one-line summary existed
        out["summary"] = today.summary(today.opening_plan(session, creator), out["clip"])
    return {"today": out}


# --- The morning deck --------------------------------------------------------------------------------


@router.get("/me/deck")
def my_deck(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """This morning's suggestions as cards to keep or pass. A fresh pick and fresh ideas are queued
    once a day; the cards already here are shown until they land."""
    queue = []
    if today.claim_refresh(creator):
        queue.append("today_pick")
    if nextup.claim_fresh(creator):
        queue.append("deck_ideas")
    out = deck.view(creator)
    if any(c["kind"] == "today" for c in out["cards"]):
        today.mark_seen(creator)  # the pick is on top of the deck, so she sees it
    session.commit()
    for name in queue:
        jobs.defer(name, creator_id=str(creator.id))
    return {**out, "refreshing": bool(queue)}


class SwipeIn(BaseModel):
    card_id: str = Field(min_length=6, max_length=40)
    liked: bool
    reason: str = Field(default="", max_length=300)


@router.post("/me/deck/swipe")
def swipe_card(body: SwipeIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Keep or pass one card. Both are remembered: what she keeps is a direction later suggestions
    lean towards, what she passes (with her reason) one they steer away from."""
    if deck.swipe(creator, body.card_id, body.liked, body.reason) is None:
        raise HTTPException(404, "That card has been replaced by a newer one. Pull down to refresh.")
    session.commit()
    return deck.view(creator)


@router.post("/me/deck/undo")
def undo_swipe(body: SwipeIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    deck.undo(creator, body.card_id)
    session.commit()
    return deck.view(creator)


@router.post("/me/deck/more", status_code=202)
def more_cards(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """She has been through the deck: new ideas, and a new pick if she passed on today's."""
    view = deck.view(creator)
    jobs.defer("deck_ideas", creator_id=str(creator.id))
    passed_pick = any(
        f.get("what") == "pick" and not f.get("liked") and f.get("day") == datetime.now(UTC).date().isoformat()
        for f in creator.today_feedback or []
        if f.get("card")
    )
    if passed_pick and not any(c["kind"] == "today" for c in view["cards"] + view["kept"]):
        jobs.defer("today_pick", creator_id=str(creator.id))
    return {"queued": True}


@router.get("/me/posts/{post_id}/video")
def post_video(
    post_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    """A fresh link to play one of the creator's own reels in the app. Instagram's video links
    expire, so one is fetched when asked for rather than stored."""
    post = session.get(Post, post_id)
    acct = session.get(IgAccount, post.ig_account_id) if post else None
    if post is None or acct is None or acct.creator_id != creator.id:
        raise HTTPException(404)
    ig = get_instagram_client()
    try:
        token = accounts.token_for(session, acct, ig, get_cipher())
        reels = ig.list_reels(token, acct.ig_user_id)
        link = next((m.media_url for m in reels if m.ig_media_id == post.ig_media_id), None)
    except InstagramError as exc:
        raise HTTPException(502, "Instagram didn't answer. Try again in a moment.") from exc
    session.commit()  # token_for may have refreshed the token
    if not link or not link.startswith("http"):
        raise HTTPException(404, "Instagram won't let us play this one here.")
    return {"url": link}


class TodayAgainIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


@router.post("/me/today")
def redo_today(
    body: TodayAgainIn | None = None,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    """A different recommendation now, steering away from the last few. With a reason, that reason
    is remembered and every later pick is told to avoid the same miss."""
    today.mark_seen(creator)  # she is asking for another, so she has seen this one
    if body and body.reason and creator.today and creator.today.get("headline"):
        today.record_feedback(creator, "pick", creator.today["headline"], body.reason)
    try:
        out = today.pick(session, creator, get_model_client())
    except Exception as exc:
        session.rollback()
        raise HTTPException(502, "We couldn't work out a new one just now. Try again in a moment.") from exc
    if out is None:
        session.rollback()
        raise HTTPException(409, "We need a few more reels we can watch before we can suggest one.")
    session.commit()
    return {"today": today.public(out)}


class TodayStartIn(BaseModel):
    post_id: uuid.UUID
    openings: list[str] = Field(min_length=2, max_length=6)
    caption: str = Field(min_length=2, max_length=2200)
    style: str = Field(pattern="^(classic|label|shade)$")
    idea: str | None = Field(default=None, max_length=200)


@router.post("/me/today/start", status_code=201)
def start_today(
    body: TodayStartIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    """Turn the creator's choices into trial versions: one clip, their openings, one caption, one style."""
    openings = []
    for o in body.openings:
        o = " ".join(o.split())
        if not o or len(o) > 90:
            raise HTTPException(400, "Each opening needs to be between 1 and 90 characters.")
        if o.lower() not in {x.lower() for x in openings}:
            openings.append(o)
    if len(openings) < 2:
        raise HTTPException(400, "Write at least two different openings to compare.")
    if re.search(r"\[[^\]]*\]", body.caption):
        raise HTTPException(400, "Fill in the parts of the caption in [square brackets] first.")
    post = session.get(Post, body.post_id)
    acct = session.get(IgAccount, post.ig_account_id) if post else None
    if post is None or acct is None or acct.creator_id != creator.id:
        raise HTTPException(404)
    ig = get_instagram_client()
    try:
        token = accounts.token_for(session, acct, ig, get_cipher())
        test, variants = remix.start(
            session, creator, post, ig, token, get_storage(), get_model_client(),
            hooks=openings, caption=body.caption.strip(), style=body.style,
            idea=(body.idea or "").strip() or f"Today: {openings[0]}",
        )  # fmt: skip
    except (remix.RemixError, builder.BuildError) as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    except InstagramError as exc:
        session.rollback()
        raise HTTPException(400, "Instagram didn't answer. Reconnect your account and try again.") from exc
    if creator.today:
        creator.today = {**creator.today, "started_test_id": str(test.id)}
    session.commit()
    for v in variants:
        jobs.defer("render_variant", variant_id=str(v.id))
    return _test_out(session, test)


class ReplaceOpeningIn(BaseModel):
    line: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=2, max_length=300)
    current: list[str] = Field(default_factory=list, max_length=8)


@router.post("/me/today/openings/replace")
def replace_opening(
    body: ReplaceOpeningIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    """She turned an opening down and said why. Remember it, and write one in its place."""
    try:
        new = today.replace_opening(
            session, creator, get_model_client(), line=body.line, reason=body.reason, current=body.current
        )
    except Exception as exc:
        session.rollback()
        today.record_feedback(creator, "opening", body.line, body.reason)  # her reason still counts
        session.commit()
        raise HTTPException(502, "We couldn't write another one just now. Try again in a moment.") from exc
    session.commit()
    if new is None:
        raise HTTPException(
            409,
            "We noted why that one doesn't fit, but couldn't find another we can back up. "
            "Edit it yourself or remove it.",
        )
    return {"opening": new}


class TodayOptionsIn(BaseModel):
    kind: str = Field(pattern="^(hook|caption)$")
    current: str = Field(default="", max_length=2200)
    about: str = Field(default="", max_length=400)
    nudge: str | None = Field(default=None, pattern="^(shorter|bolder|warmer|funnier|plainer)$")


@router.post("/me/today/options")
def today_options(
    body: TodayOptionsIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    """Other ways to word one opening or the caption, in the creator's voice, before anything is built."""
    try:
        options, _ = logged_call(
            session,
            get_model_client(),
            "more_options",
            {"today": True, "kind": body.kind, "nudge": body.nudge},
            "more_options",
            creator_id=creator.id,
            kind=body.kind,
            concept=body.about or ((creator.today or {}).get("headline") or "today's reel"),
            current=body.current,
            voice=_voice(session, creator, body.kind),
            nudge=body.nudge,
            n=4,
        )
    except Exception as exc:
        session.rollback()
        raise HTTPException(502, "We couldn't write more options just now. Try again in a moment.") from exc
    session.commit()
    return {"kind": body.kind, "options": options}


def _watched(session: Session, acct_ids) -> int:
    """How many reels the model has watched, as opposed to read the caption of."""
    post_ids = select(Post.id).where(Post.ig_account_id.in_(acct_ids)).scalar_subquery()
    rows = session.scalars(select(TagSet.post_id).where(TagSet.post_id.in_(post_ids), TagSet.source == "video"))
    return len(set(rows))


@router.get("/me/growth")
def my_growth(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Followers over time, with tests marked, and what has gone along with new followers."""
    return growth.summary(session, creator)


@router.get("/me/numbers")
def my_numbers(days: int = 30, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """The dashboard: followers, the period's headline numbers, each reel, and what has worked."""
    return numbers.summary(session, creator, days)


# --- Scheduling ordinary reels ----------------------------------------------------------------------


class PlannedIn(BaseModel):
    caption: str | None = Field(default=None, max_length=2200)
    scheduled_for: datetime | None = None
    unschedule: bool = False
    # Schedule it even though it matches something already posted.
    anyway: bool = False


def _planned(session: Session, planned_id: uuid.UUID, creator: Creator) -> PlannedPost:
    p = session.get(PlannedPost, planned_id)
    if p is None or p.creator_id != creator.id:
        raise HTTPException(404, "Not found.")
    return p


def _too_similar(session: Session, p: PlannedPost) -> list[dict]:
    """Posts already up, and other reels waiting to go out, that this one repeats."""
    if p.status == "published":
        return []
    return similar.find(session, p.creator_id, p.caption, p.duration_s, p.fingerprint, planned_id=p.id)


def _planned_out(session: Session, p: PlannedPost, held: bool = False) -> dict:
    post = session.get(Post, p.post_id) if p.post_id else None
    return {
        "similar": _too_similar(session, p),
        # True when we did not schedule it because it repeats an earlier post.
        "held": held,
        **_row(p, "id", "caption", "status", "scheduled_for", "duration_s", "notes", "created_at"),
        "preview_url": get_storage().public_url(p.storage_path, ttl_s=3600) if p.status != "published" else None,
        "permalink": post.permalink if post else None,
        "problem": {
            "token": "Your Instagram connection expired. Connect again, then pick a new time.",
            "not connected": "Instagram wasn't connected. Connect it, then pick a new time.",
        }.get(p.error or "", "Instagram wouldn't take it. Pick a new time to try again.")
        if p.status == "failed"
        else None,
    }


def _best_time(session: Session, creator: Creator) -> dict | None:
    """When this creator's own reels have done best, as a suggestion for the time picker."""
    out = numbers.summary(session, creator, 90).get("timing")
    if not out:
        return None
    part = max(out["daypart"], key=lambda g: g["value"], default=None)
    day = max(out["weekday"], key=lambda g: g["value"], default=None)
    hour = {"Morning": 8, "Afternoon": 13, "Evening": 19, "Night": 22}.get(part["label"]) if part else None
    if hour is None and day is None:
        return None
    return {"daypart": part and part["label"], "hour": hour, "weekday": day and day["label"], "enough": out["enough"]}


@router.get("/me/planned")
def my_planned(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    rows = session.scalars(
        select(PlannedPost)
        .where(PlannedPost.creator_id == creator.id, PlannedPost.status.notin_(["uploading", "cancelled"]))
        .order_by(PlannedPost.scheduled_for.is_(None).desc(), PlannedPost.scheduled_for.desc())
        .limit(40)
    )
    acct = session.scalar(
        select(IgAccount).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
    )
    return {
        "timezone": acct.timezone if acct else "Europe/London",
        "best_time": _best_time(session, creator),
        "posts": [_planned_out(session, p) for p in rows],
    }


@router.post("/me/planned", status_code=201)
def start_planned(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Begin uploading a finished reel to post later."""
    key = f"clips/{creator.id}/planned/{uuid.uuid4()}.mp4"
    p = PlannedPost(creator_id=creator.id, storage_path=key)
    session.add(p)
    session.commit()
    return {"id": str(p.id), "upload_url": get_storage().upload_url(key, UPLOAD_LINK_TTL_S)}


@router.post("/planned/{planned_id}/uploaded")
def planned_uploaded(
    planned_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    p = _planned(session, planned_id, creator)
    storage = get_storage()
    size = storage.size(p.storage_path)
    if size is None:
        raise HTTPException(400, "Upload not received.")
    problems = ["That video is too large."] if size > MAX_CLIP_BYTES else []
    if not problems:
        try:
            probe = render.probe(storage.source(p.storage_path))
        except Exception:
            problems = ["We couldn't read this video. Try exporting it again."]
        else:
            problems = render.clip_problems(probe, min_s=3.0)
            p.duration_s, p.notes = probe.duration_s, render.clip_notes(probe)
            p.fingerprint = video_fingerprint(storage.source(p.storage_path), probe.duration_s) or None
    if problems:
        storage.delete(p.storage_path)
        session.delete(p)
        session.commit()
        raise HTTPException(400, " ".join(problems))
    p.status = "ready"
    session.commit()
    return _planned_out(session, p)


@router.patch("/planned/{planned_id}")
def edit_planned(
    planned_id: uuid.UUID,
    body: PlannedIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    p = _planned(session, planned_id, creator)
    if p.status == "published":
        raise HTTPException(400, "This reel has already been posted.")
    if body.caption is not None:
        p.caption = body.caption
    held = False
    try:
        if body.unschedule:
            planner.schedule(session, p, None)
        elif body.scheduled_for is not None:
            session.flush()
            # A repeat of something already posted needs the creator to say "post it anyway".
            held = not body.anyway and any(m["level"] == "same" for m in _too_similar(session, p))
            if not held:
                planner.schedule(session, p, body.scheduled_for)
    except planner.PlanError as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    session.commit()
    return _planned_out(session, p, held=held)


@router.delete("/planned/{planned_id}", status_code=204)
def delete_planned(
    planned_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    p = _planned(session, planned_id, creator)
    if p.status != "published":
        get_storage().delete(p.storage_path)
    session.delete(p)
    session.commit()


class RemixIn(BaseModel):
    post_id: uuid.UUID


@router.get("/me/remix")
def remix_candidates(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """The creator's best past reels, each of which can be tested with new openings, no filming."""
    return remix.candidates(session, creator)


@router.post("/me/remix", status_code=201)
def start_remix(body: RemixIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    post = session.get(Post, body.post_id)
    acct = session.get(IgAccount, post.ig_account_id) if post else None
    if post is None or acct is None or acct.creator_id != creator.id:
        raise HTTPException(404)
    ig = get_instagram_client()
    try:
        token = accounts.token_for(session, acct, ig, get_cipher())
        test, variants = remix.start(session, creator, post, ig, token, get_storage(), get_model_client())
    except (remix.RemixError, builder.BuildError) as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    except InstagramError as exc:
        session.rollback()
        raise HTTPException(400, "Instagram didn't answer. Reconnect your account and try again.") from exc
    session.commit()
    for v in variants:
        jobs.defer("render_variant", variant_id=str(v.id))
    return _test_out(session, test)


# --- Questions about her own reels -----------------------------------------------------------------


class QuestionIn(BaseModel):
    text: str = Field(min_length=6, max_length=300)


class QuestionTestIn(BaseModel):
    post_id: uuid.UUID


def _question(session: Session, question_id: uuid.UUID, creator: Creator) -> Question:
    q = session.get(Question, question_id)
    if q is None or q.creator_id != creator.id:
        raise HTTPException(404)
    return q


@router.get("/me/questions")
def my_questions(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Questions she has asked, newest first, each with what it found, plus a few to start from."""
    rows = session.scalars(
        select(Question).where(Question.creator_id == creator.id).order_by(Question.created_at.desc()).limit(20)
    )
    return {
        "questions": [
            {
                "id": str(q.id),
                "text": q.text,
                "status": q.status,
                "result": (q.result or {}).get("line"),
                "created_at": q.created_at,
            }
            for q in rows
        ],
        "examples": questions.EXAMPLES,
    }


@router.post("/me/questions", status_code=201)
def ask_question(
    body: QuestionIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    """Ask what works on her reels, in her own words. Answered from past reels straight away, with
    the offer of a test that settles it where the app can change the thing asked about."""
    try:
        q = questions.ask(session, creator, body.text, get_model_client())
    except questions.QuestionError as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        session.rollback()
        raise HTTPException(502, "We couldn't read that question just now. Try again in a moment.") from exc
    session.commit()
    return questions.view(session, creator, q)


@router.get("/me/questions/{question_id}")
def get_question(
    question_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    return questions.view(session, creator, _question(session, question_id, creator))


@router.delete("/me/questions/{question_id}", status_code=204)
def delete_question(
    question_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    session.delete(_question(session, question_id, creator))
    session.commit()


@router.post("/me/questions/{question_id}/test", status_code=201)
def test_question(
    question_id: uuid.UUID,
    body: QuestionTestIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    """Settle the question with trial versions of one of her reels that differ only in the look asked about."""
    q = _question(session, question_id, creator)
    post = session.get(Post, body.post_id)
    acct = session.get(IgAccount, post.ig_account_id) if post else None
    if post is None or acct is None or acct.creator_id != creator.id:
        raise HTTPException(404)
    ig = get_instagram_client()
    try:
        token = accounts.token_for(session, acct, ig, get_cipher())
        test, variants = questions.start_test(session, creator, q, post, ig, token, get_storage(), get_model_client())
    except (questions.QuestionError, remix.RemixError, builder.BuildError) as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    except InstagramError as exc:
        session.rollback()
        raise HTTPException(400, "Instagram didn't answer. Reconnect your account and try again.") from exc
    session.commit()
    for v in variants:
        jobs.defer("render_variant", variant_id=str(v.id))
    return _test_out(session, test)


@router.get("/me/themes")
def my_themes(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """What viewers keep saying in comments, each with a video idea where one follows."""
    have = {c.idea.strip().lower() for c in session.scalars(select(Concept).where(Concept.creator_id == creator.id))}
    return [
        {
            **_row(t, "id", "kind", "label", "comment_count", "examples"),
            "reels": len(t.post_ids or []),
            "idea": t.idea if t.idea and t.idea.strip().lower() not in have else None,
        }
        for t in themes.current(session, creator.id)
    ]


@router.get("/me/content")
def my_content(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Every reel we know about, with what it is, what it was for and how it did."""
    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    said: dict[str, list[str]] = {}
    for t in themes.current(session, creator.id):
        for pid in t.post_ids or []:
            said.setdefault(pid, []).append(t.label)
    out = []
    posts = session.scalars(
        select(Post).where(Post.ig_account_id.in_(acct_ids)).order_by(Post.published_at.desc()).limit(200)
    )
    for post in posts:
        ts = session.scalar(select(TagSet).where(TagSet.post_id == post.id).order_by(TagSet.created_at.desc()))
        val, reach = _value(metric, _snapshot(session, post), post)
        tags = (ts.tags if ts else None) or {}
        row = {
            **_row(post, "id", "caption", "permalink", "thumbnail_url", "published_at", "is_trial"),
            "ours": post.variant_id is not None,
            "value": val,
            "reach": reach,
            "watched": bool(ts and ts.source == "video"),
            "summary": tags.get("summary"),
            "intent": tags.get("intent"),
            "objective": tags.get("objective"),
            "tags": {k: tags.get(k) for k in ("hook_type", "hook_text", "format", "topic", "audience_cue", "feeling")}
            if tags
            else None,
            "comment_themes": said.get(str(post.id), []),
            "plan": None,
        }
        if post.variant_id:  # one of our test versions: record what it was made to find out
            variant = session.get(Variant, post.variant_id)
            test = session.get(Test, variant.test_id) if variant else None
            concept = session.get(Concept, test.concept_id) if test else None
            hyp = session.get(AudienceHypothesis, concept.hypothesis_id) if concept and concept.hypothesis_id else None
            if concept:
                row["plan"] = {
                    "concept": concept.idea,
                    "audience": hyp.label if hyp else None,
                    "goal": creator.goal.value,
                    "measured_by": test.lead_metric.value,
                    "hook": (variant.recipe or {}).get("hook_text"),
                    "round": test.round_number,
                    "test_id": str(test.id),
                }
        out.append(row)
    usual = [r["value"] for r in out if r["value"] is not None and not r["ours"]]
    return {"lead_metric": metric.value, "usual": statistics.median(usual) if usual else None, "reels": out}


# --- Concepts, briefs, clips -----------------------------------------------------------------


@router.post("/concepts", status_code=201)
def create_concept(
    body: ConceptIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    c = Concept(creator_id=creator.id, idea=body.idea, hypothesis_id=body.hypothesis_id)
    session.add(c)
    session.commit()
    return _row(c, "id", "idea", "status")


@router.get("/concepts")
def list_concepts(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    rows = session.scalars(select(Concept).where(Concept.creator_id == creator.id).order_by(Concept.created_at))
    out = []
    for c in rows:
        latest = session.scalar(select(Test).where(Test.concept_id == c.id).order_by(Test.created_at.desc()))
        out.append({**_row(c, "id", "idea", "status"), "test_status": latest.status.value if latest else None})
    return out


IDEA_STAGES = ("needs_filming", "ready_to_post", "testing", "finished")


def _idea_stage(session: Session, c: Concept, now: datetime) -> dict:
    """Where one idea has got to, in the creator's words, and the screen that moves it on."""
    test = session.scalar(select(Test).where(Test.concept_id == c.id).order_by(Test.created_at.desc()))
    brief = session.scalar(select(Brief).where(Brief.concept_id == c.id).order_by(Brief.created_at.desc()))
    if test is None or (brief and brief.created_at > test.created_at):
        if brief is None:
            return {"stage": "needs_filming", "note": "Get a filming brief", "to": f"/concepts/{c.id}"}
        return {"stage": "needs_filming", "note": "Brief ready", "to": f"/briefs/{brief.id}"}
    to = f"/tests/{test.id}"
    n = session.scalar(select(func.count()).select_from(Variant).where(Variant.test_id == test.id)) or 0
    if test.status is TestStatus.BUILDING:
        return {"stage": "ready_to_post", "note": f"{n} versions waiting for your OK", "to": to}
    if test.status is TestStatus.PAUSED:
        return {"stage": "testing", "note": "Paused. It needs you", "to": to}
    if test.status is TestStatus.READ:
        verdict = session.scalar(
            select(Verdict)
            .where(Verdict.test_id == test.id, Verdict.released_at.is_not(None))
            .order_by(Verdict.released_at.desc())
        )
        if verdict is None:
            return {"stage": "testing", "note": "Results being checked", "to": to}
        note = {"winner": "Winner found", "keep_testing": "No clear winner yet", "pivot": "Time to try something new"}
        return {"stage": "finished", "note": note[verdict.call.value], "to": to}
    posts = list(session.scalars(select(Post.published_at).join(Variant).where(Variant.test_id == test.id)))
    if not posts:
        nxt = session.scalar(
            select(func.min(PublishAttempt.scheduled_for)).join(Variant).where(Variant.test_id == test.id)
        )
        when = f"First one posts {nxt:%a %-d %b}" if nxt else "Scheduled"
        return {"stage": "testing", "note": f"{when} · {n} trial reels", "to": to}
    day = (now - min(posts)).days + 1
    live = f"{len(posts)} of {n} trial reels live" if len(posts) < n else f"{n} trial reels live"
    return {"stage": "testing", "note": f"Day {day} · {live}", "to": to}


@router.get("/me/ideas")
def my_ideas(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Every idea, grouped by how far it has got."""
    now = datetime.now(UTC)
    rows = session.scalars(select(Concept).where(Concept.creator_id == creator.id).order_by(Concept.created_at.desc()))
    return [{**_row(c, "id", "idea", "status"), **_idea_stage(session, c, now)} for c in rows]


def _clip_out(clip: Clip) -> dict:
    probe = clip.probe or {}
    looks = None
    if clip.status is ClipStatus.READY and clip.duration_s:
        sound = "sound on" if probe.get("has_audio") else "no sound"
        looks = f"Upright, {clip.duration_s:.0f} seconds, {sound}."
    return {
        **_row(clip, "id", "status", "reject_reason", "duration_s"),
        "looks": looks,
        "notes": probe.get("notes", []) if clip.status is ClipStatus.READY else [],
    }


def _one_thing(session: Session, creator: Creator, now: datetime) -> dict:
    """The single most useful thing to do this week, picked from where the creator's ideas have got to."""
    rows = list(
        session.scalars(select(Concept).where(Concept.creator_id == creator.id).order_by(Concept.created_at.desc()))
    )
    ideas = [(c, _idea_stage(session, c, now)) for c in rows]

    def first(test):
        return next(((c, s) for c, s in ideas if test(c, s)), None)

    if hit := first(lambda c, s: s["note"].startswith("Paused")):
        return {
            "title": "Get your test moving again",
            "body": f"“{hit[0].idea}” is paused and needs you.",
            "button": "Open the test",
            "to": hit[1]["to"],
        }
    for c, s in ideas:
        if s["stage"] != "finished" or s["note"] != "Winner found":
            continue
        test = session.scalar(select(Test).where(Test.concept_id == c.id).order_by(Test.created_at.desc()))
        if test and publisher.winner_variant(session, test) and publisher.winner_attempt(session, test) is None:
            return {
                "title": "Post your winner",
                "body": f"“{c.idea}” has a winning version. Show it to your followers.",
                "button": "See the winner",
                "to": s["to"],
            }
    if hit := first(lambda c, s: s["stage"] == "ready_to_post"):
        return {
            "title": "Check your versions and schedule them",
            "body": f"“{hit[0].idea}” is cut and waiting for your OK.",
            "button": "Check the versions",
            "to": hit[1]["to"],
        }
    if hit := first(lambda c, s: s["stage"] == "needs_filming" and s["note"] == "Brief ready"):
        return {
            "title": "Film one clip",
            "body": f"Your brief for “{hit[0].idea}” is ready. One take is enough.",
            "button": "Open the brief",
            "to": hit[1]["to"],
        }
    if hit := first(lambda c, s: s["stage"] == "needs_filming"):
        return {
            "title": "Get your filming brief",
            "body": f"Start with “{hit[0].idea}”. It takes a minute.",
            "button": "Get the brief",
            "to": hit[1]["to"],
        }
    if hit := first(lambda c, s: s["stage"] == "testing"):
        return {
            "title": "Line up your next idea",
            "body": f"“{hit[0].idea}” is running ({hit[1]['note'].lower()}). "
            "Have the next one ready for when it finishes.",
            "button": "See your ideas",
            "to": "/ideas",
        }
    return {
        "title": "Pick one idea to test",
        "body": "One idea a week is the habit that grows an account.",
        "button": "See your ideas",
        "to": "/ideas",
    }


@router.get("/me/week")
def my_week(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """This week's one thing, the follower goal, and how many weeks in a row a test has gone out."""
    now = datetime.now(UTC)
    accts = list(
        session.scalars(
            select(IgAccount).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
        )
    )
    ids = [a.id for a in accts]
    followers = sum(a.followers_count or 0 for a in accts)
    week = session.scalar(
        select(func.sum(FollowerDay.gained)).where(
            FollowerDay.ig_account_id.in_(ids), FollowerDay.day > (now - timedelta(days=7)).date()
        )
    )
    target = creator.follower_goal or next((m for m in moments.MILESTONES if m > followers), None)
    goal = None
    if target:
        to_go = max(target - followers, 0)
        goal = {
            "target": target,
            "now": followers,
            "to_go": to_go,
            "gained_week": week,
            "chosen": creator.follower_goal is not None,
            "weeks_left": None if not week or week <= 0 or to_go == 0 else -(-to_go // week),
        }
    posted = session.scalars(
        select(Post.published_at).where(Post.ig_account_id.in_(ids), Post.variant_id.is_not(None))
    ).all()
    weeks = {(now.date() - p.date()).days // 7 for p in posted}
    streak, i = 0, 0 if 0 in weeks else 1  # this week not posted yet does not break the run
    while i in weeks:
        streak, i = streak + 1, i + 1
    return {"one_thing": _one_thing(session, creator, now), "goal": goal, "weeks_running": streak}


@router.get("/concepts/{concept_id}")
def get_concept(
    concept_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    c = _owned(session, Concept, concept_id, creator)
    briefs = session.scalars(select(Brief).where(Brief.concept_id == c.id).order_by(Brief.created_at))
    tests = session.scalars(select(Test).where(Test.concept_id == c.id).order_by(Test.created_at))
    return {
        **_row(c, "id", "idea", "status"),
        "has_plan": bool(c.plan),
        "briefs": [_row(b, "id", "format", "created_at") for b in briefs],
        "tests": [_row(t, "id", "brief_id", "round_number", "status") for t in tests],
    }


def _brief_out(session: Session, brief: Brief) -> dict:
    out = _row(brief, "id", "concept_id", "format", "mode", "hooks")
    out["slots"] = []
    for s in brief.slots:
        clip = session.scalar(select(Clip).where(Clip.slot_id == s.id).order_by(Clip.created_at.desc()))
        out["slots"].append(
            {
                **_row(s, "id", "kind", "position", "instruction"),
                "clip": None if clip is None else _clip_out(clip),
            }
        )
    return out


@router.post("/concepts/{concept_id}/briefs", status_code=201)
def create_brief(
    concept_id: uuid.UUID,
    body: BriefIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    concept = _owned(session, Concept, concept_id, creator)
    brief = builder.create_brief(session, concept, body.format, get_model_client())
    session.commit()
    session.refresh(brief)
    return _brief_out(session, brief)


@router.get("/briefs/{brief_id}")
def get_brief(
    brief_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    return _brief_out(session, _owned(session, Brief, brief_id, creator))


@router.post("/slots/{slot_id}/clips", status_code=201)
def start_clip_upload(
    slot_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    slot = _owned(session, Slot, slot_id, creator)
    key = f"clips/{creator.id}/{slot.id}/{uuid.uuid4()}.mp4"
    clip = Clip(slot_id=slot.id, storage_path=key)
    session.add(clip)
    session.commit()
    return {"clip_id": str(clip.id), "upload_url": get_storage().upload_url(key, UPLOAD_LINK_TTL_S)}


def _local_storage() -> LocalStorage:
    storage = get_storage()
    if not isinstance(storage, LocalStorage):
        raise HTTPException(404)  # hosted, the phone talks to Cloud Storage directly
    return storage


_CONTENT_RANGE = re.compile(r"^bytes (?:(\d+)-(\d+)|\*)/(\d+)$")


def _resume_response(received: int) -> Response:
    """308 with the bytes held so far, as Cloud Storage answers an unfinished resumable upload."""
    headers = {"Range": f"bytes=0-{received - 1}"} if received else {}
    return Response(status_code=308, headers=headers)


@router.put("/media/upload/{key:path}")
async def upload_media(key: str, exp: int, sig: str, request: Request):
    """Dev stand-in for a Cloud Storage resumable upload URL, speaking the same protocol.

    The phone sends the file in chunks with Content-Range. After a dropped connection it asks
    how much arrived ("bytes */total") and carries on from there, so a clip never restarts.
    """
    storage = _local_storage()
    if not storage.verify(key, exp, sig):
        raise HTTPException(403, "Upload link expired.")
    path = storage.path_for(key)
    part = path.with_name(path.name + ".part")
    header = request.headers.get("content-range")

    if header is None:  # one-shot upload
        with part.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        part.replace(path)
        return Response(status_code=204)

    m = _CONTENT_RANGE.match(header.strip())
    if not m:
        raise HTTPException(400, "Bad Content-Range.")
    total = int(m.group(3))
    if total > MAX_CLIP_BYTES:
        raise HTTPException(413, "That clip is too large.")
    if path.exists():
        return Response(status_code=204)  # already complete
    received = part.stat().st_size if part.exists() else 0
    if m.group(1) is None:  # status query
        return _resume_response(received)
    start = int(m.group(1))
    if start != received:  # out of step: tell the client where to resume
        return _resume_response(received)
    with part.open("ab") as f:
        async for chunk in request.stream():
            f.write(chunk)
    received = part.stat().st_size
    if received > total:
        part.unlink()
        raise HTTPException(400, "Upload did not match its stated size; start again.")
    if received == total:
        part.replace(path)
        return Response(status_code=204)
    return _resume_response(received)


@router.get("/media/file/{key:path}")
def media_file(key: str, exp: int, sig: str):
    storage = _local_storage()
    if not storage.verify(key, exp, sig):
        raise HTTPException(403, "Link expired.")
    return FileResponse(storage.path_for(key), media_type="video/mp4")


@router.post("/clips/{clip_id}/complete")
def complete_clip(
    clip_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    clip = _owned(session, Clip, clip_id, creator)
    storage = get_storage()
    size = storage.size(clip.storage_path)
    if size is None:
        raise HTTPException(400, "Upload not received.")
    if size > MAX_CLIP_BYTES:
        storage.delete(clip.storage_path)
        raise HTTPException(413, "That clip is too large.")
    try:
        p = render.probe(storage.source(clip.storage_path))
    except Exception:
        clip.status, clip.reject_reason = ClipStatus.REJECTED, "We couldn't read this video. Try filming it again."
    else:
        problems = render.clip_problems(p)
        clip.duration_s = p.duration_s
        clip.probe = {
            "width": p.width,
            "height": p.height,
            "fps": p.fps,
            "has_audio": p.has_audio,
            "notes": render.clip_notes(p),
        }
        clip.status = ClipStatus.REJECTED if problems else ClipStatus.READY
        clip.reject_reason = " ".join(problems) or None
    session.commit()
    return _clip_out(clip)


# --- Tests, variants, schedule -------------------------------------------------------------------


def _usual(session: Session, creator_id, metric) -> float | None:
    """The creator's usual result on their own posts, for comparing a test against."""
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator_id)))
    vals = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids), Post.variant_id.is_(None))):
        val, _ = _value(metric, _snapshot(session, post), post)
        if val is not None:
            vals.append(val)
    return statistics.median(vals) if vals else None


def _test_out(session: Session, test: Test) -> dict:
    out = _row(test, "id", "concept_id", "brief_id", "lead_metric", "round_number", "status", "paused_reason")
    concept = session.get(Concept, test.concept_id)
    out["idea"] = concept.idea
    out["concept_status"] = concept.status.value
    out["variants"] = []
    verdict = session.scalar(
        select(Verdict)
        .where(Verdict.test_id == test.id, Verdict.released_at.is_not(None))
        .order_by(Verdict.released_at.desc())
    )
    out["verdict"] = verdict and {
        **_row(verdict, "id", "call", "confidence", "explanation"),
        "winner_variant_id": (verdict.evidence or {}).get("winner_variant_id"),
        "winner_hook": (verdict.evidence or {}).get("winner", {}).get("hook"),
        "next_step": (verdict.evidence or {}).get("next_step"),
    }
    out["text_style"] = None
    first = last = None
    for v in session.scalars(
        select(Variant).where(Variant.test_id == test.id).order_by(Variant.created_at, Variant.id)
    ):
        out["text_style"] = out["text_style"] or v.recipe.get("text_style", "classic")
        attempt = session.scalar(
            select(PublishAttempt)
            .where(PublishAttempt.variant_id == v.id, PublishAttempt.purpose == "test")
            .order_by(PublishAttempt.scheduled_for.desc())
        )
        post = session.scalar(select(Post).where(Post.variant_id == v.id).order_by(Post.published_at))
        result = None
        if post is not None:
            first = min(first or post.published_at, post.published_at)
            last = max(last or post.published_at, post.published_at)
            snap = _snapshot(session, post, (SnapshotAge.H72, SnapshotAge.D7, SnapshotAge.H24))
            val, reach = _value(test.lead_metric, snap, post)
            watched = None
            if snap and snap.avg_watch_time_ms and post.duration_s:
                watched = min(1.0, snap.avg_watch_time_ms / 1000 / post.duration_s)
            result = {
                "post_id": str(post.id),
                "permalink": post.permalink,
                "value": val,
                "reach": reach if snap else None,
                "shares": snap.shares if snap else None,
                "saves": snap.saves if snap else None,
                "watched": watched,
                "read_at": snap.age.value if snap else None,
            }
        out["variants"].append(
            {
                **_row(v, "id", "kind", "recipe", "render_path", "approved_at"),
                "preview_url": get_storage().public_url(v.render_path) if v.render_path else None,
                "publish": None if attempt is None else _row(attempt, "scheduled_for", "status", "as_trial", "error"),
                "result": result,
            }
        )
    out["usual"] = _usual(session, concept.creator_id, test.lead_metric) if first else None
    # New followers on the days the versions were out. Instagram does not say which reel brought them.
    out["followers_gained"] = None
    if first:
        acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == concept.creator_id)))
        gains = list(
            session.scalars(
                select(FollowerDay.gained).where(
                    FollowerDay.ig_account_id.in_(acct_ids),
                    FollowerDay.day >= first.date(),
                    FollowerDay.day <= (last + timedelta(days=3)).date(),
                    FollowerDay.gained.is_not(None),
                )
            )
        )
        out["followers_gained"] = sum(gains) if gains else None
    out["learned"] = [
        e.finding
        for e in session.scalars(select(PlaybookEntry).where(PlaybookEntry.creator_id == concept.creator_id))
        if str(test.id) in [str(t) for t in (e.supporting_test_ids or [])]
    ]
    win = publisher.winner_attempt(session, test)
    win_post = session.get(Post, win.post_id) if win and win.post_id else None
    out["winner_post"] = win and {
        "status": win.status.value,
        "error": win.error,
        "permalink": win_post and win_post.permalink,
    }
    return out


@router.post("/briefs/{brief_id}/tests", status_code=201)
def create_test(
    brief_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    brief = _owned(session, Brief, brief_id, creator)
    test = builder.start_test(session, brief)
    try:
        variants = builder.build_variants(session, test, get_model_client())
    except builder.BuildError as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    session.commit()
    for v in variants:
        jobs.defer("render_variant", variant_id=str(v.id))
    return _test_out(session, test)


@router.get("/tests/{test_id}")
def get_test(test_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    return _test_out(session, _owned(session, Test, test_id, creator))


@router.post("/variants/{variant_id}/approve")
def approve(
    variant_id: uuid.UUID,
    body: ApproveIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    v = _owned(session, Variant, variant_id, creator)
    needs_render = body.hook_text is not None and body.hook_text != v.recipe.get("hook_text")
    builder.approve_variant(session, v, caption=body.caption, hook_text=body.hook_text)
    session.commit()
    if needs_render:
        jobs.defer("render_variant", variant_id=str(v.id))
    return _row(v, "id", "approved_at", "recipe")


@router.patch("/variants/{variant_id}")
def edit_variant(
    variant_id: uuid.UUID,
    body: ApproveIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    """Change a variant's wording before approving it. A new hook is rendered again."""
    v = _owned(session, Variant, variant_id, creator)
    test = session.get(Test, v.test_id)
    if test.status.value != "building":
        raise HTTPException(400, "This test is already scheduled.")
    needs_render = body.hook_text is not None and body.hook_text.strip() != v.recipe.get("hook_text")
    if body.hook_text is not None and not body.hook_text.strip():
        raise HTTPException(400, "The hook can't be empty.")
    builder.approve_variant(
        session, v, caption=body.caption, hook_text=body.hook_text.strip() if body.hook_text is not None else None
    )
    v.approved_at = None
    session.commit()
    if needs_render:
        jobs.defer("render_variant", variant_id=str(v.id))
    return _test_out(session, test)


def _voice(session: Session, creator: Creator, kind: str) -> dict:
    """What we know about how this creator writes: their own note, wording they chose, and past captions."""
    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator.id).scalar_subquery()
    captions = [
        c
        for c in session.scalars(
            select(Post.caption)
            .where(Post.ig_account_id.in_(acct_ids), Post.variant_id.is_(None))
            .order_by(Post.published_at.desc())
            .limit(10)
        )
        if c and c.strip()
    ]
    concept_ids = select(Concept.id).where(Concept.creator_id == creator.id).scalar_subquery()
    test_ids = select(Test.id).where(Test.concept_id.in_(concept_ids)).scalar_subquery()
    key = "hook_text" if kind == "hook" else "caption"
    chosen = []
    for v in session.scalars(
        select(Variant)
        .where(Variant.test_id.in_(test_ids), Variant.approved_at.is_not(None))
        .order_by(Variant.approved_at.desc())
        .limit(12)
    ):
        text = (v.recipe or {}).get(key)
        if text and text not in chosen:
            chosen.append(text)
    about = creator.onboarding or {}
    return {"note": about.get("voice"), "viewer": about.get("viewer"), "chosen": chosen[:8], "captions": captions}


@router.post("/variants/{variant_id}/options")
def more_options(
    variant_id: uuid.UUID,
    body: OptionsIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    """Several other ways to word a version's opening line or caption, in the creator's own voice.

    Nothing is changed here: the creator picks one, edits it if they like, and saves."""
    v = _owned(session, Variant, variant_id, creator)
    test = session.get(Test, v.test_id)
    concept = session.get(Concept, test.concept_id)
    key = "hook_text" if body.kind == "hook" else "caption"
    current = body.current if body.current is not None else (v.recipe or {}).get(key, "")
    try:
        options, _ = logged_call(
            session,
            get_model_client(),
            "more_options",
            {"variant_id": str(v.id), "kind": body.kind, "nudge": body.nudge},
            "more_options",
            creator_id=creator.id,
            test_id=test.id,
            kind=body.kind,
            concept=concept.idea,
            current=current,
            voice=_voice(session, creator, body.kind),
            nudge=body.nudge,
            n=4,
        )
    except Exception as exc:
        session.rollback()
        raise HTTPException(502, "We couldn't write more options just now. Try again in a moment.") from exc
    session.commit()
    return {"kind": body.kind, "options": options}


@router.post("/tests/{test_id}/approve-all")
def approve_all(
    test_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    test = _owned(session, Test, test_id, creator)
    builder.approve_all(session, test)
    session.commit()
    return _test_out(session, test)


@router.post("/tests/{test_id}/text-style")
def set_text_style(
    test_id: uuid.UUID,
    body: TextStyleIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    test = _owned(session, Test, test_id, creator)
    try:
        changed = builder.set_text_style(session, test, body.style)
    except builder.BuildError as exc:
        raise HTTPException(400, str(exc)) from exc
    for v in changed:
        v.approved_at = None  # the creator has not seen the new look yet
    session.commit()
    for v in changed:
        jobs.defer("render_variant", variant_id=str(v.id))
    return _test_out(session, test)


@router.post("/tests/{test_id}/schedule")
def schedule(
    test_id: uuid.UUID,
    body: ScheduleIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    test = _owned(session, Test, test_id, creator)
    try:
        publisher.schedule_test(session, test, body.start, body.time, per_day=body.per_day)
    except publisher.ScheduleError as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    session.commit()
    return _test_out(session, test)


@router.post("/tests/{test_id}/resume")
def resume(
    test_id: uuid.UUID,
    body: ResumeIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    test = _owned(session, Test, test_id, creator)
    try:
        n = publisher.resume_test(session, test, body.as_ordinary_reels)
    except publisher.ScheduleError as exc:
        raise HTTPException(400, str(exc)) from exc
    session.commit()
    return {"rescheduled": n, "status": test.status.value}


@router.delete("/variants/{variant_id}")
def drop_variant(
    variant_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    """Leave a version out of the test before it is posted. A test needs at least two."""
    v = _owned(session, Variant, variant_id, creator)
    test = session.get(Test, v.test_id)
    if test.status.value != "building":
        raise HTTPException(400, "This test is already scheduled.")
    left = session.scalar(select(func.count()).select_from(Variant).where(Variant.test_id == test.id))
    if left <= 2:
        raise HTTPException(400, "A test needs at least two versions.")
    session.delete(v)
    session.commit()
    return _test_out(session, test)


@router.post("/tests/{test_id}/post-winner")
def post_winner(
    test_id: uuid.UUID,
    variant_id: uuid.UUID | None = None,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    """Post the winning version as an ordinary reel, so the creator's followers see it."""
    test = _owned(session, Test, test_id, creator)
    try:
        publisher.post_winner(session, test, variant_id=variant_id)
    except publisher.ScheduleError as exc:
        session.rollback()
        raise HTTPException(400, str(exc)) from exc
    session.commit()
    return _test_out(session, test)


@router.post("/posts/{post_id}/graduated")
def mark_graduated(
    post_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    """The API does not report graduation, so the creator tells us when they share a trial."""
    post = session.get(Post, post_id)
    acct = post and session.get(IgAccount, post.ig_account_id)
    if acct is None or acct.creator_id != creator.id:
        raise HTTPException(404)
    post.graduated_at = post.graduated_at or datetime.now(UTC)
    session.commit()
    return {"graduated_at": post.graduated_at}


# --- Verdicts and alerts --------------------------------------------------------------------------


@router.get("/me/verdicts")
def my_verdicts(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    rows = session.scalars(
        select(Verdict)
        .join(Test)
        .join(Concept)
        .where(Concept.creator_id == creator.id, Verdict.released_at.is_not(None))
        .order_by(Verdict.created_at.desc())
    )
    return [_row(v, "id", "test_id", "call", "confidence", "explanation", "released_at") for v in rows]


@router.get("/me/alerts")
def my_alerts(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    rows = session.scalars(
        select(Alert)
        .where(Alert.creator_id == creator.id, Alert.resolved_at.is_(None), Alert.kind != moments.KIND)
        .order_by(Alert.created_at.desc())
    )
    return [_row(a, "id", "kind", "message", "context", "created_at") for a in rows]


@router.get("/me/wins")
def my_wins(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Good news not yet dismissed: a reel taking off, a jump in followers, a milestone."""
    rows = session.scalars(
        select(Alert)
        .where(Alert.creator_id == creator.id, Alert.kind == moments.KIND, Alert.resolved_at.is_(None))
        .order_by(Alert.created_at.desc())
        .limit(3)
    )
    return [
        {"id": a.id, "title": a.context.get("title"), "body": a.message, "path": a.context.get("path", "/")}
        for a in rows
    ]


@router.post("/alerts/{alert_id}/resolve", status_code=204)
def resolve_alert(
    alert_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    a = session.get(Alert, alert_id)
    if a is None or a.creator_id != creator.id:
        raise HTTPException(404)
    a.resolved_at = datetime.now(UTC)
    session.commit()
    return Response(status_code=204)


# --- Review console (team only) ------------------------------------------------------------------


@router.post("/review/tests/{test_id}/verdict", status_code=201)
def review_compute(test_id: uuid.UUID, _: str = Depends(require_reviewer), session: Session = Depends(get_session)):
    test = session.get(Test, test_id)
    if test is None:
        raise HTTPException(404)
    v = verdicts.compute_verdict(session, test, get_model_client())
    session.commit()
    return _row(v, "id", "call", "confidence", "evidence", "explanation")


@router.get("/review/verdicts")
def review_pending(_: str = Depends(require_reviewer), session: Session = Depends(get_session)):
    rows = session.scalars(select(Verdict).where(Verdict.released_at.is_(None)).order_by(Verdict.created_at))
    return [_row(v, "id", "test_id", "call", "confidence", "evidence", "explanation") for v in rows]


@router.post("/review/verdicts/{verdict_id}/release")
def review_release(
    verdict_id: uuid.UUID,
    body: ReleaseIn,
    who: str = Depends(require_reviewer),
    session: Session = Depends(get_session),
):
    v = session.get(Verdict, verdict_id)
    if v is None:
        raise HTTPException(404)
    reviewer = body.reviewer if who == "admin-token" else who
    verdicts.release_verdict(session, v, reviewer, body.explanation)
    session.commit()
    return _row(v, "id", "call", "released_at", "reviewed_by")


@router.get("/review/creators/{creator_id}/backtest")
def review_backtest(creator_id: uuid.UUID, _: str = Depends(require_reviewer), session: Session = Depends(get_session)):
    """Replay the verdict rules over a creator's history, and sweep the thresholds."""
    creator = session.get(Creator, creator_id)
    if creator is None:
        raise HTTPException(404)
    return backtest.report(session, creator)


@router.get("/review/creators")
def review_creators(_: str = Depends(require_reviewer), session: Session = Depends(get_session)):
    """Everyone on the pilot, with whether they have signed in far enough to connect Instagram."""
    out = []
    for c in session.scalars(select(Creator).order_by(Creator.created_at)):
        acct = session.scalar(
            select(IgAccount).where(IgAccount.creator_id == c.id, IgAccount.disconnected_at.is_(None))
        )
        out.append(
            {
                **_row(c, "id", "email", "display_name", "goal", "created_at"),
                "onboarded": bool((c.onboarding or {}).get("viewer")),
                "instagram": acct and acct.username,
            }
        )
    return out


@router.post("/review/invites", status_code=201)
def review_invite(body: InviteIn, _: str = Depends(require_reviewer), session: Session = Depends(get_session)):
    """Put an email on the pilot list. With CTP_SIGNUP=invite, only these people can sign in."""
    email = body.email.lower()
    creator = session.scalar(select(Creator).where(Creator.email == email))
    if creator is None:
        creator = Creator(email=email, display_name=body.display_name)
        session.add(creator)
        session.commit()
    return {"id": str(creator.id), "email": email}
