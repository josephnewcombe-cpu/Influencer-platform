"""What a creator's trial reels have shown so far.

A trial reel goes to people who do not follow the creator, so how far it travelled (its views)
is the cleanest read of whether strangers stop for it. This gathers every trial we know of,
including those posted in Instagram before the creator joined, and says which did best, which
strong ones have not been shared with followers yet, and what the strong ones have in common.

A read of past trials, not a controlled test: it is worded as a pointer for what to make next.
"""

from __future__ import annotations

import statistics

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.tags import PATTERN_KEYS
from app.models import Creator, FollowerDay, IgAccount, Post, TagSet

MIN_TRIALS = 3
MIN_GROUP = 3  # trials sharing a trait before it is compared
MIN_FOR_PATTERNS = 8
NOTABLE = 1.3
STRONG = 1.5  # times the usual trial's views


def _line(post: Post) -> str:
    return (post.caption or "").strip().split("\n")[0][:80]


def summary(session: Session, creator: Creator) -> dict | None:
    from app.services.verdicts import _snapshot

    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator.id).scalar_subquery()
    rows = []
    for post in session.scalars(
        select(Post).where(Post.ig_account_id.in_(acct_ids), Post.is_trial.is_(True)).order_by(Post.published_at.desc())
    ):
        snap = _snapshot(session, post)
        if snap is None or not snap.views:
            continue
        tags = session.scalars(
            select(TagSet)
            .where(TagSet.post_id == post.id)
            .order_by((TagSet.source == "video").desc(), TagSet.created_at.desc())
        ).first()
        rows.append((post, snap, tags))
    if len(rows) < MIN_TRIALS:
        return None
    usual = statistics.median(s.views for _, s, _ in rows)
    # Instagram gives new followers per day, not per reel. So each reel carries the day's figure
    # and how many reels went out that day, and the creator can judge how to split it.
    gained = {
        d.day: d.gained
        for d in session.scalars(select(FollowerDay).where(FollowerDay.ig_account_id.in_(acct_ids)))
        if d.gained is not None
    }
    all_days = [p.published_at.date() for p in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids)))]

    def card(post: Post, snap) -> dict:
        return {
            "post_id": post.id,
            "caption": _line(post) or None,
            "permalink": post.permalink,
            "thumbnail_url": post.thumbnail_url,
            "published_at": post.published_at,
            "views": snap.views,
            "shares": snap.shares or 0,
            "saves": snap.saves or 0,
            "times_usual": round(snap.views / usual, 1) if usual else None,
            "follows_that_day": gained.get(post.published_at.date()),
            "reels_that_day": all_days.count(post.published_at.date()),
            "shared": post.graduated_at is not None,
        }

    ranked = sorted(rows, key=lambda r: r[1].views, reverse=True)
    strong = [r for r in ranked if usual and r[1].views >= STRONG * usual]
    patterns = []
    described = [(s.views, t.tags or {}) for _, s, t in rows if t is not None]
    if len(described) >= MIN_FOR_PATTERNS and usual:
        for key, name in PATTERN_KEYS.items():
            groups: dict[str, list[int]] = {}
            for views, tags in described:
                if tags.get(key) not in (None, "", "other", "none"):
                    groups.setdefault(tags[key], []).append(views)
            if len(groups) < 2:
                continue
            for value, vals in groups.items():
                if len(vals) < MIN_GROUP:
                    continue
                lift = statistics.median(vals) / usual
                if lift >= NOTABLE or lift <= 1 / NOTABLE:
                    label = value.replace("_", " ")
                    patterns.append(
                        {
                            "name": name,
                            "label": label,
                            "trials": len(vals),
                            "lift": round(lift, 1),
                            "outcome": "works" if lift > 1 else "avoid",
                            "finding": (
                                f"Trials with a '{label}' {name} got about {lift:.1f}x your usual trial views."
                                if lift > 1
                                else f"Trials with a '{label}' {name} got about {lift:.1f}x your usual trial views, "
                                "so they travelled less far."
                            ),
                        }
                    )
        patterns.sort(key=lambda p: abs(p["lift"] - 1) * min(p["trials"], 10), reverse=True)
    return {
        "trials": len(rows),
        "since": min(p.published_at for p, _, _ in rows),
        "usual_views": int(usual),
        "described": len(described),
        "best": [card(p, s) for p, s, _ in ranked[:3]],
        # Strong trials that followers have not seen: the obvious candidates for a main reel.
        "to_share": [card(p, s) for p, s, _ in strong if p.graduated_at is None][:5],
        "strong": len(strong),
        "patterns": patterns[:5],
    }
