"""Spot a reel that is too close to one the creator already posted.

Instagram says it is less likely to recommend a reel that is already on Instagram, and an account
that keeps doing it can stop being recommended at all. So before anything is posted or scheduled,
we compare it with what is already up: the footage itself, the caption and the length."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import render
from app.domain.fingerprint import same_video, video_fingerprint
from app.models import IgAccount, PlannedPost, Post

log = logging.getLogger(__name__)

LOOK_BACK = timedelta(days=365)
MIN_CAPTION = 15  # shorter captions match by accident
CLOSE_CAPTION = 0.9


def _plain(caption: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s#@]", "", (caption or "").lower())).strip()


def compare(caption, duration_s, fingerprint, post: Post | PlannedPost) -> list[str]:
    """In what ways a new reel matches an earlier post."""
    why = []
    if same_video(fingerprint, post.fingerprint):
        why.append("video")
    mine, theirs = _plain(caption), _plain(post.caption)
    if len(mine) >= MIN_CAPTION and len(theirs) >= MIN_CAPTION:
        if mine == theirs:
            why.append("caption")
        elif SequenceMatcher(None, mine, theirs).ratio() >= CLOSE_CAPTION:
            why.append("caption_close")
    if duration_s and post.duration_s and abs(duration_s - post.duration_s) <= 0.5:
        why.append("length")
    return why


def find(
    session: Session,
    creator_id,
    caption: str | None,
    duration_s: float | None,
    fingerprint: list[str] | None,
    planned_id=None,
    now: datetime | None = None,
) -> list[dict]:
    """Earlier posts this one is too close to, worst first. "same" means do not post it as it is."""
    now = now or datetime.now(UTC)
    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator_id).scalar_subquery()
    posts = session.scalars(
        select(Post)
        .where(Post.ig_account_id.in_(acct_ids), Post.published_at >= now - LOOK_BACK)
        .order_by(Post.published_at.desc())
        .limit(300)
    )
    # Reels waiting to go out count too: two copies on the schedule is the same mistake.
    waiting = session.scalars(
        select(PlannedPost).where(
            PlannedPost.creator_id == creator_id, PlannedPost.status == "scheduled", PlannedPost.id != planned_id
        )
    )
    out = []
    for post in [*waiting, *posts]:
        why = compare(caption, duration_s, fingerprint, post)
        if "video" in why or ("caption" in why and "length" in why):
            level = "same"
        elif "caption" in why or "caption_close" in why:
            level = "close"
        else:
            continue
        out.append(
            {
                "level": level,
                "scheduled": isinstance(post, PlannedPost),
                "why": [w for w in why if w != "length" or level == "same"],
                "caption": (post.caption or "").strip().split("\n")[0][:80] or None,
                "permalink": getattr(post, "permalink", None),
                "when": getattr(post, "published_at", None) or getattr(post, "scheduled_for", None),
                "trial": getattr(post, "is_trial", False),
            }
        )
    return sorted(out, key=lambda m: m["level"] != "same")[:3]


def stamp(post: Post, source: str) -> None:
    """Record a post's length and fingerprint from its video (a path or link). Never raises."""
    try:
        if not post.duration_s:
            post.duration_s = render.probe(source).duration_s
        post.fingerprint = video_fingerprint(source, post.duration_s) or None
    except Exception as exc:
        log.info("could not fingerprint post %s: %s", post.id, exc)


def fingerprint_backlog(session: Session, acct: IgAccount, links: dict[str, str], limit: int = 8) -> int:
    """Fingerprint a few of the account's reels that have none yet, from Instagram's video link."""
    done = 0
    posts = session.scalars(
        select(Post)
        .where(Post.ig_account_id == acct.id, Post.fingerprint.is_(None))
        .order_by(Post.published_at.desc())
        .limit(60)
    )
    for post in posts:
        link = links.get(post.ig_media_id)
        if not (link or "").startswith("http"):
            continue
        stamp(post, link)
        done += 1
        if done >= limit:
            break
    session.flush()
    return done
