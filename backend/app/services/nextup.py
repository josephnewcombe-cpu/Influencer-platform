"""Your next reels: a few ideas to make now, each resting on something we can point to.

Everything else in the app describes the past. This turns it into what to film next. The evidence
is gathered and worded here, from four places only this app joins up: reels that travelled, the
same clip posted with different words, what viewers ask in comments, and patterns across trials.
The model picks from that evidence and writes the idea and an opening line; it never supplies a
number, and an idea that points at no evidence is dropped.

Replaced on every run and stored on the creator.
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.model_client import ModelClient, logged_call
from app.models import CommentTheme, Creator, IgAccount, Post, TagSet

MIN_REELS = 6
IDEAS = 3
STRONG = 1.5  # times the usual reel's views
SPREAD = 3  # the same clip must differ this much between wordings to be worth showing
FORMATS = ("clip_with_text", "talking_to_camera", "voiceover")
KINDS = ("winner", "same_clip", "comments", "pattern", "subject")


def _plain(text: str | None) -> str:
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in text or "").split())


def _short(text: str, n: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _reels(session: Session, creator: Creator) -> list[dict]:
    from app.services.verdicts import _snapshot

    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator.id).scalar_subquery()
    out = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids))):
        snap = _snapshot(session, post)
        if snap is None or not snap.views:
            continue
        ts = session.scalars(
            select(TagSet)
            .where(TagSet.post_id == post.id)
            .order_by((TagSet.source == "video").desc(), TagSet.created_at.desc())
        ).first()
        tags = (ts.tags if ts else None) or {}
        hook = (tags.get("hook_text") or "").strip() or (post.caption or "").strip().split("\n")[0]
        if not hook:
            continue
        out.append(
            {
                "post": post,
                "views": snap.views,
                "shares": snap.shares or 0,
                "saves": snap.saves or 0,
                "hook": hook,
                "tags": tags,
            }
        )
    return out


def _proof(r: dict) -> dict:
    """A reel as shown under an idea: enough to recognise it, judge it and open it."""
    post = r["post"]
    return {
        "line": _short(r["hook"], 80),
        "views": r["views"],
        "shares": r["shares"],
        "saves": r["saves"],
        "trial": bool(post.is_trial),
        "published_at": post.published_at.isoformat(),
        "permalink": post.permalink,
        "thumbnail_url": post.thumbnail_url,
    }


def gather(session: Session, creator: Creator) -> tuple[list[dict], list[str], list[str]]:
    """The evidence an idea may rest on, lines to steer away from, and every opening line used so far."""
    from app.services import patterns, trials

    reels = _reels(session, creator)
    if len(reels) < MIN_REELS:
        return [], [], []
    usual = statistics.median(r["views"] for r in reels)
    ranked = sorted(reels, key=lambda r: r["views"], reverse=True)
    out: list[dict] = []

    # The same footage with different words on it: the cleanest sign of what the words are worth.
    clips: dict[float, list[dict]] = {}
    for r in reels:
        if r["post"].duration_s:
            clips.setdefault(round(r["post"].duration_s, 2), []).append(r)
    pairs = []
    for group in clips.values():
        hi, lo = max(group, key=lambda r: r["views"]), min(group, key=lambda r: r["views"])
        if _plain(hi["hook"]) != _plain(lo["hook"]) and hi["views"] >= SPREAD * max(lo["views"], 1):
            pairs.append((hi, lo))
    for hi, lo in sorted(pairs, key=lambda p: p[0]["views"] / max(p[1]["views"], 1), reverse=True)[:2]:
        out.append(
            {
                "kind": "same_clip",
                "line": (
                    f"The same clip got {hi['views']:,} views with “{_short(hi['hook'], 70)}” and "
                    f"{lo['views']:,} with “{_short(lo['hook'], 70)}”. The words made the difference."
                ),
                "detail": f"topic of the stronger one: {hi['tags'].get('topic') or 'unknown'}",
                "permalink": hi["post"].permalink,
                "reels": [_proof(hi), _proof(lo)],
                "comments": [],
            }
        )

    seen: set[str] = set()
    for r in ranked:
        key = _plain(r["hook"])
        if r["views"] < STRONG * usual or key in seen or len(seen) >= 6:
            continue
        seen.add(key)
        same = [x for x in ranked if _plain(x["hook"]) == key]
        runs = len(same)
        ran = f" You have run this opening {runs} times." if runs > 1 else ""
        out.append(
            {
                "kind": "winner",
                "line": (
                    f"“{_short(r['hook'])}” reached {r['views']:,} views, about "
                    f"{r['views'] / usual:.0f}x your usual.{ran}"
                ),
                "detail": "; ".join(
                    f"{k}={r['tags'][k]}" for k in ("topic", "audience_cue", "feeling", "format") if r["tags"].get(k)
                ),
                "permalink": r["post"].permalink,
                "reels": [_proof(x) for x in same[:4]],
                "comments": [],
            }
        )

    for sub in ((creator.working or {}).get("subjects") or [])[:2]:
        if sub.get("outcome") != "works":
            continue
        out.append(
            {
                "kind": "subject",
                "key": f"subject:{sub['label'].strip().lower()}",
                "line": (
                    f"Your reels about {sub['label'].lower()} get a usual {sub['usual_views']:,} views, about "
                    f"{sub['lift']:g}x your usual ({sub['reels']} reels)."
                ),
                "detail": "a subject that travels; find a new angle inside it",
                "permalink": None,
                "reels": sub.get("examples", []),
                "comments": [],
            }
        )

    by_id = {str(r["post"].id): r for r in reels}
    for t in session.scalars(
        select(CommentTheme).where(CommentTheme.creator_id == creator.id).order_by(CommentTheme.comment_count.desc())
    ).all()[:5]:
        lead = {"question": "Viewers ask", "request": "Viewers ask for", "objection": "Viewers push back"}.get(
            t.kind, "Viewers talk about"
        )
        out.append(
            {
                "kind": "comments",
                "key": f"theme:{t.label.strip().lower()}",
                "line": f"{lead}: {t.label.rstrip('.')} ({t.comment_count} comments).",
                "detail": f"a reel that answers it: {t.idea}" if t.idea else "",
                "permalink": None,
                # Where the comments were left, and a few of them word for word (never with names).
                "reels": [_proof(by_id[str(i)]) for i in (t.post_ids or []) if str(i) in by_id][:4],
                "comments": [_short(c, 220) for c in (t.examples or [])][:3],
            }
        )

    found = [p["finding"] for p in (trials.summary(session, creator) or {}).get("patterns", [])]
    found += [p["finding"] for p in patterns.find(session, creator)]
    for line in found[:4]:
        out.append(
            {
                "kind": "pattern",
                "line": line,
                "detail": "past reels, not a side by side test",
                "permalink": None,
                "reels": [],
                "comments": [],
            }
        )

    weak = [_short(r["hook"]) for r in ranked[-5:] if r["views"] < usual / STRONG]
    return out, weak, [r["hook"] for r in reels]


def suggest(session: Session, creator: Creator, model: ModelClient, now: datetime | None = None) -> dict | None:
    now = now or datetime.now(UTC)
    evidence, weak, used = gather(session, creator)
    if not evidence:
        return None
    # Asking again should bring different ideas, so the last set counts as used too.
    last = [i["first_line"] for i in (creator.next_reels or {}).get("ideas", [])]
    from app.services.today import feedback_for_prompt, likes_for_prompt

    # Ideas she passed on in the morning deck never come back.
    passed = [f["line"] for f in creator.today_feedback or [] if f.get("what") == "idea" and f.get("line")]
    last = list(dict.fromkeys(last + passed[-30:]))
    about = creator.onboarding or {}
    found, _ = logged_call(
        session,
        model,
        "next_reels",
        {"creator_id": str(creator.id), "evidence": len(evidence)},
        "next_reels",
        creator_id=creator.id,
        evidence=[{"kind": e["kind"], "line": e["line"], "detail": e["detail"]} for e in evidence],
        avoid=weak,
        already=last,
        viewer=about.get("viewer") or "",
        page=(creator.creative_audit or {}).get("about") or "",
        goal=creator.goal.value,
        n=IDEAS,
        rejected=feedback_for_prompt(creator),
        liked=likes_for_prompt(creator),
    )
    taken = {_plain(h) for h in used + last}
    ideas = []
    for i in found or []:
        idx = i.get("based_on")
        first = (i.get("first_line") or "").strip()
        if not isinstance(idx, int) or not 0 <= idx < len(evidence) or not (i.get("idea") or "").strip() or not first:
            continue
        # A new reel needs new words: an opening she has already posted is a repeat, not an idea.
        if _plain(first) in taken:
            continue
        taken.add(_plain(first))
        e = evidence[idx]
        ideas.append(
            {
                "idea": i["idea"].strip(),
                "first_line": first,
                "format": i.get("format") if i.get("format") in FORMATS else None,
                "kind": e["kind"],
                "why": e["line"],
                "permalink": e["permalink"],
                "reels": e["reels"],
                "comments": e["comments"],
            }
        )
    if not ideas:
        return None
    out = {
        "ideas": ideas[:IDEAS],
        "learned": [e["line"] for e in evidence if e["kind"] == "same_clip"][:1],
        "seen_at": now.isoformat(),
    }
    creator.next_reels = out
    session.flush()
    return out


def claim_fresh(creator: Creator, now: datetime | None = None) -> bool:
    """True once a day while the ideas are from an earlier day: the caller should queue new ones.
    Marks the attempt, so opening Home again costs nothing."""
    now = now or datetime.now(UTC)
    day = now.date().isoformat()
    current = creator.next_reels or {}
    if (current.get("seen_at") or "")[:10] == day or current.get("tried_day") == day:
        return False
    creator.next_reels = {"ideas": [], "learned": [], **current, "tried_day": day}
    return True
