"""Follower growth: the number the creator actually cares about.

Instagram reports no follows per reel, so tests are judged on a stand-in (shares, saves or watch
time). This module keeps the real number in view: the follower total over time with each test
marked on it, and a check of which per-reel result has gone along with new followers for this
creator, so the stand-in can be questioned.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.verdict import LEAD_METRIC_FOR_GOAL, lead_value
from app.models import (
    Concept,
    Creator,
    FollowerDay,
    IgAccount,
    LeadMetric,
    Post,
    Test,
    Variant,
    Verdict,
    VerdictCall,
)

WINDOW_DAYS = 60
MIN_REELS_FOR_PREDICTOR = 8
PREDICTOR_MIN = 0.4
METRIC_WORDS = {
    LeadMetric.SHARES_PER_REACH: "shares",
    LeadMetric.SAVES_PER_REACH: "saves",
    LeadMetric.WATCH_SHARE: "watch time",
}


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def rank_correlation(xs: list[float], ys: list[float]) -> float | None:
    """Spearman's rank correlation; None when either side does not vary."""
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    vx, vy = sum((a - mx) ** 2 for a in rx), sum((b - my) ** 2 for b in ry)
    return None if vx == 0 or vy == 0 else cov / (vx * vy) ** 0.5


def predictor(session: Session, creator: Creator, acct_ids: list, gained: dict) -> dict | None:
    """Which per-reel result has gone along with new followers in the two days after posting."""
    from app.services.verdicts import _snapshot

    rows = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids))):
        day = post.published_at.date()
        after = [gained.get(day), gained.get(day + timedelta(days=1))]
        if after[0] is None or after[1] is None:
            continue
        snap = _snapshot(session, post)
        if snap is None:
            continue
        vals = {
            m: lead_value(
                m,
                reach=snap.reach,
                shares=snap.shares,
                saves=snap.saves,
                avg_watch_time_ms=snap.avg_watch_time_ms,
                duration_s=post.duration_s,
            )
            for m in LeadMetric
        }
        rows.append((sum(after), vals))
    scores = {}
    for m in LeadMetric:
        pairs = [(v[m], g) for g, v in rows if v[m] is not None]
        if len(pairs) >= MIN_REELS_FOR_PREDICTOR:
            rho = rank_correlation([p[0] for p in pairs], [float(p[1]) for p in pairs])
            if rho is not None:
                scores[m] = (rho, len(pairs))
    if not scores:
        return None
    best = max(scores, key=lambda m: scores[m][0])
    rho, n = scores[best]
    current = LEAD_METRIC_FOR_GOAL[creator.goal]
    if rho < PREDICTOR_MIN:
        return {
            "metric": None,
            "reels": n,
            "message": f"Across {n} recent reels, no single result has clearly gone along with new followers yet.",
        }
    same = best is current
    return {
        "metric": best.value,
        "reels": n,
        "matches_current": same,
        "message": (
            f"Across {n} recent reels, the ones with more {METRIC_WORDS[best]} were followed by more new followers. "
            + (
                "That is what your tests are judged on."
                if same
                else f"Your tests are judged on {METRIC_WORDS[current]}, so treat this as something to watch."
            )
        ),
    }


def summary(session: Session, creator: Creator, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    accts = list(session.scalars(select(IgAccount).where(IgAccount.creator_id == creator.id)))
    acct_ids = [a.id for a in accts]
    since = now.date() - timedelta(days=WINDOW_DAYS)
    days = list(
        session.scalars(
            select(FollowerDay)
            .where(FollowerDay.ig_account_id.in_(acct_ids), FollowerDay.day >= since)
            .order_by(FollowerDay.day)
        )
    )
    gained = {d.day: d.gained for d in days if d.gained is not None}

    def gained_in(n: int) -> int | None:
        vals = [g for day, g in gained.items() if day > now.date() - timedelta(days=n)]
        return sum(vals) if vals else None

    markers = []
    concept_ids = select(Concept.id).where(Concept.creator_id == creator.id).scalar_subquery()
    for test in session.scalars(select(Test).where(Test.concept_id.in_(concept_ids))):
        first = session.scalar(
            select(Post.published_at)
            .join(Variant, Variant.id == Post.variant_id)
            .where(Variant.test_id == test.id)
            .order_by(Post.published_at)
        )
        concept = session.get(Concept, test.concept_id)
        if first and first.date() >= since:
            markers.append({"day": first.date(), "kind": "test", "label": concept.idea, "test_id": str(test.id)})
        won = session.scalar(
            select(Verdict)
            .where(Verdict.test_id == test.id, Verdict.call == VerdictCall.WINNER, Verdict.released_at.is_not(None))
            .order_by(Verdict.created_at)
        )
        if won and won.released_at.date() >= since:
            markers.append(
                {"day": won.released_at.date(), "kind": "winner", "label": concept.idea, "test_id": str(test.id)}
            )
    markers.sort(key=lambda m: m["day"])
    return {
        "followers": next((a.followers_count for a in accts if a.followers_count is not None), None),
        "gained_7d": gained_in(7),
        "gained_30d": gained_in(30),
        "days": [{"day": d.day, "followers": d.followers, "gained": d.gained} for d in days],
        "markers": markers,
        "predictor": predictor(session, creator, acct_ids, gained),
    }
