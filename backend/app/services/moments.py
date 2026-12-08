"""Good news, said out loud: a reel taking off, a jump in new followers, a round number passed.

Every moment is a real number the creator can check. Each is said once, shown on the home
screen, and emailed, with at most one of these emails a day so they stay worth opening.
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.verdict import LEAD_METRIC_FOR_GOAL
from app.models import Alert, Concept, Creator, FollowerDay, IgAccount, LeadMetric, Post, Test, Variant
from app.services import notify
from app.services.verdicts import _snapshot, _value

KIND = "win"
OWN_REEL_AT = 2.0  # times the creator's usual, for a reel they posted themselves
TRIAL_REEL_AT = 1.5  # trial reels reach strangers, so a smaller lead is already news
MIN_REACH = 100
RECENT = timedelta(days=7)
JUMP_AT = 2.0  # a day's new followers against a normal day
MIN_JUMP = 5
EMAIL_GAP = timedelta(hours=20)
MILESTONES = [100, 250, 500, 750, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10_000, 15_000, 20_000, 25_000,
              50_000, 75_000, 100_000]  # fmt: skip
WORD = {
    LeadMetric.SHARES_PER_REACH: "shares",
    LeadMetric.SAVES_PER_REACH: "saves",
    LeadMetric.WATCH_SHARE: "watch time",
}


def _said(session: Session, creator_id, key: str) -> bool:
    rows = session.scalars(select(Alert).where(Alert.creator_id == creator_id, Alert.kind == KIND))
    return any((a.context or {}).get("key") == key for a in rows)


def _emailed_at(alert: Alert) -> datetime | None:
    at = (alert.context or {}).get("emailed_at")
    return datetime.fromisoformat(at) if at else None


def celebrate(
    session: Session, creator_id, key: str, title: str, body: str, path: str, now: datetime | None = None
) -> Alert | None:
    """Record one piece of good news, once. Emails it unless one went out in the last day."""
    now = now or datetime.now(UTC)
    if _said(session, creator_id, key):
        return None
    recent = [
        a
        for a in session.scalars(select(Alert).where(Alert.creator_id == creator_id, Alert.kind == KIND))
        if _emailed_at(a) and _emailed_at(a) > now - EMAIL_GAP
    ]
    alert = Alert(creator_id=creator_id, kind=KIND, message=body, context={"key": key, "title": title, "path": path})
    session.add(alert)
    session.flush()
    if not recent and notify.tell(session, creator_id, title, body, "Take a look", path):
        alert.context = {**alert.context, "emailed_at": now.isoformat()}
        session.flush()
    return alert


def _times(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".") + "x"


def _reel_moments(session: Session, creator: Creator, acct_ids: list, now: datetime) -> list[Alert]:
    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    posts = list(session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids))))
    read = [(p, *_value(metric, _snapshot(session, p), p)) for p in posts]
    own = [v for p, v, _ in read if v is not None and p.variant_id is None]
    if len(own) < 5:
        return []  # no sense of "usual" yet
    usual = statistics.median(own)
    if usual <= 0:
        return []
    out = []
    for post, val, reach in read:
        if val is None or reach < MIN_REACH or post.published_at < now - RECENT:
            continue
        lift = val / usual
        if post.variant_id is None:
            if lift < OWN_REEL_AT:
                continue
            title = f"Your reel is doing {_times(lift)} your usual"
            body = (
                f"The reel you posted on {post.published_at:%A} is getting {_times(lift)} your usual {WORD[metric]}. "
                "Worth testing new openings on it while it's hot."
            )
            path = "/reels"
        else:
            if lift < TRIAL_REEL_AT:
                continue
            variant = session.get(Variant, post.variant_id)
            test = session.get(Test, variant.test_id) if variant else None
            if test is None:
                continue
            hook = (variant.recipe or {}).get("hook_text") or "One of your trial reels"
            title = "A trial reel is taking off"
            body = (
                f"“{hook}” is getting {_times(lift)} your usual {WORD[metric]} with people who don't follow you yet. "
                "The full answer comes when every version has had three days."
            )
            path = f"/tests/{test.id}"
        a = celebrate(session, creator.id, f"reel:{post.id}", title, body, path, now)
        if a:
            out.append(a)
    return out


def _follower_moments(session: Session, creator: Creator, acct_ids: list, now: datetime) -> list[Alert]:
    days = list(
        session.scalars(
            select(FollowerDay)
            .where(FollowerDay.ig_account_id.in_(acct_ids), FollowerDay.day >= now.date() - timedelta(days=21))
            .order_by(FollowerDay.day)
        )
    )
    out = []
    # A jump: the last full day against the fortnight before it.
    gains = [(d.day, d.gained) for d in days if d.gained is not None and d.day < now.date()]
    if len(gains) >= 8:
        day, gained = gains[-1]
        normal = statistics.median(g for _, g in gains[:-1][-14:])
        if day >= now.date() - timedelta(days=2) and gained >= MIN_JUMP and gained >= JUMP_AT * max(normal, 1):
            running = session.scalar(
                select(Concept.idea)
                .join(Test, Test.concept_id == Concept.id)
                .join(Variant, Variant.test_id == Test.id)
                .join(Post, Post.variant_id == Variant.id)
                .where(Concept.creator_id == creator.id, Post.published_at >= now - timedelta(days=4))
                .limit(1)
            )
            why = f" Your test on “{running}” was out that day." if running else ""
            a = celebrate(
                session,
                creator.id,
                f"followers:{day}",
                f"{gained} new followers in a day",
                f"You gained {gained} followers on {day:%A}. A normal day for you is about {round(normal)}.{why}",
                "/",
                now,
            )
            if a:
                out.append(a)
    # A round number passed since the last total we saw.
    totals = [d.followers for d in days if d.followers is not None]
    if len(totals) >= 2:
        before, after = totals[-2], totals[-1]
        passed = [m for m in MILESTONES if before < m <= after]
        if passed:
            m = passed[-1]
            a = celebrate(
                session,
                creator.id,
                f"milestone:{m}",
                f"You passed {m:,} followers",
                f"You now have {after:,} followers. That's {m:,} passed.",
                "/",
                now,
            )
            if a:
                out.append(a)
    return out


def scan(session: Session, creator: Creator, now: datetime | None = None) -> list[Alert]:
    """Look for anything worth celebrating. Safe to run as often as you like."""
    now = now or datetime.now(UTC)
    acct_ids = list(
        session.scalars(
            select(IgAccount.id).where(IgAccount.creator_id == creator.id, IgAccount.disconnected_at.is_(None))
        )
    )
    if not acct_ids:
        return []
    return _follower_moments(session, creator, acct_ids, now) + _reel_moments(session, creator, acct_ids, now)


def scan_all(session: Session, now: datetime | None = None) -> int:
    creator_ids = set(session.scalars(select(IgAccount.creator_id).where(IgAccount.disconnected_at.is_(None))))
    return sum(len(scan(session, session.get(Creator, cid), now)) for cid in creator_ids)
