"""HTTP API for the phone web app and the review console.

Auth is a placeholder: in dev the creator is identified by the X-Creator-Id header. Meta's
Unified Login doubles as app sign-in later, with a session cookie replacing the header.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
import statistics
import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.domain import render
from app.domain.verdict import LEAD_METRIC_FOR_GOAL, boost_candidates, build_baseline
from app.integrations.crypto import get_cipher
from app.integrations.instagram import get_instagram_client
from app.integrations.model_client import get_model_client, logged_call
from app.integrations.storage import get_storage
from app.models import (
    Alert,
    AudienceHypothesis,
    Brief,
    BriefFormat,
    Clip,
    ClipStatus,
    Concept,
    Creator,
    Goal,
    HypothesisSource,
    HypothesisStatus,
    IgAccount,
    PlaybookEntry,
    Post,
    PublishAttempt,
    Series,
    SeriesStatus,
    Slot,
    Test,
    Variant,
    Verdict,
)
from app.services import accounts, audience, backtest, builder, coach, publisher, verdicts
from app.services import series as series_svc
from app.services.verdicts import _snapshot, _value
from app.worker import jobs

router = APIRouter()

MAX_CLIP_BYTES = 2 * 1024**3
UPLOAD_LINK_TTL_S = 6 * 3600


# --- Dependencies -----------------------------------------------------------------------


def current_creator(
    x_creator_id: str | None = Header(default=None), session: Session = Depends(get_session)
) -> Creator:
    if not x_creator_id:
        raise HTTPException(401, "Sign in first.")
    try:
        creator = session.get(Creator, uuid.UUID(x_creator_id))
    except ValueError:
        creator = None
    if creator is None:
        raise HTTPException(401, "Unknown creator.")
    return creator


def require_reviewer(x_admin_token: str | None = Header(default=None)) -> str:
    expected = get_settings().admin_token
    if not expected or not x_admin_token or not secrets.compare_digest(expected, x_admin_token):
        raise HTTPException(403, "Reviewer access only.")
    return "reviewer"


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


class OnboardingIn(BaseModel):
    viewer: str = Field(min_length=2, description="The one viewer the content is for")
    feeling: str = Field(min_length=2, description="What she feels but hasn't said")
    when: str | None = None
    stops_to_watch: str | None = None
    goal: Goal | None = None


class HypothesesIn(BaseModel):
    labels: list[str] = Field(min_length=1, max_length=3)


class ConceptIn(BaseModel):
    idea: str = Field(min_length=2)
    hypothesis_id: uuid.UUID | None = None
    series_id: uuid.UUID | None = None  # empty: the creator's current series


class BriefIn(BaseModel):
    format: BriefFormat = BriefFormat.LIGHT


class BriefEditIn(BaseModel):
    hooks: list[str] = Field(min_length=2, max_length=8)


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
    if get_settings().env == "prod":
        raise HTTPException(404)  # real sign-up goes through Meta login
    c = Creator(email=body.email, display_name=body.display_name, goal=body.goal)
    session.add(c)
    session.commit()
    return {"id": str(c.id)}


@router.get("/me")
def me(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    acct = session.scalar(
        select(IgAccount).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
    )
    return {
        **_row(creator, "id", "display_name", "goal", "onboarding"),
        "instagram": None if acct is None else _row(acct, "username", "followers_count", "trial_eligible"),
        "trial_min_followers": get_settings().trial_min_followers,
    }


@router.delete("/me", status_code=204)
def delete_me(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    accounts.disconnect_and_delete(session, creator)
    session.commit()
    return Response(status_code=204)


@router.put("/me/onboarding")
def onboarding(
    body: OnboardingIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    creator.onboarding = body.model_dump(mode="json", exclude_none=True)
    if body.goal:
        creator.goal = body.goal
    suggestions, _ = logged_call(
        session,
        get_model_client(),
        "audience_expand",
        {"creator_id": str(creator.id)},
        "expand_audience",
        creator_id=creator.id,
        viewer=body.viewer,
        feeling=body.feeling,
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
    session.flush()
    # Finishing setup starts a series when there is none: aimed at the audience if only one was
    # picked, otherwise testing them all to find out who responds.
    if not series_svc.active_series(session, creator.id):
        series_svc.create_series(session, creator, hypothesis_id=rows[0].id if len(rows) == 1 else None)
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
    found = audience.detect_audiences(session, creator, get_model_client())
    session.commit()
    return {"updated": len(found)}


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
    """Every series' learnings, strongest first, each with the series it came from."""
    names = {s.id: s.name for s in session.scalars(select(Series).where(Series.creator_id == creator.id))}
    rows = session.scalars(
        select(PlaybookEntry).where(PlaybookEntry.creator_id == creator.id).order_by(PlaybookEntry.strength.desc())
    )
    return [
        {
            **_row(p, "id", "element_type", "label", "outcome", "finding", "strength"),
            "tests": len(p.supporting_test_ids),
            "series_id": str(p.series_id) if p.series_id else None,
            "series_name": names.get(p.series_id),
        }
        for p in rows
    ]


# --- Instagram connection -------------------------------------------------------------------

_pending_states: dict[str, uuid.UUID] = {}  # TODO: move to a signed cookie or table before multi-instance


@router.get("/auth/meta/login")
def meta_login(creator: Creator = Depends(current_creator)):
    state = secrets.token_urlsafe(24)
    _pending_states[state] = creator.id
    return {"url": get_instagram_client().login_url(state)}


@router.get("/auth/meta/fake-dialog")
def fake_dialog(state: str):
    if get_settings().instagram_mode != "fake":
        raise HTTPException(404)
    return RedirectResponse(f"/auth/meta/callback?state={state}&code=tester")


@router.get("/auth/meta/callback")
def meta_callback(
    state: str, code: str | None = None, error: str | None = None, session: Session = Depends(get_session)
):
    creator_id = _pending_states.pop(state, None)
    if creator_id is None:
        raise HTTPException(400, "Login expired; try again.")
    if error or not code:
        return RedirectResponse("/?connect=cancelled")
    creator = session.get(Creator, creator_id)
    try:
        acct = accounts.connect_account(session, creator, code, get_instagram_client(), get_cipher())
    except accounts.AccountUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    session.commit()
    jobs.defer("ingest_account", account_id=str(acct.id))
    return RedirectResponse("/?connect=ok")


@router.get("/me/audit")
def audit(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """A first read of the back catalogue: what has shown signal so far."""
    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    rows = []
    # The audit covers what the creator posted on their own, not this product's test variants.
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids), Post.variant_id.is_(None))):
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
    }


# --- Concepts, briefs, clips -----------------------------------------------------------------


@router.post("/concepts", status_code=201)
def create_concept(
    body: ConceptIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    try:
        series = series_svc.series_for_new_idea(session, creator, body.series_id)
    except series_svc.SeriesError as exc:
        raise HTTPException(409, str(exc)) from exc
    c = Concept(
        creator_id=creator.id,
        series=series,
        idea=" ".join(body.idea.split()),
        hypothesis_id=body.hypothesis_id or series.hypothesis_id,
    )
    session.add(c)
    session.commit()
    return {**_row(c, "id", "idea", "status"), "series_id": str(c.series_id)}


@router.get("/concepts")
def list_concepts(
    series_id: uuid.UUID | None = None,
    archived: bool = False,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    """Ideas in active series (or in one series), newest first. Archived ideas only on request."""
    q = (
        select(Concept)
        .join(Series)
        .where(
            Concept.creator_id == creator.id,
            Concept.archived_at.is_not(None) if archived else Concept.archived_at.is_(None),
        )
        .order_by(Concept.created_at.desc())
    )
    q = q.where(Concept.series_id == series_id) if series_id else q.where(Series.status != SeriesStatus.WRAPPED)
    return [
        {**_row(c, "id", "idea", "status"), "series_id": str(c.series_id), **coach.concept_stage(session, c)}
        for c in session.scalars(q)
    ]


@router.get("/concepts/{concept_id}")
def get_concept(
    concept_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    c = _owned(session, Concept, concept_id, creator)
    briefs = session.scalars(select(Brief).where(Brief.concept_id == c.id).order_by(Brief.created_at))
    tests = session.scalars(select(Test).where(Test.concept_id == c.id).order_by(Test.created_at))
    test_rows = []
    for t in tests:
        verdict = coach._released(session, t)
        test_rows.append(
            {
                **_row(t, "id", "brief_id", "round_number", "status"),
                "call": verdict.call.value if verdict else None,
                "results_due": coach.test_timeline(session, t)["results_due"],
            }
        )
    tested = {r["brief_id"] for r in test_rows}
    started = series_svc.has_started(session, c)
    return {
        **_row(c, "id", "idea", "status"),
        "series_id": str(c.series_id),
        "series_name": c.series.name,
        "archived": c.archived_at is not None,
        # Once a round is scheduled the idea has results: it can be archived but not moved or deleted.
        "can_move": not started,
        "can_delete": not started,
        **coach.concept_stage(session, c),
        "briefs": [
            {**_row(b, "id", "format", "created_at"), "tested": str(b.id) in tested, **coach._slots_ready(session, b)}
            for b in briefs
        ],
        "tests": test_rows,
    }


def _brief_out(session: Session, brief: Brief) -> dict:
    out = _row(brief, "id", "concept_id", "format", "mode", "hooks")
    out["concept_idea"] = session.get(Concept, brief.concept_id).idea
    out["tested"] = session.scalar(select(Test.id).where(Test.brief_id == brief.id).limit(1)) is not None
    out.update(coach._slots_ready(session, brief))
    out["slots"] = []
    for s in brief.slots:
        clip = session.scalar(select(Clip).where(Clip.slot_id == s.id).order_by(Clip.created_at.desc()))
        out["slots"].append(
            {
                **_row(s, "id", "kind", "position", "instruction"),
                "clip": None if clip is None else _row(clip, "id", "status", "reject_reason"),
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


@router.patch("/briefs/{brief_id}")
def edit_brief(
    brief_id: uuid.UUID,
    body: BriefEditIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    """Let the creator change the hooks in their own words before they film."""
    brief = _owned(session, Brief, brief_id, creator)
    if session.scalar(select(Test.id).where(Test.brief_id == brief.id).limit(1)):
        raise HTTPException(400, "These hooks are already in a test. Change them on each version instead.")
    hooks, seen = [], set()
    for h in body.hooks:
        h = " ".join(h.split())
        if h and h.lower() not in seen:
            seen.add(h.lower())
            hooks.append(h[:80])
    if len(hooks) < 2:
        raise HTTPException(400, "Keep at least two different hooks, so there is something to compare.")
    brief.hooks = hooks
    session.commit()
    return _brief_out(session, brief)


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
    storage = get_storage()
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
    storage = get_storage()
    if not storage.verify(key, exp, sig):
        raise HTTPException(403, "Link expired.")
    return FileResponse(storage.path_for(key), media_type="video/mp4")


@router.post("/clips/{clip_id}/complete")
def complete_clip(
    clip_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    clip = _owned(session, Clip, clip_id, creator)
    path = get_storage().path_for(clip.storage_path)
    if not path.exists():
        raise HTTPException(400, "Upload not received.")
    try:
        p = render.probe(path)
    except Exception:
        clip.status, clip.reject_reason = ClipStatus.REJECTED, "We couldn't read this video. Try filming it again."
    else:
        problems = render.clip_problems(p)
        clip.duration_s = p.duration_s
        clip.probe = {"width": p.width, "height": p.height, "fps": p.fps, "has_audio": p.has_audio}
        clip.status = ClipStatus.REJECTED if problems else ClipStatus.READY
        clip.reject_reason = " ".join(problems) or None
    session.commit()
    return _row(clip, "id", "status", "reject_reason", "duration_s")


# --- Tests, variants, schedule -------------------------------------------------------------------


def _test_out(session: Session, test: Test) -> dict:
    out = _row(test, "id", "concept_id", "brief_id", "lead_metric", "round_number", "status", "paused_reason")
    out["concept_idea"] = session.get(Concept, test.concept_id).idea
    out["variants"] = []
    verdict = coach._released(session, test)
    out["verdict"] = verdict and coach.verdict_view(session, verdict)
    out["timeline"] = coach.test_timeline(session, test)
    out["pause"] = coach.pause_view(session, test)
    acct = session.scalar(
        select(IgAccount).where(
            IgAccount.creator_id == session.get(Concept, test.concept_id).creator_id,
            IgAccount.disconnected_at.is_(None),
        )
    )
    out["timezone"] = acct.timezone if acct else None  # the schedule is planned in the account's time zone
    out["text_style"] = None
    for v in session.scalars(
        select(Variant).where(Variant.test_id == test.id).order_by(Variant.created_at, Variant.id)
    ):
        out["text_style"] = out["text_style"] or v.recipe.get("text_style", "classic")
        attempt = session.scalar(
            select(PublishAttempt)
            .where(PublishAttempt.variant_id == v.id)
            .order_by(PublishAttempt.scheduled_for.desc())
        )
        out["variants"].append(
            {
                **_row(v, "id", "kind", "recipe", "render_path", "approved_at"),
                "preview_url": get_storage().public_url(v.render_path) if v.render_path else None,
                "publish": None if attempt is None else _row(attempt, "scheduled_for", "status", "as_trial", "error"),
            }
        )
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
    # The creator has made their choice, so the alert that asked for it is done.
    for alert in session.scalars(select(Alert).where(Alert.creator_id == creator.id, Alert.resolved_at.is_(None))):
        if alert.context.get("test_id") == str(test.id):
            alert.resolved_at = datetime.now(UTC)
    session.commit()
    return {"rescheduled": n, "status": test.status.value}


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
    return [coach.verdict_view(session, v) for v in rows]


@router.get("/me/next-step")
def my_next_step(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """The one thing to do now: film, approve, wait (and until when), read a verdict, or fix a pause."""
    return coach.next_step(session, creator)


@router.get("/me/alerts")
def my_alerts(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    rows = session.scalars(
        select(Alert)
        .where(Alert.creator_id == creator.id, Alert.resolved_at.is_(None))
        .order_by(Alert.created_at.desc())
    )
    out = []
    for a in rows:
        test = a.context.get("test_id") and session.get(Test, uuid.UUID(a.context["test_id"]))
        concept = test and session.get(Concept, test.concept_id)
        out.append(
            {**_row(a, "id", "kind", "message", "context", "created_at"), "concept_idea": concept and concept.idea}
        )
    return out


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
    verdict_id: uuid.UUID, body: ReleaseIn, _: str = Depends(require_reviewer), session: Session = Depends(get_session)
):
    v = session.get(Verdict, verdict_id)
    if v is None:
        raise HTTPException(404)
    verdicts.release_verdict(session, v, body.reviewer, body.explanation)
    session.commit()
    return _row(v, "id", "call", "released_at", "reviewed_by")


@router.get("/review/creators/{creator_id}/backtest")
def review_backtest(creator_id: uuid.UUID, _: str = Depends(require_reviewer), session: Session = Depends(get_session)):
    """Replay the verdict rules over a creator's history, and sweep the thresholds."""
    creator = session.get(Creator, creator_id)
    if creator is None:
        raise HTTPException(404)
    return backtest.report(session, creator)
