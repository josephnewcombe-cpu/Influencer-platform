"""Where a newly connected account is in its first read, so the creator is never left guessing.

The read has four parts: fetch the reels and their numbers, watch each reel, read the comments,
then read the page as a whole. Each background job stamps its part here when it finishes. The
first time everything is done we email the creator, so they can close the app while it runs.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import IgAccount, Post
from app.services import notify

USUAL_MINUTES = (10, 15)  # said to the creator before they connect; watching the reels is most of it
SLOW_AFTER = timedelta(minutes=30)
STALE_AFTER = timedelta(hours=24)  # an account connected before this existed is not "setting up"


def _at(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def mark(acct: IgAccount, now: datetime | None = None, **stamps) -> None:
    """Record progress. Values of True become the time now; None removes the key."""
    now = now or datetime.now(UTC)
    state = dict(acct.setup or {})
    for key, value in stamps.items():
        if value is None:
            state.pop(key, None)
        else:
            state[key] = now.isoformat() if value is True else value
    acct.setup = state


def begin(acct: IgAccount, now: datetime | None = None) -> None:
    """Start (or restart after a failure) the first read. An account already read is left alone."""
    if (acct.setup or {}).get("ready_at"):
        return
    acct.setup = {"started_at": (now or datetime.now(UTC)).isoformat()}


def watching(acct: IgAccount, left: int) -> None:
    """How many reels are still to be watched; the first count seen is the total."""
    state = acct.setup or {}
    mark(acct, to_watch=max(state.get("to_watch", 0), left), left=left)


def finish(session: Session, acct: IgAccount, now: datetime | None = None) -> bool:
    """Everything is read. The first time, tell the creator by email. Returns whether this was the first."""
    state = acct.setup or {}
    if state.get("ready_at") or not state.get("started_at"):
        return False
    mark(acct, now, ready_at=True, left=0, failed_at=None)
    session.flush()
    notify.tell(
        session,
        acct.creator_id,
        "Your reels are read. Come and see what we found",
        "We've been through your recent reels, their numbers and their comments. Your first findings "
        "and ideas are waiting for you.",
        "See what we found",
        "/",
    )
    return True


def status(session: Session, acct: IgAccount | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    state = (acct.setup or {}) if acct else {}
    started = _at(state.get("started_at"))
    if acct is None or started is None or (not state.get("ready_at") and now - started > STALE_AFTER):
        return {"status": "none"}
    reels = session.scalar(
        select(func.count()).select_from(Post).where(Post.ig_account_id == acct.id, Post.variant_id.is_(None))
    )
    to_watch, left = state.get("to_watch", 0), state.get("left", 0)
    done = {
        "reels": bool(state.get("ingested_at")),
        "watch": bool(state.get("ready_at")) or ("left" in state and left == 0),
        "comments": bool(state.get("comments_at")),
        "page": bool(state.get("ready_at")),
    }
    words = {
        "reels": ("Reading your reels and their numbers", f"{reels} reels read" if done["reels"] else None),
        "watch": (
            "Watching your reels",
            f"{to_watch - left} of {to_watch} watched" if to_watch and not done["watch"] else None,
        ),
        "comments": ("Reading what your viewers say", None),
        "page": ("Putting together how your page comes across", None),
    }
    steps = []
    for key in ("reels", "watch", "comments", "page"):
        waiting_on = {"reels": True, "watch": done["reels"], "comments": done["reels"], "page": done["watch"]}[key]
        steps.append(
            {
                "key": key,
                "label": words[key][0],
                "detail": words[key][1],
                "state": "done" if done[key] else "now" if waiting_on else "todo",
            }
        )
    if state.get("ready_at"):
        kind = "ready"
    elif state.get("failed_at"):
        kind = "failed"
    elif now - started > SLOW_AFTER:
        kind = "slow"
    else:
        kind = "working"
    return {
        "status": kind,
        "steps": steps,
        "started_at": started,
        "ready_at": _at(state.get("ready_at")),
        "usual_minutes": list(USUAL_MINUTES),
        "minutes_so_far": int((now - started).total_seconds() // 60),
    }
