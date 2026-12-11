"""The morning deck: today's suggestions as cards to keep or pass, one at a time.

Each swipe does two jobs. It picks what to work on today, and it teaches the app the creator's
taste: what they keep is a direction every later suggestion leans towards, what they pass (with
their reason, if they give one) is a rule it avoids. Nothing here is set by hand for anyone."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from app.models import Creator
from app.services import today

FROM = {
    "winner": "From a reel that travelled",
    "same_clip": "Same clip, different words",
    "comments": "From what your followers ask",
    "pattern": "From your trials",
    "subject": "From a subject that travels",
}


def card_id(kind: str, key: str) -> str:
    return hashlib.sha1(f"{kind}:{' '.join(key.lower().split())}".encode()).hexdigest()[:12]


def _today_card(t: dict) -> dict:
    first = (t.get("opening_details") or [{}])[0]
    clip = t["clip"]
    return {
        "id": card_id("today", f"{t['day']}:{clip['post_id']}:{t['openings'][0]}"),
        "kind": "today",
        "label": "Ready to make today",
        "title": t["headline"],
        "line": t["openings"][0],
        "why": t.get("summary") or (t.get("reasons") or [{}])[0].get("line") or "",
        "thumbnail_url": clip.get("thumbnail_url"),
        "shows": clip.get("shows") or clip.get("about") or "",
        "style": t.get("style"),
        "versions": t.get("versions"),
        "traits": {
            "kind of opening": first.get("type_name"),
            "footage": clip.get("shows") or clip.get("about"),
            "way of shooting": clip.get("format"),
        },
    }


def _idea_card(idea: dict, used: set[str]) -> dict:
    # A picture from this idea's own evidence, and not one another card already shows.
    thumbs = [r.get("thumbnail_url") for r in idea.get("reels") or [] if r.get("thumbnail_url")]
    thumb = next((t for t in thumbs if t not in used), None)
    if thumb:
        used.add(thumb)
    return {
        "id": card_id("idea", idea["first_line"]),
        "kind": "idea",
        "label": FROM.get(idea.get("kind"), "From your account"),
        "title": idea["idea"],
        "line": idea["first_line"],
        "why": idea.get("why") or "",
        "thumbnail_url": thumb,
        "shows": "",
        "format": idea.get("format"),
        "idea": {k: idea.get(k) for k in ("idea", "first_line", "format", "why", "kind", "reels", "comments")},
        "traits": {
            "idea": idea["idea"],
            "built on": idea.get("kind"),
            "way of shooting": idea.get("format"),
        },
    }


def cards(creator: Creator) -> list[dict]:
    """Every card on offer this morning: today's ready-to-make pick first, then the ideas to film."""
    out = []
    if t := today.public(creator.today):
        out.append(_today_card(t))
    used = {c["thumbnail_url"] for c in out if c["thumbnail_url"]}
    out += [_idea_card(i, used) for i in (creator.next_reels or {}).get("ideas", []) if i.get("first_line")]
    return out


def swipes(creator: Creator) -> dict[str, dict]:
    """The latest swipe on each card."""
    return {f["card"]: f for f in creator.today_feedback or [] if f.get("card")}


def view(creator: Creator) -> dict:
    """What Home shows: the cards still to swipe, and the ones kept."""
    done = swipes(creator)
    every = cards(creator)
    return {
        "cards": [c for c in every if c["id"] not in done],
        "kept": [c for c in every if done.get(c["id"], {}).get("liked")],
        "passed": sum(1 for c in every if c["id"] in done and not done[c["id"]].get("liked")),
    }


def swipe(creator: Creator, cid: str, liked: bool, reason: str = "", now: datetime | None = None) -> dict | None:
    """Keep or pass one card. Swiping the same card again (to add a reason, or to undo) replaces the
    earlier swipe rather than counting twice."""
    card = next((c for c in cards(creator) if c["id"] == cid), None)
    if card is None:
        return None
    now = now or datetime.now(UTC)
    creator.today_feedback = [f for f in creator.today_feedback or [] if f.get("card") != cid]
    what = "pick" if card["kind"] == "today" else "idea"
    line = card["title"] if card["kind"] == "today" else card["line"]
    item = today.record_feedback(
        creator, what, line, reason, now, liked=liked, card=cid, traits={**card["traits"], "opening": card["line"]}
    )
    if card["kind"] == "today":
        today.mark_seen(creator)
    return item


def undo(creator: Creator, cid: str) -> bool:
    before = len(creator.today_feedback or [])
    creator.today_feedback = [f for f in creator.today_feedback or [] if f.get("card") != cid]
    return len(creator.today_feedback) != before
