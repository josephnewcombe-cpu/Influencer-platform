"""Collector: snapshots each published variant at 24 hours, 72 hours and 7 days, and pulls comments.

Trial reels have no follower/non-follower split in the API. Snapshots taken before the creator
graduates a trial are marked non_follower_only; later ones are mixed audience.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.crypto import TokenCipher
from app.integrations.instagram import ApiAccessBlocked, InstagramClient
from app.models import IgAccount, MetricSnapshot, Post, SnapshotAge
from app.services.accounts import note_blocked, snapshot_from_insights, store_comments, token_for

log = logging.getLogger(__name__)

AGES = {SnapshotAge.H24: timedelta(hours=24), SnapshotAge.H72: timedelta(hours=72), SnapshotAge.D7: timedelta(days=7)}
# A snapshot taken this long after its target time is flagged as late.
LATE_AFTER = timedelta(hours=6)


def due_snapshots(session: Session, now: datetime) -> list[tuple[Post, SnapshotAge]]:
    """Test reels, and the creator's own reels too: without this a reel of hers is read once, when
    the refresh first finds it (often an hour or two old), and its numbers never move again."""
    out = []
    # Accounts that have been disconnected cannot be read, so their reels wait until they reconnect.
    posts = session.scalars(
        select(Post)
        .join(IgAccount, Post.ig_account_id == IgAccount.id)
        .where(
            Post.published_at >= now - timedelta(days=8),
            IgAccount.disconnected_at.is_(None),
            IgAccount.token_ciphertext.is_not(None),
            # Blocked by Meta: every reading would be refused. They are caught up once access is back.
            IgAccount.blocked_at.is_(None),
        )
    )
    for post in posts:
        snaps = list(session.scalars(select(MetricSnapshot).where(MetricSnapshot.post_id == post.id)))
        have = {s.age for s in snaps}
        # Her own reels are known from their first reading. One found already older than an age
        # is not read for that age: the number would be mislabelled.
        first_seen = min((s.taken_at for s in snaps), default=None)
        for age, delta in AGES.items():
            if age in have or post.published_at + delta > now:
                continue
            if post.variant_id is None and (first_seen is None or first_seen >= post.published_at + delta):
                continue
            out.append((post, age))
    return out


def take_snapshot(
    session: Session,
    post: Post,
    age: SnapshotAge,
    ig: InstagramClient,
    cipher: TokenCipher,
    now: datetime | None = None,
) -> MetricSnapshot:
    now = now or datetime.now(UTC)
    acct = session.get(IgAccount, post.ig_account_id)
    token = token_for(session, acct, ig, cipher, now)
    snap = snapshot_from_insights(post, age, ig.insights(token, post.ig_media_id), now)
    lateness = now - (post.published_at + AGES[age])
    if lateness > LATE_AFTER:
        snap.raw = {**(snap.raw or {}), "late_by_minutes": int(lateness.total_seconds() // 60)}
    session.add(snap)
    store_comments(session, post, ig.comments(token, post.ig_media_id, acct.username))
    session.flush()
    return snap


def run_collector(session: Session, ig: InstagramClient, cipher: TokenCipher, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    n = 0
    for post, age in due_snapshots(session, now):
        # Each reading stands alone: an expired token, a rate limit or a network error on one
        # creator's reel must not stop everyone else's results. That reel is tried again on the
        # next run.
        try:
            with session.begin_nested():
                take_snapshot(session, post, age, ig, cipher, now)
        except ApiAccessBlocked as exc:
            # Pausing the account makes token_for refuse its other reels here without calling Meta.
            note_blocked(session, session.get(IgAccount, post.ig_account_id), exc, now)
            continue
        except Exception:
            log.exception("could not collect %s numbers for post %s", age.value, post.id)
            continue
        n += 1
    return n
