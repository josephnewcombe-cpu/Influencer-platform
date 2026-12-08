"""The creator's numbers for a period: followers, reach, how each reel did, and what has worked.

Every figure here is counted from what Instagram reported. Nothing is estimated."""

from __future__ import annotations

import statistics
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import verdict as engine
from app.domain.verdict import LEAD_METRIC_FOR_GOAL
from app.models import (
    Concept,
    Creator,
    FollowerDay,
    IgAccount,
    LeadMetric,
    Post,
    TagSet,
    Test,
    Variant,
    Verdict,
    VerdictCall,
)
from app.services import moments, publisher, themes
from app.services.growth import rank_correlation
from app.services.verdicts import _snapshot

PERIODS = (7, 30, 90)
MIN_GROUP = 2  # reels needed before an opening or format gets a bar


def _read(session: Session, post: Post, metric: LeadMetric) -> dict:
    snap = _snapshot(session, post)
    kw = (
        {}
        if snap is None
        else {"shares": snap.shares, "saves": snap.saves, "avg_watch_time_ms": snap.avg_watch_time_ms}
    )
    reach = snap.reach if snap else None
    return {
        "post": post,
        "reach": reach or 0,
        "shares": (snap.shares or 0) if snap else 0,
        "saves": (snap.saves or 0) if snap else 0,
        "watched": engine.lead_value(LeadMetric.WATCH_SHARE, reach=reach, duration_s=post.duration_s, **kw),
        "value": engine.lead_value(metric, reach=reach, duration_s=post.duration_s, **kw),
    }


def _headline(rows: list[dict]) -> dict:
    reach = sum(r["reach"] for r in rows)
    watched = [r["watched"] for r in rows if r["watched"] is not None]
    return {
        "reels": len(rows),
        "reach": reach,
        "shares_per_reach": sum(r["shares"] for r in rows) / reach if reach else None,
        "saves_per_reach": sum(r["saves"] for r in rows) / reach if reach else None,
        "watch_share": statistics.mean(watched) if watched else None,
    }


def _groups(session: Session, rows: list[dict], tag: str) -> list[dict]:
    by: dict[str, list[float]] = {}
    for r in rows:
        if r["value"] is None:
            continue
        ts = session.scalar(select(TagSet).where(TagSet.post_id == r["post"].id).order_by(TagSet.created_at.desc()))
        label = ((ts.tags if ts else None) or {}).get(tag)
        if label and label != "other":
            by.setdefault(label, []).append(r["value"])
    out = [
        {"label": k.replace("_", " ").capitalize(), "reels": len(v), "value": statistics.mean(v)}
        for k, v in by.items()
        if len(v) >= MIN_GROUP
    ]
    return sorted(out, key=lambda g: -g["value"])[:4]


def _shares(rows: list | None, keep: int, everyone: int = 0) -> list[dict]:
    # Instagram lists only the biggest groups, so cities are a share of everyone it could place.
    total = max(everyone, sum(v for _, v in rows or []))
    return [{"label": k, "share": v / total} for k, v in (rows or [])[:keep]] if total else []


def _community(session: Session, creator: Creator, accts: list[IgAccount]) -> dict | None:
    """Who follows, who actually engages, and what they say. Group counts only, as Instagram gives them."""
    acct = next((a for a in accts if a.audience), None)
    said = [
        {"kind": t.kind, "label": t.label, "comments": t.comment_count}
        for t in sorted(themes.current(session, creator.id), key=lambda t: -t.comment_count)[:4]
    ]
    if acct is None and not said:
        return None
    out: dict = {"said": said, "read_on": None, "followers": None, "engaged": None}
    if acct is not None:
        out["read_on"] = acct.audience.get("read_on")
        for who in ("followers", "engaged"):
            got = acct.audience.get(who) or {}
            ages = sorted(got.get("age") or [], key=lambda r: r[0])
            everyone = sum(v for _, v in got.get("gender") or [])
            if got:
                out[who] = {
                    "age": _shares(ages, 7, everyone),
                    "gender": _shares(got.get("gender"), 3),
                    "city": _shares(got.get("city"), 3, everyone),
                    "country": _shares(got.get("country"), 3, everyone),
                }
    return out


DAYPARTS = (("Morning", 5, 11), ("Afternoon", 11, 17), ("Evening", 17, 22), ("Night", 22, 29))
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ENOUGH_REELS = 15  # below this, timing is a hint and the screen says so


def _daypart(hour: int) -> str:
    return next(name for name, start, end in DAYPARTS if start <= (hour if hour >= 5 else hour + 24) < end)


def _timing(session: Session, rows: list[dict], tz_name: str) -> dict | None:
    """When the creator's own reels went out, and how they did by time of day, weekday, how often
    they post, and time of day together with format. Averages with counts: a lead, not proof."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("Europe/London")
    own = [r for r in rows if r["value"] is not None and r["post"].variant_id is None and not r["post"].is_trial]
    if len(own) < 4:
        return None

    def table(key, order=None, keep=MIN_GROUP) -> list[dict]:
        by: dict[str, list[float]] = {}
        for r in own:
            if (k := key(r)) is not None:
                by.setdefault(k, []).append(r["value"])
        out = [{"label": k, "reels": len(v), "value": statistics.mean(v)} for k, v in by.items() if len(v) >= keep]
        return sorted(out, key=(lambda g: order.index(g["label"])) if order else (lambda g: -g["value"]))

    local = {r["post"].id: r["post"].published_at.astimezone(tz) for r in own}
    formats = {}
    for r in own:
        ts = session.scalar(select(TagSet).where(TagSet.post_id == r["post"].id).order_by(TagSet.created_at.desc()))
        label = ((ts.tags if ts else None) or {}).get("format")
        formats[r["post"].id] = label.replace("_", " ") if label and label != "other" else None

    def part(r):
        return _daypart(local[r["post"].id].hour)

    def combo(r):
        fmt = formats[r["post"].id]
        return f"{fmt.capitalize()} in the {part(r).lower()}" if fmt else None

    # How often: weeks grouped by how many reels went out in them.
    weeks: dict[tuple, list[float]] = {}
    for r in own:
        weeks.setdefault(tuple(local[r["post"].id].isocalendar()[:2]), []).append(r["value"])
    pace: dict[str, list[float]] = {}
    for vals in weeks.values():
        label = "1 reel a week" if len(vals) == 1 else "2 reels a week" if len(vals) == 2 else "3 or more a week"
        pace.setdefault(label, []).append(statistics.mean(vals))
    order = ["1 reel a week", "2 reels a week", "3 or more a week"]
    often = [{"label": k, "weeks": len(pace[k]), "value": statistics.mean(pace[k])} for k in order if k in pace]
    link = None
    if len(weeks) >= 4:
        link = rank_correlation([float(len(v)) for v in weeks.values()], [statistics.mean(v) for v in weeks.values()])

    return {
        "reels": len(own),
        "enough": len(own) >= ENOUGH_REELS,
        "timezone": str(tz),
        "daypart": table(part, order=[d[0] for d in DAYPARTS]),
        "weekday": table(lambda r: WEEKDAYS[local[r["post"].id].weekday()], order=list(WEEKDAYS)),
        "often": often if len(often) > 1 else [],
        "often_link": link,
        "combo": table(combo)[:3],
    }


def _first_line(caption: str | None) -> str | None:
    line = (caption or "").strip().split("\n")[0].strip()
    return (line[:80] + "…" if len(line) > 80 else line) or None


def summary(session: Session, creator: Creator, days: int = 30, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    days = days if days in PERIODS else 30
    start, before = now - timedelta(days=days), now - timedelta(days=2 * days)
    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    accts = list(session.scalars(select(IgAccount).where(IgAccount.creator_id == creator.id)))
    ids = [a.id for a in accts]
    posts = list(session.scalars(select(Post).where(Post.ig_account_id.in_(ids)).order_by(Post.published_at)))
    rows = [_read(session, p, metric) for p in posts]
    own = [r["value"] for r in rows if r["value"] is not None and r["post"].variant_id is None]
    usual = statistics.median(own) if own else None
    this = [r for r in rows if r["post"].published_at >= start]
    last = [r for r in rows if before <= r["post"].published_at < start]

    # Followers
    fdays = list(
        session.scalars(
            select(FollowerDay)
            .where(FollowerDay.ig_account_id.in_(ids), FollowerDay.day > start.date())
            .order_by(FollowerDay.day)
        )
    )
    gained = [d.gained for d in fdays if d.gained is not None]
    live = [a for a in accts if not a.disconnected_at]
    followers = next((a.followers_count for a in live if a.followers_count is not None), None)
    target = creator.follower_goal or next((m for m in moments.MILESTONES if m > (followers or 0)), None)

    # Tests
    concept_ids = select(Concept.id).where(Concept.creator_id == creator.id).scalar_subquery()
    by_variant = {r["post"].variant_id: r for r in rows if r["post"].variant_id}
    run, winners, lifts, markers = 0, 0, [], []
    for test in session.scalars(select(Test).where(Test.concept_id.in_(concept_ids))):
        variant_ids = list(session.scalars(select(Variant.id).where(Variant.test_id == test.id)))
        posted = [by_variant[v]["post"].published_at for v in variant_ids if v in by_variant]
        if not posted:
            continue
        run += 1
        if min(posted) >= start:
            markers.append({"day": min(posted).date(), "kind": "test"})
        won = session.scalar(
            select(Verdict)
            .where(Verdict.test_id == test.id, Verdict.call == VerdictCall.WINNER, Verdict.released_at.is_not(None))
            .order_by(Verdict.released_at.desc())
        )
        if won is None:
            continue
        winners += 1
        if won.released_at >= start:
            markers.append({"day": won.released_at.date(), "kind": "winner"})
        best = publisher.winner_variant(session, test)
        value = by_variant.get(best.id, {}).get("value") if best else None
        if value is not None and usual:
            lifts.append(value / usual)

    trial = [r for r in this if r["post"].is_trial]
    measured = [r for r in this if r["value"] is not None]

    def reel(r: dict) -> dict:
        p = r["post"]
        return {
            "id": p.id,
            "caption": _first_line(p.caption),
            "permalink": p.permalink,
            "thumbnail_url": p.thumbnail_url,
            "published_at": p.published_at,
            "trial": p.is_trial,
            "value": r["value"],
            "times_usual": r["value"] / usual if usual else None,
        }

    return {
        "days": days,
        "lead_metric": metric.value,
        "usual": usual,
        "followers": {
            "now": followers,
            "target": target,
            "gained": sum(gained) if gained else None,
            "per_day": sum(gained) / len(gained) if gained else None,
            "days": [{"day": d.day, "gained": d.gained} for d in fdays],
            "markers": sorted(markers, key=lambda m: m["day"]),
        },
        "now": _headline(this),
        "before": _headline(last) if last else None,
        "reels": [reel(r) for r in measured],
        "best": [reel(r) for r in sorted(measured, key=lambda r: -r["value"])[:3]],
        "works": {"opening": _groups(session, rows, "hook_type"), "format": _groups(session, rows, "format")},
        "tests": {"run": run, "winners": winners, "lift": statistics.mean(lifts) if lifts else None},
        "trial": {"reels": len(trial), "reach": sum(r["reach"] for r in trial)},
        "community": _community(session, creator, live),
        "timing": _timing(session, rows, next((a.timezone for a in live), "Europe/London")),
    }
