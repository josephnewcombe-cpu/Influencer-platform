"""What is working for this creator, in plain findings: which subjects travel, and what about the
captions goes with a better result.

Two reads, the same for every creator and tied to no subject matter:

- Subjects. Each reel already has a short note of its topic. The model sorts those notes into a
  handful of subjects; the comparison of results per subject is done here, from the reels' own
  numbers, against the creator's own usual reel.
- Captions. Simple things that can be counted on any caption: whether the first line is in the
  first person, how long it runs, whether it carries hashtags, whether it opens on a question.

A finding is kept only when enough reels sit on both sides of it and the gap is clear. These are
patterns in past posts, not tests, and are worded that way. Replaced on every run.
"""

from __future__ import annotations

import re
import statistics
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.integrations.model_client import ModelClient, logged_call
from app.models import Creator

MIN_REELS = 8
MIN_GROUP = 4  # reels on each side of a comparison
NOTABLE = 1.3
MAX_SUBJECTS = 6
FIRST_PERSON = re.compile(r"^\W*(i|i'm|i’m|i've|i’ve|my|we|our|me)\b", re.IGNORECASE)


def _per_thousand(reels: list[dict], key: str) -> float:
    views = sum(r["views"] for r in reels)
    return round(1000 * sum(r[key] for r in reels) / views, 1) if views else 0.0


def _group(reels: list[dict], usual: float) -> dict:
    return {
        "reels": len(reels),
        "usual_views": int(statistics.median(r["views"] for r in reels)),
        "lift": round(statistics.median(r["views"] for r in reels) / usual, 1),
        "shares_per_1000": _per_thousand(reels, "shares"),
        "saves_per_1000": _per_thousand(reels, "saves"),
    }


def subjects(session: Session, creator: Creator, model: ModelClient, reels: list[dict], usual: float) -> list[dict]:
    from app.services.nextup import _proof

    noted = [r for r in reels if (r["tags"].get("topic") or "").strip()]
    if len(noted) < MIN_REELS:
        return []
    found, _ = logged_call(
        session,
        model,
        "group_topics",
        {"creator_id": str(creator.id), "n_topics": len(noted)},
        "group_topics",
        creator_id=creator.id,
        topics=[r["tags"]["topic"].strip()[:160] for r in noted],
        n=MAX_SUBJECTS,
        # Last run's labels, so Insights and Today keep naming the same subject the same way.
        previous=[sub["label"] for sub in (creator.working or {}).get("subjects") or []],
    )
    out, placed = [], set()
    for g in found or []:
        # A reel belongs to one subject; the first group to claim it keeps it.
        idx = [i for i in dict.fromkeys(g.get("indexes", [])) if 0 <= i < len(noted) and i not in placed]
        label = (g.get("label") or "").strip()
        if len(idx) < MIN_GROUP or not label:
            continue
        placed.update(idx)
        mine = sorted((noted[i] for i in idx), key=lambda r: r["views"], reverse=True)
        stats = _group(mine, usual)
        if len(noted) - len(mine) < MIN_GROUP:
            continue  # nearly every reel is on this subject, so there is nothing to compare it with
        out.append(
            {
                "label": label,
                **stats,
                "outcome": "works"
                if stats["lift"] >= NOTABLE
                else "avoid"
                if stats["lift"] <= 1 / NOTABLE
                else "level",
                "examples": [_proof(r) for r in mine[:3]],
            }
        )
    out.sort(key=lambda s: s["lift"], reverse=True)
    # Subjects that all do about the same tell the creator nothing worth a card.
    return out if any(s["outcome"] != "level" for s in out) else []


def _caption_splits(reels: list[dict]) -> list[tuple[str, str, list[dict], list[dict]]]:
    def cap(r):
        return (r["post"].caption or "").strip()

    def first(r):
        return cap(r).split("\n")[0]

    with_cap = [r for r in reels if cap(r)]
    lengths = sorted(len(cap(r)) for r in with_cap)
    # Long and short are judged against the creator's own habit, not a fixed number of characters.
    mid = lengths[len(lengths) // 2] if lengths else 0
    return [
        (
            "Captions that start with “I”, “my” or “we”",
            "captions that don’t",
            [r for r in with_cap if FIRST_PERSON.match(first(r))],
            [r for r in with_cap if not FIRST_PERSON.match(first(r))],
        ),
        (
            "Captions that open on a question",
            "captions that don’t",
            [r for r in with_cap if "?" in first(r)],
            [r for r in with_cap if "?" not in first(r)],
        ),
        (
            "Captions with hashtags",
            "captions with none",
            [r for r in with_cap if "#" in cap(r)],
            [r for r in with_cap if "#" not in cap(r)],
        ),
        (
            "Your longer captions",
            "your shorter ones",
            [r for r in with_cap if len(cap(r)) > mid * 1.5],
            [r for r in with_cap if len(cap(r)) < mid / 1.5],
        ),
    ]


def captions(reels: list[dict]) -> list[dict]:
    out = []
    for name, other, yes, no in _caption_splits(reels):
        if len(yes) < MIN_GROUP or len(no) < MIN_GROUP:
            continue
        a, b = statistics.median(r["views"] for r in yes), statistics.median(r["views"] for r in no)
        if not a or not b:
            continue
        ratio = a / b
        if 1 / NOTABLE < ratio < NOTABLE:
            continue
        out.append(
            {
                "finding": (
                    f"{name} get a usual {int(a):,} views, against {int(b):,} for {other}."
                    if ratio > 1
                    else f"{name} get a usual {int(a):,} views, fewer than the {int(b):,} for {other}."
                ),
                "outcome": "works" if ratio > 1 else "avoid",
                "reels": len(yes),
                "others": len(no),
                "ratio": round(ratio, 1),
            }
        )
    out.sort(key=lambda f: abs(f["ratio"] - 1), reverse=True)
    return out


def review(session: Session, creator: Creator, model: ModelClient, now: datetime | None = None) -> dict | None:
    from app.services import plans
    from app.services.nextup import _reels

    now = now or datetime.now(UTC)
    reels = _reels(session, creator)
    if len(reels) < MIN_REELS:
        return None
    usual = statistics.median(r["views"] for r in reels)
    out = {
        "usual_views": int(usual),
        "reels": len(reels),
        "subjects": subjects(session, creator, model, reels, usual),
        "captions": captions(reels),
        "voice": plans.voice(session, creator, model, reels),
        "seen_at": now.isoformat(),
    }
    creator.working = out
    session.flush()
    return out
