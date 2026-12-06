"""Turn the engine's state into what a creator needs to hear: where they are, what to do next,
and when something will happen.

Everything here reads; nothing writes. The phone app shows these views instead of raw status
codes and statistics, so the wording lives in one place and can be tested.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    Brief,
    BriefFormat,
    Clip,
    ClipStatus,
    Concept,
    ConceptStatus,
    Creator,
    IgAccount,
    LeadMetric,
    Post,
    PublishAttempt,
    PublishStatus,
    Series,
    SeriesStatus,
    Slot,
    SlotKind,
    Test,
    TestStatus,
    Variant,
    Verdict,
    VerdictCall,
)

# Results are read 72 hours after the last post goes out, then a person checks the verdict.
READ_AFTER = timedelta(hours=72)
REVIEW_ALLOWANCE = timedelta(hours=24)

# What the full brief needs before variants can be built (matches builder.build_variants).
FULL_REQUIRED = {SlotKind.OPENER: 2, SlotKind.CORE: 1, SlotKind.ENDING: 1}

METRIC_VERB = {
    LeadMetric.SHARES_PER_REACH: "shared",
    LeadMetric.SAVES_PER_REACH: "saved",
    LeadMetric.WATCH_SHARE: "watched through",
}


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


# --- Timing ---------------------------------------------------------------------------------------


def test_timeline(session: Session, test: Test) -> dict:
    """When posts go out and when the verdict should arrive."""
    attempts = list(
        session.scalars(
            select(PublishAttempt)
            .join(Variant)
            .where(Variant.test_id == test.id, PublishAttempt.status != PublishStatus.CANCELLED)
            .order_by(PublishAttempt.scheduled_for)
        )
    )
    if not attempts:
        return {"posts": [], "first_post_at": None, "last_post_at": None, "results_due": None}
    last = max(a.scheduled_for for a in attempts)
    return {
        "posts": [{"at": _iso(a.scheduled_for), "status": a.status.value} for a in attempts],
        "first_post_at": _iso(attempts[0].scheduled_for),
        "last_post_at": _iso(last),
        "results_due": _iso(last + READ_AFTER + REVIEW_ALLOWANCE),
    }


# --- Verdicts -------------------------------------------------------------------------------------


def _released(session: Session, test: Test) -> Verdict | None:
    return session.scalar(
        select(Verdict)
        .where(Verdict.test_id == test.id, Verdict.released_at.is_not(None))
        .order_by(Verdict.released_at.desc())
    )


def _rate_text(metric: LeadMetric, value: float | None) -> str | None:
    """A rate per viewer, in words a creator would use."""
    if value is None:
        return None
    if metric is LeadMetric.WATCH_SHARE:
        return f"{value * 100:.0f}% watched through"
    per100 = value * 100
    n = f"{per100:.1f}".rstrip("0").rstrip(".")
    return f"{METRIC_VERB[metric].capitalize()} by {n} in every 100 viewers"


def ranked_variants(session: Session, test: Test, verdict: Verdict | None) -> list[dict]:
    """Variants in result order, each with its hook and one plain number."""
    from app.services.verdicts import _snapshot, _value  # noqa: PLC0415 (avoid an import cycle)

    ev = verdict.evidence if verdict else {}
    min_reach = ev.get("min_reach", 300)
    winner_id = ev.get("winner_variant_id")
    rows = []
    for v in session.scalars(
        select(Variant).where(Variant.test_id == test.id).order_by(Variant.created_at, Variant.id)
    ):
        post = session.scalar(select(Post).where(Post.variant_id == v.id))
        value, reach = (None, 0)
        if post is not None:
            value, reach = _value(test.lead_metric, _snapshot(session, post), post)
        rows.append(
            {
                "variant_id": str(v.id),
                "hook": v.recipe.get("hook_text", ""),
                "value": value,
                "reach": reach,
                "result": _rate_text(test.lead_metric, value),
                "too_few_viewers": post is not None and (value is None or reach < min_reach),
                "winner": str(v.id) == winner_id,
            }
        )
    rows.sort(key=lambda r: (r["winner"], not r["too_few_viewers"], r["value"] or -1), reverse=True)
    return rows


def _times_more(best: float | None, others: list[float]) -> float | None:
    rest = [o for o in others if o is not None]
    if best is None or not rest:
        return None
    mid = statistics.median(rest)
    return best / mid if mid > 0 else None


def verdict_view(session: Session, verdict: Verdict) -> dict:
    """A verdict as a coach would say it: a headline, a short body, and one thing to do next."""
    test = session.get(Test, verdict.test_id)
    concept = session.get(Concept, test.concept_id)
    ev = verdict.evidence or {}
    metric = test.lead_metric
    verb = METRIC_VERB[metric]
    variants = ranked_variants(session, test, verdict)
    readable = [v for v in variants if not v["too_few_viewers"] and v["value"] is not None]
    pivot_round = 2
    try:
        from app.services.verdicts import get_thresholds  # noqa: PLC0415

        pivot_round = get_thresholds().pivot_after_round
    except Exception:  # noqa: BLE001 - wording falls back to the default
        pass

    call = verdict.call
    confidence = verdict.confidence.value
    lean = None
    if ev.get("fatigue"):
        headline = "This idea has run its course"
        body = (
            f"'{concept.idea}' worked for a while, and the latest rounds have faded. "
            "What it taught you is saved in your playbook. Time to look for the next idea."
        )
        action = {"kind": "new_concept", "label": "Start a new idea"}
    elif call is VerdictCall.WINNER:
        win = next((v for v in variants if v["winner"]), None)
        if win:
            k = _times_more(win["value"], [v["value"] for v in readable if not v["winner"]])
            how = f"{k:.1f}".rstrip("0").rstrip(".") + " times as often as" if k and k >= 1.2 else "more often than"
            headline = "You found a winner"
            body = f"“{win['hook']}” was {verb} {how} your other versions."
        else:
            plain = ", ".join(ev.get("winning_elements_plain") or []) or "one element"
            headline = "Something worked"
            body = f"No single version stood out, but {plain} did better than the rest."
        if confidence == "low":
            body += " It's an early read, so the next round double-checks it."
        body += " Next, keep what won and change one thing at a time."
        action = {"kind": "stretch", "label": "Film the next round"}
    elif call is VerdictCall.PIVOT:
        headline = "Time to try a new idea"
        body = (
            f"After {test.round_number} rounds, no version of '{concept.idea}' did better than your usual posts, "
            "whatever the hook. That points to the idea, not the hook. It's saved in your playbook, so you won't "
            "repeat it."
        )
        action = {"kind": "new_concept", "label": "Start a new idea"}
    elif "test_median" not in ev:  # the engine stopped early: too few versions reached enough people
        headline = "Not enough viewers yet"
        body = (
            f"Only {ev.get('n_read', len(readable))} of {ev.get('n_variants', len(variants))} versions reached "
            f"{ev.get('min_reach', 300)} people, which is too few to call. That's normal for smaller accounts, and "
            "it isn't a bad sign. Post the same versions again to get a clearer read."
        )
        action = {"kind": "rerun", "label": "Post them again"}
    else:
        if readable:
            lean = readable[0]["hook"]
        headline = "No winner yet, and that's normal"
        lean_text = f" “{lean}” is a little ahead, but not by enough to trust." if lean else ""
        if test.round_number < pivot_round:
            body = (
                f"Your versions did about the same.{lean_text} Most ideas take {pivot_round} rounds to call. "
                "Next round, make the openings more different so one can pull ahead."
            )
            action = {"kind": "new_brief", "label": "Film sharper openings"}
        else:
            body = (
                f"Your versions did about the same, but one beat your usual posts.{lean_text} "
                "Run a tighter round around it."
            )
            action = {"kind": "new_brief", "label": "Film the next round"}

    return {
        "id": str(verdict.id),
        "test_id": str(test.id),
        "brief_id": str(test.brief_id) if test.brief_id else None,
        "concept_id": str(concept.id),
        "concept_idea": concept.idea,
        "round_number": test.round_number,
        "call": call.value,
        "confidence": confidence,
        "headline": headline,
        "body": body,
        "lean": lean,
        "action": action,
        "variants": variants,
        "explanation": verdict.explanation,
        "released_at": _iso(verdict.released_at),
    }


# --- Pauses ---------------------------------------------------------------------------------------


def pause_view(session: Session, test: Test) -> dict | None:
    """Why a test is paused, in plain words, with the choices in the right order."""
    if test.status is not TestStatus.PAUSED:
        return None
    concept = session.get(Concept, test.concept_id)
    acct = session.scalar(
        select(IgAccount).where(IgAccount.creator_id == concept.creator_id, IgAccount.disconnected_at.is_(None))
    )
    reason = test.paused_reason or ""
    need = get_settings().trial_min_followers
    have = acct.followers_count if acct else None
    if reason == "trial_refused_followers":
        detail = f"Instagram only lets accounts with at least {need} followers post trial reels" + (
            f", and you have {have}." if have is not None and have < need else "."
        )
        return {
            "reason": reason,
            "title": "Instagram won't post these as trial reels",
            "body": detail
            + " Waiting won't change that. You can post them as normal reels instead: your followers will see "
            "them, so results are a little less clean, but you still learn which version works best.",
            "choices": [{"kind": "ordinary", "label": "Post as normal reels", "primary": True}],
        }
    if reason == "trial_cap_reached":
        return {
            "reason": reason,
            "title": "You've hit Instagram's trial reel limit",
            "body": "Instagram caps how many trial reels an account can post. The limit resets on its own, "
            "usually within a day. We'll try again then, or you can post them as normal reels now.",
            "choices": [
                {"kind": "wait", "label": "Try again later", "primary": True},
                {"kind": "ordinary", "label": "Post as normal reels now", "primary": False},
            ],
        }
    if reason in ("token_expired", "token_invalid"):
        return {
            "reason": reason,
            "title": "Reconnect Instagram to carry on",
            "body": "Instagram signed us out of your account, so nothing can post. Reconnect and the test carries on.",
            "choices": [{"kind": "reconnect", "label": "Reconnect Instagram", "primary": True}],
        }
    return {
        "reason": reason,
        "title": "This test is paused",
        "body": "Something stopped the posts going out. Try again, or post them as normal reels.",
        "choices": [
            {"kind": "wait", "label": "Try again", "primary": True},
            {"kind": "ordinary", "label": "Post as normal reels", "primary": False},
        ],
    }


# --- Concept stage --------------------------------------------------------------------------------


def _slots_ready(session: Session, brief: Brief) -> dict:
    """How many slots have a usable clip, and whether the brief has enough to build."""
    ready: dict[SlotKind, int] = {}
    filled = 0
    slots = session.scalars(select(Slot).where(Slot.brief_id == brief.id)).all()
    for s in slots:
        ok = session.scalar(select(Clip.id).where(Clip.slot_id == s.id, Clip.status == ClipStatus.READY).limit(1))
        if ok:
            ready[s.kind] = ready.get(s.kind, 0) + 1
            filled += 1
    if brief.format is BriefFormat.LIGHT:
        can_build = ready.get(SlotKind.LIGHT_CLIP, 0) >= 1
    else:
        can_build = all(ready.get(k, 0) >= n for k, n in FULL_REQUIRED.items())
    return {"filled": filled, "total": len(slots), "can_build": can_build}


def concept_stage(session: Session, concept: Concept) -> dict:
    """Where one idea stands, for the concept list and the next-step card."""
    test = session.scalar(select(Test).where(Test.concept_id == concept.id).order_by(Test.created_at.desc()))
    brief = session.scalar(select(Brief).where(Brief.concept_id == concept.id).order_by(Brief.created_at.desc()))
    out: dict = {"test_id": str(test.id) if test else None, "brief_id": str(brief.id) if brief else None}

    if concept.status is ConceptStatus.WON and (test is None or test.status is TestStatus.READ):
        return {**out, "stage": "won"}
    if concept.status in (ConceptStatus.PIVOTED, ConceptStatus.RETIRED):
        return {**out, "stage": "retired"}
    # A brief newer than the latest test means the creator is filming the next round.
    if brief and (test is None or brief.created_at > test.created_at):
        slots = _slots_ready(session, brief)
        return {**out, "stage": "ready_to_build" if slots["can_build"] else "to_film", **slots}
    if test is None:
        return {**out, "stage": "no_brief"}
    if test.status is TestStatus.BUILDING:
        variants = session.scalars(select(Variant).where(Variant.test_id == test.id)).all()
        return {**out, "stage": "to_approve", "to_approve": sum(1 for v in variants if v.approved_at is None)}
    if test.status is TestStatus.PAUSED:
        return {**out, "stage": "paused"}
    timeline = test_timeline(session, test)
    if test.status in (TestStatus.SCHEDULED, TestStatus.LIVE):
        return {**out, "stage": test.status.value, "results_due": timeline["results_due"]}
    verdict = _released(session, test)
    if verdict is None:
        return {**out, "stage": "checking", "results_due": timeline["results_due"]}
    return {**out, "stage": "verdict", "call": verdict.call.value, "verdict_id": str(verdict.id)}


# --- The next step --------------------------------------------------------------------------------


def next_step(session: Session, creator: Creator) -> dict:
    """The one thing the creator should do now. The home screen leads with it."""
    concepts = list(
        session.scalars(
            select(Concept)
            .join(Series)
            .where(
                Concept.creator_id == creator.id,
                Concept.archived_at.is_(None),  # archived ideas and wrapped-up series ask nothing more
                Series.status != SeriesStatus.WRAPPED,
            )
            .order_by(Concept.created_at.desc())
        )
    )
    stages = [(c, concept_stage(session, c)) for c in concepts]

    def pick(*names):
        return next(((c, s) for c, s in stages if s["stage"] in names), None)

    def out(kind: str, c: Concept | None, s: dict | None, **extra) -> dict:
        return {"kind": kind, "concept_id": str(c.id) if c else None, "concept_idea": c.idea if c else None,
                **(s or {}), **extra}  # fmt: skip

    if hit := pick("paused"):
        c, s = hit
        test = session.get(Test, s["test_id"])
        return out("paused", c, s, pause=pause_view(session, test))
    if hit := pick("to_approve"):
        return out("approve", *hit)
    # A verdict waiting to be acted on: the newest one whose idea hasn't moved on since.
    for c, s in stages:
        if s["stage"] in ("verdict", "won", "retired") and s.get("test_id"):
            verdict = _released(session, session.get(Test, s["test_id"]))
            if verdict is None:
                continue
            if s["stage"] == "retired" and any(o.created_at > verdict.released_at for o in concepts):
                continue
            if s["stage"] == "won" and any(
                o.status is ConceptStatus.ACTIVE and o.created_at > verdict.released_at for o in concepts
            ):
                continue
            return out("verdict", c, s, verdict=verdict_view(session, verdict))
    if hit := pick("ready_to_build"):
        return out("build", *hit)
    if hit := pick("to_film"):
        return out("film", *hit)
    if hit := pick("no_brief"):
        return out("brief", *hit)
    waiting = [(c, s) for c, s in stages if s["stage"] in ("scheduled", "live", "checking")]
    if waiting:
        c, s = min(waiting, key=lambda cs: cs[1].get("results_due") or "")
        test = session.get(Test, s["test_id"])
        return out("waiting", c, s, timeline=test_timeline(session, test), waiting_count=len(waiting))
    return out("start", None, None, first=not concepts)
