"""A creative read of the creator's recent reels: does the page hang together?

The numbers audit says which reels did well. This asks what a stranger would make of the page:
whether the reels say one thing to one kind of viewer, in one voice and one look, or pull in
different directions. The model reads what it already noted about each reel (topic, who it speaks
to, tone, format, aim) plus the captions; we count how many reels each point rests on and only
keep points backed by at least two.

Replaced on every run and stored on the creator.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.model_client import ModelClient, logged_call
from app.models import Creator, IgAccount, Post, TagSet

MAX_REELS = 30
MIN_REELS = 6
MIN_BACKING = 2  # reels an issue must point at
AREAS = ("message", "viewer", "tone", "look", "aim", "ending")
MIX_KEYS = {"format": "format", "objective": "aim", "call_to_action": "ending", "sound": "sound"}
FIELDS = (
    "topic", "audience_cue", "feeling", "summary", "intent", "objective",
    "format", "hook_type", "hook_text", "opening_visual", "sound", "call_to_action",
)  # fmt: skip


def reels_for(session: Session, creator: Creator) -> list[tuple[Post, TagSet]]:
    """The creator's own recent reels that have been described, newest first."""
    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator.id).scalar_subquery()
    posts = session.scalars(
        select(Post)
        .where(Post.ig_account_id.in_(acct_ids), Post.variant_id.is_(None))
        .order_by(Post.published_at.desc())
        .limit(MAX_REELS * 2)
    )
    out = []
    for post in posts:
        tags = session.scalars(
            select(TagSet)
            .where(TagSet.post_id == post.id)
            .order_by((TagSet.source == "video").desc(), TagSet.created_at.desc())
        ).first()
        if tags is not None:
            out.append((post, tags))
        if len(out) >= MAX_REELS:
            break
    return out


def _mix(rows: list[tuple[Post, TagSet]]) -> list[dict]:
    """How the reels split on the things we can count, for the parts that are not one clear habit."""
    out = []
    for key, word in MIX_KEYS.items():
        counts = Counter(t.tags.get(key) for _, t in rows if t.tags.get(key))
        if len(counts) < 2:
            continue
        top, n = counts.most_common(1)[0]
        out.append({"what": word, "top": top, "share": round(n / sum(counts.values()), 2), "kinds": len(counts)})
    return out


def review(session: Session, creator: Creator, model: ModelClient, now: datetime | None = None) -> dict | None:
    now = now or datetime.now(UTC)
    rows = reels_for(session, creator)
    if len(rows) < MIN_REELS:
        return None
    watched = sum(t.source == "video" for _, t in rows)
    about = creator.onboarding or {}
    reels = [
        {
            "caption": (p.caption or "")[:300],
            "watched": t.source == "video",
            **{k: t.tags.get(k) for k in FIELDS},
        }
        for p, t in rows
    ]
    found, _ = logged_call(
        session,
        model,
        "creative_audit",
        {"creator_id": str(creator.id), "n_reels": len(reels), "watched": watched},
        "creative_audit",
        creator_id=creator.id,
        reels=reels,
        viewer=about.get("viewer") or "",
        goal=creator.goal.value,
    )
    issues = []
    for i in found.get("issues", []):
        idx = sorted({n for n in i.get("reel_indexes", []) if 0 <= n < len(rows)})
        if len(idx) < MIN_BACKING or i.get("area") not in AREAS or not i.get("finding") or not i.get("fix"):
            continue
        # The look of a reel can only be judged from reels the model actually watched.
        if i["area"] == "look" and sum(rows[n][1].source == "video" for n in idx) < MIN_BACKING:
            continue
        issues.append(
            {
                "area": i["area"],
                "finding": i["finding"].strip(),
                "fix": i["fix"].strip(),
                "reels": len(idx),
                "examples": [
                    {
                        "caption": (rows[n][0].caption or "").strip().split("\n")[0][:70],
                        "permalink": rows[n][0].permalink,
                    }
                    for n in idx[:3]
                ],
            }
        )
    out = {
        "about": (found.get("about") or "").strip(),
        "steady": [s.strip() for s in found.get("steady", []) if s and s.strip()][:3],
        "issues": issues[:4],
        "mix": _mix(rows),
        "reels_read": len(rows),
        "reels_watched": watched,
        "seen_at": now.isoformat(),
    }
    creator.creative_audit = out
    session.flush()
    return out
