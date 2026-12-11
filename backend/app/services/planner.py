"""Reels the creator schedules themselves: uploaded here, posted as an ordinary reel at the time they pick."""

from __future__ import annotations

import time as _time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.crypto import TokenCipher
from app.integrations.instagram import InstagramClient, InstagramError
from app.integrations.instagram.client import ApiAccessBlocked, RateLimited, TokenExpired
from app.models import IgAccount, PlannedPost, Post
from app.services import notify
from app.services.accounts import note_blocked, raise_alert, token_for

MAX_ATTEMPTS = 3
MAX_POLLS = 60
FURTHEST = timedelta(days=60)


class PlanError(Exception):
    pass


def schedule(session: Session, planned: PlannedPost, when: datetime | None, now: datetime | None = None) -> None:
    """Give an uploaded reel a time, change it, or (with no time) take it off the schedule."""
    now = now or datetime.now(UTC)
    if planned.status not in ("ready", "scheduled", "failed"):
        raise PlanError("This reel can't be rescheduled.")
    if when is None:
        planned.status, planned.scheduled_for = "ready", None
        return
    if when.tzinfo is None:
        raise PlanError("The time needs a time zone.")
    if when < now - timedelta(minutes=5):
        raise PlanError("That time has already passed.")
    if when > now + FURTHEST:
        raise PlanError("Pick a time within the next 60 days.")
    planned.status, planned.scheduled_for, planned.attempts, planned.error = "scheduled", when, 0, None


def due(session: Session, now: datetime) -> list[PlannedPost]:
    return list(
        session.scalars(
            select(PlannedPost)
            .where(PlannedPost.status == "scheduled", PlannedPost.scheduled_for <= now)
            .order_by(PlannedPost.scheduled_for)
        )
    )


def _fail(session: Session, planned: PlannedPost, message: str, why: str) -> None:
    planned.status, planned.error = "failed", why
    raise_alert(session, planned.creator_id, "planned_post_failed", message, planned_id=planned.id)
    notify.tell(
        session, planned.creator_id, "Your scheduled reel didn't post", message, "Open your schedule", "/schedule"
    )


def publish(
    session: Session,
    planned: PlannedPost,
    ig: InstagramClient,
    cipher: TokenCipher,
    storage,
    now: datetime | None = None,
    sleep: Callable[[float], None] = _time.sleep,
) -> Post | None:
    now = now or datetime.now(UTC)
    if planned.status != "scheduled":
        return None
    acct = session.scalar(
        select(IgAccount).where(IgAccount.creator_id == planned.creator_id, IgAccount.disconnected_at.is_(None))
    )
    if acct is None:
        _fail(session, planned, "Instagram isn't connected, so your scheduled reel wasn't posted.", "not connected")
        return None
    planned.attempts += 1
    try:
        token = token_for(session, acct, ig, cipher, now)
        quota = ig.publishing_quota(token, acct.ig_user_id)
        if quota.remaining < 1 or quota.used >= get_settings().planned_daily_post_limit:
            planned.scheduled_for, planned.attempts = now + timedelta(hours=1), planned.attempts - 1
            return None
        container = ig.create_reel_container(
            token,
            acct.ig_user_id,
            video_url=storage.public_url(planned.storage_path, ttl_s=2 * 3600),
            caption=planned.caption,
            trial=False,
        )
        planned.container_id = container
        for _ in range(MAX_POLLS):
            st = ig.container_status(token, container)
            if st.status_code == "FINISHED":
                break
            if st.status_code in ("ERROR", "EXPIRED"):
                raise InstagramError(f"container {st.status_code}: {st.message}")
            sleep(5)
        else:
            raise InstagramError("container did not finish processing in time")
        media_id = ig.publish(token, acct.ig_user_id, container)
    except TokenExpired:
        _fail(session, planned, "Your Instagram connection has expired. Connect again, then reschedule.", "token")
        return None
    except ApiAccessBlocked as exc:
        planned.scheduled_for, planned.attempts = note_blocked(session, acct, exc, now), planned.attempts - 1
        return None
    except RateLimited:
        planned.scheduled_for, planned.attempts = now + timedelta(minutes=30), planned.attempts - 1
        return None
    except InstagramError as exc:
        if planned.attempts >= MAX_ATTEMPTS:
            _fail(session, planned, "Instagram wouldn't take your scheduled reel after three tries.", str(exc))
        else:
            planned.scheduled_for = now + timedelta(minutes=15 * planned.attempts)
        return None

    post = Post(
        ig_account_id=acct.id,
        ig_media_id=media_id,
        caption=planned.caption,
        duration_s=planned.duration_s,
        fingerprint=planned.fingerprint,
        published_at=now,
        is_trial=False,
    )
    session.add(post)
    session.flush()
    planned.post_id, planned.status, planned.error = post.id, "published", None
    session.flush()
    return post
