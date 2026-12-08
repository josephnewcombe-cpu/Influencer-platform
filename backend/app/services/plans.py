"""From an idea to something the creator can film and post today.

Two things live here. The first is a short read of how the creator writes: what their captions
sound like, which habits to keep, and what to sharpen, judged by setting the captions of their
strongest reels beside those of their weakest. The second is the plan for one reel: the words to
put on screen, a shot list, and a caption written the way they write, with the sharpening applied.

The plan is made to be carried into Instagram and made there. It is stored on the idea so it can
be opened again, and the same idea can still be run as a test in the app.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.integrations.model_client import ModelClient, logged_call
from app.models import Concept, Creator

SAMPLE = 8  # captions from each end of the results
MIN_CAPTIONS = 6
FORMATS = ("clip_with_text", "talking_to_camera", "voiceover")
MAX_SHOTS = 6


def _caption(r: dict) -> str:
    return (r["post"].caption or "").strip()


def voice(session: Session, creator: Creator, model: ModelClient, reels: list[dict]) -> dict | None:
    """How the creator writes, and what separates the captions on reels that travelled."""
    ranked = sorted((r for r in reels if len(_caption(r)) >= 40), key=lambda r: r["views"], reverse=True)
    # The same caption on several reels would otherwise crowd out the rest.
    seen, own = set(), []
    for r in ranked:
        if _caption(r)[:80] not in seen:
            seen.add(_caption(r)[:80])
            own.append(r)
    if len(own) < MIN_CAPTIONS:
        return None
    half = min(SAMPLE, len(own) // 2)
    found, _ = logged_call(
        session,
        model,
        "voice_profile",
        {"creator_id": str(creator.id), "captions": len(own)},
        "voice_profile",
        creator_id=creator.id,
        strong=[_caption(r)[:900] for r in own[:half]],
        weak=[_caption(r)[:900] for r in own[-half:]],
    )
    found = found or {}
    sharpen = [
        {"what": s["what"].strip(), "why": (s.get("why") or "").strip()}
        for s in found.get("sharpen", [])
        if (s.get("what") or "").strip()
    ]
    out = {
        "sounds_like": (found.get("sounds_like") or "").strip(),
        "keep": [k.strip() for k in found.get("keep", []) if k and k.strip()][:4],
        "sharpen": sharpen[:3],
        "captions_read": half * 2,
    }
    return out if out["sounds_like"] else None


def _examples(session: Session, creator: Creator) -> tuple[list[str], int]:
    from app.services.nextup import _reels

    reels = sorted(_reels(session, creator), key=lambda r: r["views"], reverse=True)
    seen, out = set(), []
    for r in reels:
        cap = _caption(r)
        if len(cap) >= 40 and cap[:80] not in seen:
            seen.add(cap[:80])
            out.append(cap[:1200])
    lengths = sorted(len(_caption(r)) for r in reels if _caption(r))
    return out[:5], (lengths[len(lengths) // 2] if lengths else 300)


def make(
    session: Session,
    creator: Creator,
    model: ModelClient,
    *,
    idea: str,
    first_line: str,
    fmt: str | None = None,
    why: str | None = None,
) -> Concept:
    examples, usual_length = _examples(session, creator)
    about = creator.onboarding or {}
    profile = (creator.working or {}).get("voice") or {}
    fmt = fmt if fmt in FORMATS else "clip_with_text"
    concept = Concept(creator_id=creator.id, idea=f"{idea.strip()} Open with: “{first_line.strip()}”")
    session.add(concept)
    session.flush()
    found, _ = logged_call(
        session,
        model,
        "content_plan",
        {"concept_id": str(concept.id)},
        "content_plan",
        creator_id=creator.id,
        idea=idea.strip(),
        first_line=first_line.strip(),
        fmt=fmt,
        why=why or "",
        voice=profile,
        examples=examples,
        usual_length=usual_length,
        viewer=about.get("viewer") or "",
        goal=creator.goal.value,
    )
    found = found or {}
    lines = [t.strip() for t in found.get("on_screen", []) if t and t.strip()]
    # The opening the idea was chosen for is the point of the reel, so it is never reworded here.
    lines = [first_line.strip()] + [t for t in lines if t.lower() != first_line.strip().lower()][:3]
    shots = [
        {
            "shot": s["shot"].strip(),
            "seconds": max(1, min(int(s.get("seconds") or 3), 60)),
            "say": (s.get("say") or "").strip(),
        }
        for s in found.get("shots", [])
        if (s.get("shot") or "").strip()
    ][:MAX_SHOTS]
    caption = (found.get("caption") or "").strip()
    if not shots or not caption:
        raise ValueError("the plan came back without shots or a caption")
    concept.plan = {
        "idea": idea.strip(),
        "first_line": first_line.strip(),
        "format": fmt,
        "why": why or None,
        "on_screen": lines,
        "shots": shots,
        "seconds": sum(s["seconds"] for s in shots),
        "caption": caption,
        "caption_short": (found.get("caption_short") or "").strip() or None,
        "ask": (found.get("ask") or "").strip() or None,
        "sound": (found.get("sound") or "").strip() or None,
        "voice_used": [s["what"] for s in profile.get("sharpen", [])],
    }
    session.flush()
    return concept
