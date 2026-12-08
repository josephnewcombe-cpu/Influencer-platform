"""What tends to work across a creator's reels: tags joined to results.

For each tag that takes a small set of values (hook type, format, sound, ending, aim) the reels
are grouped by value and each group's typical result is compared with the creator's typical
result overall. This is a read of past posts, not a test: it suggests what to try and is worded
that way. A controlled test is still what confirms it.
"""

from __future__ import annotations

import statistics

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.tags import PATTERN_KEYS
from app.domain.verdict import LEAD_METRIC_FOR_GOAL
from app.models import Creator, IgAccount, Post, TagSet

MIN_REELS = 4  # a value needs this many reels before it is compared
MIN_TOTAL = 8
NOTABLE = 1.25  # a quarter above or below typical
SPARSE = 0.75  # below this share of reels with any result, compare views instead

METRIC_WORDS = {
    "shares_per_reach": "shares",
    "saves_per_reach": "saves",
    "watch_share": "watch time",
}


def tagged_results(session: Session, creator: Creator) -> list[tuple[Post, dict, float, int]]:
    """Every post with both tags and a result on the creator's lead metric, with its views.

    Trials go to strangers and are read separately, so they are left out here whenever there
    are enough ordinary reels to compare.
    """
    from app.services.verdicts import _snapshot, _value

    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    rows = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids))):
        ts = session.scalar(select(TagSet).where(TagSet.post_id == post.id).order_by(TagSet.created_at.desc()))
        if ts is None:
            continue
        snap = _snapshot(session, post)
        val, _ = _value(metric, snap, post)
        if val is not None:
            rows.append((post, ts.tags or {}, val, (snap.views or 0) if snap else 0))
    main = [r for r in rows if not r[0].is_trial]
    return main if len(main) >= MIN_TOTAL else rows


def find(session: Session, creator: Creator) -> list[dict]:
    """Tag values whose reels do clearly better or worse than the creator's typical reel."""
    rows = tagged_results(session, creator)
    if len(rows) < MIN_TOTAL:
        return []
    metric = METRIC_WORDS.get(LEAD_METRIC_FOR_GOAL[creator.goal].value, "results")
    scored = [(tags, val) for _, tags, val, _ in rows]
    # A small account often has no shares or saves on most reels, and a group's usual result is
    # then zero whatever its reels were like. Views are the honest comparison in that case.
    if sum(1 for _, v in scored if v > 0) < SPARSE * len(scored):
        scored = [(tags, float(views)) for _, tags, _, views in rows]
        metric = "views"
    typical = statistics.median(v for _, v in scored)
    if typical <= 0:
        return []
    out = []
    for key, name in PATTERN_KEYS.items():
        groups: dict[str, list[float]] = {}
        for tags, val in scored:
            if tags.get(key) not in (None, "", "other", "none"):
                groups.setdefault(tags[key], []).append(val)
        if len(groups) < 2:
            continue  # nothing to compare against
        for value, vals in groups.items():
            if len(vals) < MIN_REELS:
                continue
            lift = statistics.median(vals) / typical
            if lift >= NOTABLE or lift <= 1 / NOTABLE:
                label = value.replace("_", " ")
                direction = "works" if lift > 1 else "avoid"
                times = f"{lift:.1f}x"
                out.append(
                    {
                        "tag": key,
                        "name": name,
                        "value": value,
                        "label": label,
                        "reels": len(vals),
                        "lift": round(lift, 2),
                        "outcome": direction,
                        "finding": (
                            f"Reels with a '{label}' {name} have had about {times} your usual {metric} "
                            f"({len(vals)} reels)."
                        ),
                    }
                )
    out.sort(key=lambda p: abs(p["lift"] - 1) * min(p["reels"], 10), reverse=True)
    return out


def for_brief(session: Session, creator: Creator, limit: int = 4) -> list[str]:
    return [f"[past reels, untested] {p['finding']}" for p in find(session, creator)[:limit]]
