"""Try this today: one concrete thing to make, refreshed every morning.

The rest of the app explains the past. This is the single next action at the top of Home: which
clip to use, the words to put on it, how to draw them, the caption, and how many versions to run
as trial reels. It is built from the same evidence as the next-reel ideas (app.services.nextup),
so every recommendation can be traced back to reels, trials and comments.

The clip is always one of the creator's own reels that the model actually watched. Reels with
licensed music cannot be downloaded from Instagram, so they are never described from the video
and never offered as footage: we only recommend what we can see and reuse.

The model chooses which clip and which evidence, and writes the words. Every number shown is ours.
A caption may not invent personal details; it leaves [gaps] for the creator to fill.

Replaced once a day (or on request) and stored on the creator.
"""

from __future__ import annotations

import re
import statistics
from datetime import UTC, datetime
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.fingerprint import same_video
from app.integrations.model_client import ModelClient, logged_call
from app.models import CommentTheme, Creator, IgAccount, Post, TagSet

VERSIONS = 5  # openings, so trial reels, per recommendation
MAX_CLIPS = 8  # footage offered to the model to choose from
MAX_EVIDENCE = 12
REMEMBER = 6
MAX_POSTINGS = 3  # footage already up this many times is not offered again
LENGTH_MATCH_S = 0.5  # recent picks to steer away from, so each day brings something new
STYLES = ("classic", "label", "shade")
STYLE_NAMES = {
    "classic": "Bold white words with a dark outline",
    "label": "Dark words on a white label",
    "shade": "White words on a see-through dark panel",
}


def _plain(text: str | None) -> str:
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in text or "").split())


def _same_footage(a: Post, b: Post) -> bool:
    """Two posts of the same clip: the frames match, or, where we have no frames, the length does."""
    if a.fingerprint and b.fingerprint:
        return same_video(a.fingerprint, b.fingerprint)
    return bool(a.duration_s and b.duration_s and abs(a.duration_s - b.duration_s) <= LENGTH_MATCH_S)


def clips(session: Session, creator: Creator) -> list[dict]:
    """The creator's own reels we watched and could reuse as footage, best first.

    Instagram is less likely to recommend footage that is already on Instagram, and an account that
    keeps reposting can stop being recommended. So every clip carries how often it has been posted
    (trial versions included), footage posted MAX_POSTINGS times or more is never offered, and
    footage posted once comes before footage that has been reused. Within that, talking-to-camera
    reels go last (new words over someone speaking fight with what they say), then the best results.
    """
    from app.services.nextup import _reels

    reels = _reels(session, creator)
    if not reels:
        return []
    usual = statistics.median(r["views"] for r in reels) or 1
    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator.id).scalar_subquery()
    every = list(session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids))))
    watched = set(
        session.scalars(
            select(TagSet.post_id).where(TagSet.source == "video", TagSet.post_id.in_([p.id for p in every]))
        )
    )
    # The same footage posted more than once counts once, under its best result.
    groups: list[list[dict]] = []
    for r in sorted(reels, key=lambda r: r["views"], reverse=True):
        post = r["post"]
        if post.id not in watched or post.variant_id is not None:
            continue
        for g in groups:
            if _same_footage(g[0]["post"], post):
                g.append(r)
                break
        else:
            groups.append([r])
    out = []
    for g in groups:
        r = g[0]
        post, tags = r["post"], r["tags"]
        postings = sum(_same_footage(post, p) or p.id == post.id for p in every)
        if postings >= MAX_POSTINGS:
            continue
        out.append(
            {
                "post_id": str(post.id),
                "shows": (tags.get("opening_visual") or tags.get("summary") or "").strip()[:160],
                "about": (tags.get("summary") or "").strip()[:200],
                "format": tags.get("format"),
                "sound": tags.get("sound"),
                "views": r["views"],
                "shares": r["shares"],
                "saves": r["saves"],
                "times_usual": round(r["views"] / usual, 1),
                "first_line": r["hook"][:90],
                "permalink": post.permalink,
                "thumbnail_url": post.thumbnail_url,
                "published_at": post.published_at.isoformat(),
                "seconds": round(post.duration_s) if post.duration_s else None,
                "times_posted": postings,
            }
        )
    out.sort(key=lambda c: (c["times_posted"] > 1, c["format"] == "talking_to_camera", -c["times_usual"]))
    return out[:MAX_CLIPS]


# Numbers in a caption: "20-45 minutes", "4cm", "four years". A number she never wrote is a detail
# we would be inventing about her life, so it becomes a gap for her to fill.
_UNITS = (
    r"(?:minutes?|mins?|hours?|hrs?|days?|nights?|weeks?|months?|years?|yrs?|times|"
    r"centimet(?:re|er)s?|millimet(?:re|er)s?|met(?:re|er)s?|inch(?:es)?|feet|foot|miles?|pounds?|kilos?|stone|"
    r"cm|mm|m|km|kg|g|lbs?|ml|l|%|k)"
)
_ORDINALS = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|\d+(?:st|nd|rd|th))"
# "spent a year", "for a month": a span of her life stated as fact, said without a digit.
_SPAN = re.compile(
    r"\b(?:for|spent|after|took|over|nearly|almost|about|than|whole|entire)\s+(an?\s+(?:hour|week|month|year))s?\b",
    re.IGNORECASE,
)
_WORDS = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|"
    r"hundred|a few|several)"
)
_NUMBER = re.compile(
    rf"\b(?:\d+(?:[.,]\d+)?(?:\s*(?:-|–|to)\s*\d+(?:[.,]\d+)?)?\s*{_UNITS}?|{_WORDS}(?:\s*(?:-|–|to)\s*{_WORDS})?\s+{_UNITS}"
    rf"|{_ORDINALS}\s+{_UNITS})(?![\w])",
    re.IGNORECASE,
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[–—]", "-", text.lower())).replace(" to ", "-").replace(" - ", "-")


def guard_numbers(caption: str, own: list[str]) -> tuple[str, list[str]]:
    """Replace numbers she has never written with a gap. Returns the caption and what was replaced."""
    corpus = _norm(" ".join(own))
    replaced: list[str] = []

    def written(found: str) -> bool:
        return bool(re.search(rf"(?<![\w]){re.escape(_norm(found).strip())}(?![\w])", corpus))

    def swap(m: re.Match) -> str:
        found = m.group(0)
        if written(found):
            return found
        replaced.append(found)
        unit = re.search(rf"(\s*)({_UNITS})$", found, re.IGNORECASE)
        gap = "[which]" if re.match(_ORDINALS, found, re.IGNORECASE) else "[how many]"
        return gap + (unit.group(1) + unit.group(2) if unit else "")

    def span(m: re.Match) -> str:
        if written(m.group(1)):
            return m.group(0)
        replaced.append(m.group(1))
        return m.group(0)[: m.start(1) - m.start(0)] + "[how long]"

    out = _SPAN.sub(span, _NUMBER.sub(swap, caption))
    return out, replaced


CLIP_FIELDS = ("shows", "about", "format", "sound", "times_usual", "first_line", "times_posted", "seconds")
HOOK_NAMES = {
    "question": "a question",
    "claim": "a bold claim",
    "named_concept": "a named idea",
    "story_opener": "a story opener (the start of something that happened to them)",
    "other": "something else",
}
MIN_TYPE_REELS = 4  # reels a hook type needs before its results count
CLEAR_WIN = 1.2  # its usual reel must beat every other type's by this much


def hook_results(session: Session, creator: Creator) -> list[dict]:
    """How each kind of opening has done for this creator: the usual (median) views, best first."""
    from app.services.nextup import _reels

    by_type: dict[str, list[int]] = {}
    for r in _reels(session, creator):
        kind = r["tags"].get("hook_type")
        if kind in HOOK_NAMES and kind != "other":
            by_type.setdefault(kind, []).append(r["views"])
    rows = [
        {"type": k, "reels": len(v), "usual_views": int(statistics.median(v))}
        for k, v in by_type.items()
        if len(v) >= MIN_TYPE_REELS
    ]
    return sorted(rows, key=lambda r: r["usual_views"], reverse=True)


def opening_plan(session: Session, creator: Creator) -> dict:
    """What the openings should lean on: the kind of opening that wins for this creator (if one
    clearly does), the subjects that travel furthest, and what their comments say most."""
    results = hook_results(session, creator)
    lead = None
    if len(results) >= 2 and results[0]["usual_views"] >= CLEAR_WIN * results[1]["usual_views"]:
        lead = results[0]["type"]
    subjects = [
        {"label": s["label"], "lift": s.get("lift")}
        for s in ((creator.working or {}).get("subjects") or [])
        if s.get("outcome") == "works"
    ][:2]
    theme = session.scalars(
        select(CommentTheme).where(CommentTheme.creator_id == creator.id).order_by(CommentTheme.comment_count.desc())
    ).first()
    return {
        "lead_type": lead,
        "lead_name": HOOK_NAMES[lead] if lead else None,
        "results": [{**r, "name": HOOK_NAMES[r["type"]]} for r in results],
        "subjects": subjects,
        "top_theme": (
            {
                "kind": theme.kind,
                "label": theme.label,
                "comments": theme.comment_count,
                "examples": (theme.examples or [])[:3],
            }
            if theme
            else None
        ),
    }


def _hook_line(plan: dict) -> str | None:
    """The hook results in our words and with our numbers, for the reasons under the card."""
    res = plan["results"]
    if not plan["lead_type"] or len(res) < 2:
        return None
    lead, rest = res[0], res[1:3]
    others = " and ".join(f"{r['usual_views']:,} for {LABEL_PLURAL[r['type']]}" for r in rest)
    return f"Your {LABEL_PLURAL[lead['type']]} get a usual {lead['usual_views']:,} views, against {others}."


LABEL_PLURAL = {
    "question": "question openings",
    "claim": "bold-claim openings",
    "named_concept": "named-idea openings",
    "story_opener": "story openings",
}


def _own_captions(session: Session, creator: Creator) -> list[str]:
    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator.id).scalar_subquery()
    return [c for c in session.scalars(select(Post.caption).where(Post.ig_account_id.in_(acct_ids))) if c]


def _caption_examples(session: Session, creator: Creator) -> tuple[list[str], int]:
    from app.services.plans import _examples

    return _examples(session, creator)


def _subject_proof(creator: Creator, label: str) -> dict | None:
    for sub in (creator.working or {}).get("subjects") or []:
        if sub.get("label") == label and sub.get("usual_views"):
            return {
                "kind": "subject",
                "key": f"subject:{label.strip().lower()}",
                "line": (
                    f"Your reels about {label.lower()} get a usual {sub['usual_views']:,} views, about "
                    f"{sub.get('lift', 1):g}x your usual ({sub.get('reels', 0)} reels)."
                ),
                "reels": sub.get("examples", [])[:4],
                "comments": [],
            }
    return None


def _theme_proof(theme: dict | None) -> dict | None:
    if not theme:
        return None
    return {
        "kind": "comments",
        "key": f"theme:{theme['label'].strip().lower()}",
        "line": f"Your comments say this most: {theme['label'].rstrip('.')} ({theme['comments']} comments).",
        "reels": [],
        "comments": theme.get("examples") or [],
    }


def _type_proof(plan: dict, kind: str | None) -> dict | None:
    row = next((r for r in plan.get("results") or [] if r["type"] == kind), None)
    if not row:
        return None
    best = plan["results"][0]
    vs = "" if row is best else f" Your best kind, {LABEL_PLURAL[best['type']]}, get {best['usual_views']:,}."
    return {
        "kind": "hooks",
        "line": f"Your {LABEL_PLURAL[kind]} get a usual {row['usual_views']:,} views ({row['reels']} reels).{vs}",
        "reels": [],
        "comments": [],
    }


# Openings that promise more than one short clip can show: a reveal, a story, steps, a payoff.
PROMISES = re.compile(
    r"\b(here'?s what happened|here is what happened|what happened next|watch (till|until|to) the end|"
    r"wait for it|keep watching|step[- ]by[- ]step|here'?s how|here is how|the ending|part \d|story ?time)\b",
    re.IGNORECASE,
)


def _opening(raw, evidence: list[dict], plan: dict, creator: Creator, own: list[str] | None = None) -> dict | None:
    """One opening with the evidence it rests on, in our words and numbers. None if it rests on nothing,
    promises a payoff the clip can't show, or states a number she has never written."""
    if not isinstance(raw, dict):
        return None
    line = " ".join(str(raw.get("line") or raw.get("text") or "").split()).strip('"“”')[:90]
    if not line or PROMISES.search(line):
        return None
    if own is not None and guard_numbers(line, own)[1]:
        return None  # "woke every 45 minutes": a detail of her life we would be making up
    kind = raw.get("type") if raw.get("type") in HOOK_NAMES else None
    proof = []
    for i in raw.get("based_on") or []:
        if isinstance(i, int) and 0 <= i < len(evidence):
            e = evidence[i]
            proof.append(
                {
                    "kind": e["kind"],
                    "key": e.get("key"),
                    "line": e["line"],
                    "reels": e["reels"],
                    "comments": e["comments"],
                }
            )
    uses = set(raw.get("uses") or [])
    if "subject" in uses and plan.get("subjects"):
        proof.append(_subject_proof(creator, plan["subjects"][0]["label"]))
    if "comments" in uses:
        proof.append(_theme_proof(plan.get("top_theme")))
    proof = [p for p in proof if p]
    seen, unique = set(), []
    for p in proof:
        # The same comment theme or subject can arrive twice, worded differently: show it once.
        key = p.get("key") or p["line"]
        if key not in seen:
            seen.add(key)
            unique.append(p)
    if not unique:
        return None  # an opening we can't trace back to her own account is a guess
    # The model's reason, unless it was all unchecked claims; then the evidence speaks for itself.
    why = no_claims(str(raw.get("why") or ""))[:240] or f"Built on this from your account: {unique[0]['line']}"
    if type_line := _type_proof(plan, kind):
        unique.insert(0, type_line)
    return {
        "line": line,
        "type": kind,
        "type_name": HOOK_NAMES.get(kind or "", "").split(" (")[0] or None,
        "why": why,
        "evidence": unique[:4],
    }


def _openings(
    raws: list, evidence: list[dict], plan: dict, creator: Creator, taken: set[str], own: list[str] | None = None
) -> list[dict]:
    out: list[dict] = []
    for raw in raws:
        o = _opening(raw, evidence, plan, creator, own)
        # A new test needs new words: an opening she has posted or turned down is not a variation.
        if o and not near_repeat(o["line"], taken) and not near_repeat(o["line"], {x["line"] for x in out}):
            out.append(o)
    return out


SIMILAR = 0.6  # wording this close to a line she has used is a repeat, not a new opening
SAME_START = 5  # nor is a line that opens with the same five words


def near_repeat(line: str, others) -> bool:
    """True if the line is the same as, or a light rewording of, any of the others."""
    mine = _plain(line)
    start = mine.split()[:SAME_START]
    for other in others:
        theirs = _plain(other)
        if not theirs:
            continue
        if mine == theirs:
            return True
        # Short lines differ by a word or two and still mean different things, so only compare longer ones.
        long_enough = min(len(mine.split()), len(theirs.split())) >= SAME_START
        if long_enough and SequenceMatcher(None, mine, theirs).ratio() >= SIMILAR:
            return True
        if len(start) == SAME_START and theirs.split()[:SAME_START] == start:
            return True
    return False


# Words that claim how something performed. The model never sees a number it could check them against,
# so a sentence that makes such a claim is dropped; the numbers we show do that job.
CLAIMS = re.compile(
    r"\b(strongest|best|most|top|highest|biggest|travell?ed|performed|performs|viral|popular|outperform\w*|"
    r"more views|did well|does well|worked best)\b",
    re.IGNORECASE,
)


def no_claims(text: str) -> str:
    """The text without any sentence that claims how something performed."""
    sentences = re.split(r"(?<=[.!?])\s+", " ".join((text or "").split()))
    return " ".join(x for x in sentences if x and not CLAIMS.search(x))


def lead_first(details: list[dict], lead: str | None) -> list[dict]:
    """The kind of opening that wins for her first (it is the one Home shows), the wildcard last."""
    if not lead:
        return details
    return sorted(details, key=lambda d: d.get("type") != lead)


# ---- what she turned down ----

FEEDBACK_KEEP = 120
FEEDBACK_IN_PROMPT = 12
WHAT = ("opening", "clip", "caption", "pick", "idea")


def record_feedback(
    creator: Creator,
    what: str,
    line: str,
    reason: str,
    now: datetime | None = None,
    *,
    liked: bool = False,
    card: str | None = None,
    traits: dict | None = None,
) -> dict:
    """Remember something she turned down (or, with liked, chose to make), and why in her own words.

    Both sides teach her taste: what she passes on becomes a rule to avoid, what she keeps a
    direction to lean towards."""
    now = now or datetime.now(UTC)
    item = {
        "what": what if what in WHAT else "pick",
        "line": " ".join(line.split())[:300],
        "reason": " ".join((reason or "").split())[:300],
        "day": now.date().isoformat(),
        "liked": bool(liked),
    }
    if card:
        item["card"] = card
    if traits:
        item["traits"] = {k: v for k, v in traits.items() if v}
    creator.today_feedback = ([*(creator.today_feedback or []), item])[-FEEDBACK_KEEP:]
    return item


def feedback_for_prompt(creator: Creator) -> list[dict]:
    """What she turned down, most recent last."""
    return [
        {"what": f["what"], "line": f["line"], "reason": f["reason"]}
        for f in (creator.today_feedback or [])
        if not f.get("liked") and (f.get("reason") or f.get("line"))
    ][-FEEDBACK_IN_PROMPT:]


def likes_for_prompt(creator: Creator) -> list[dict]:
    """What she chose to make, most recent last."""
    return [
        {"what": f["what"], "line": f["line"], "traits": f.get("traits") or {}}
        for f in (creator.today_feedback or [])
        if f.get("liked") and f.get("line")
    ][-FEEDBACK_IN_PROMPT:]


def replace_opening(
    session: Session, creator: Creator, model: ModelClient, *, line: str, reason: str, current: list[str]
) -> dict | None:
    """She turned one opening down: remember why, and write one in its place that avoids the same miss."""
    from app.services.nextup import gather

    record_feedback(creator, "opening", line, reason)
    evidence, weak, used = gather(session, creator)
    evidence = evidence[:MAX_EVIDENCE]
    plan = opening_plan(session, creator)
    clip = (creator.today or {}).get("clip") or {}
    found, _ = logged_call(
        session,
        model,
        "today",
        {"creator_id": str(creator.id), "replace": True},
        "today_opening",
        creator_id=creator.id,
        clip={k: clip.get(k) for k in ("shows", "about", "format", "seconds")},
        examples=_caption_examples(session, creator)[0],
        evidence=[{"kind": e["kind"], "line": e["line"], "detail": e["detail"]} for e in evidence],
        hooks=plan,
        voice=(creator.working or {}).get("voice") or {},
        keep=[c for c in current if c != line],
        rejected=feedback_for_prompt(creator),
        liked=likes_for_prompt(creator),
        n=3,
    )
    taken = {_plain(h) for h in used + current} | {
        _plain(f["line"]) for f in creator.today_feedback or [] if f.get("line")
    }
    options = _openings(found or [], evidence, plan, creator, taken, _own_captions(session, creator))
    if not options:
        session.flush()
        return None
    new = options[0]
    today = dict(creator.today or {})
    if line in (today.get("openings") or []):
        i = today["openings"].index(line)
        today["openings"] = [*today["openings"][:i], new["line"], *today["openings"][i + 1 :]]
        details = list(today.get("opening_details") or [])
        if i < len(details):
            details[i] = new
        today["opening_details"] = details
        creator.today = today
    session.flush()
    return new


def summary(plan: dict, clip: dict) -> str:
    """The one plain sentence that opens "why we suggest this", built only from our own numbers:
    the kind of opening that wins for this creator, else the clip, else the subject that travels."""
    res = plan.get("results") or []
    if plan.get("lead_type") and len(res) >= 2 and res[1]["usual_views"] > 0:
        more = round((res[0]["usual_views"] / res[1]["usual_views"] - 1) * 20) * 5
        name = LABEL_PLURAL[res[0]["type"]]
        return f"Your {name} get about {more}% more views than your other kinds of opening."
    if clip.get("times_usual", 0) >= 1.2:
        return f"This clip got about {clip['times_usual']:g}x your usual views, so it's worth new words."
    for s in plan.get("subjects") or []:
        if (s.get("lift") or 0) >= 1.2:
            return f"Reels about {s['label']} get about {s['lift']:g}x your usual views."
    return f"It's footage we've watched, with {VERSIONS} different openings so you learn which words work."


def pick(session: Session, creator: Creator, model: ModelClient, now: datetime | None = None) -> dict | None:
    """Choose today's one thing to make, and store it on the creator."""
    from app.services.nextup import gather

    now = now or datetime.now(UTC)
    footage = clips(session, creator)
    evidence, weak, used = gather(session, creator)
    if not footage or not evidence:
        return None
    evidence = evidence[:MAX_EVIDENCE]
    before = (creator.today or {}).get("history") or []
    # A pick that was rebuilt before she ever saw it says nothing about what she wants: it gives way
    # to this one instead of counting against its clip. Only what she saw, or turned down, steers.
    if before and not before[-1].get("seen") and before[-1].get("day") == now.date().isoformat():
        before = before[:-1]
    shown = [h for h in before if h.get("seen")][-REMEMBER:]
    recent_clips = [h.get("post_id") for h in shown]
    recent_lines = [h.get("first_line") for h in shown if h.get("first_line")]
    # Prefer footage not suggested lately, but never run out of footage to offer.
    fresh = [c for c in footage if c["post_id"] not in recent_clips] or footage
    examples, usual_length = _caption_examples(session, creator)
    about = creator.onboarding or {}
    plan = opening_plan(session, creator)
    found, _ = logged_call(
        session,
        model,
        "today",
        {"creator_id": str(creator.id), "clips": len(fresh), "evidence": len(evidence)},
        "today_pick",
        creator_id=creator.id,
        clips=[{k: c[k] for k in CLIP_FIELDS} for c in fresh],
        hooks=plan,
        evidence=[{"kind": e["kind"], "line": e["line"], "detail": e["detail"]} for e in evidence],
        avoid=weak + recent_lines,
        rejected=feedback_for_prompt(creator),
        liked=likes_for_prompt(creator),
        voice=(creator.working or {}).get("voice") or {},
        examples=examples,
        usual_length=usual_length,
        viewer=about.get("viewer") or "",
        goal=creator.goal.value,
        style=about.get("text_style") or "",
        n=VERSIONS,
    )
    found = found or {}
    idx = found.get("clip")
    if not isinstance(idx, int) or not 0 <= idx < len(fresh):
        idx = 0
    clip = fresh[idx]

    taken = {_plain(h) for h in used} | {_plain(f["line"]) for f in creator.today_feedback or [] if f.get("line")}
    own = _own_captions(session, creator)
    details = _openings(found.get("openings") or [], evidence, plan, creator, taken, own)
    openings = [d["line"] for d in details]
    caption, _ = guard_numbers((found.get("caption") or "").strip(), own)
    if len(openings) < 2 or not caption:
        return None
    details = lead_first(details, plan["lead_type"])[:VERSIONS]
    openings = [d["line"] for d in details]

    based = [i for i in found.get("based_on") or [] if isinstance(i, int) and 0 <= i < len(evidence)]
    based = list(dict.fromkeys(based))[:3] or [0]
    style = found.get("style") if found.get("style") in STYLES else (about.get("text_style") or "classic")
    if style not in STYLES:
        style = "classic"

    # The reasons, in our words and with our numbers: the clip itself first, then the evidence.
    reasons = [
        {
            "kind": "clip",
            "line": (
                f"This clip got {clip['views']:,} views, about {clip['times_usual']:g}x your usual reel."
                if clip["times_usual"] >= 1.2
                else f"We’ve watched this clip and it suits words on screen. It got {clip['views']:,} views."
            ),
            "reels": [],
            "comments": [],
        }
    ]
    if hook := _hook_line(plan):
        reasons.append({"kind": "hooks", "line": hook, "reels": [], "comments": []})
    for i in based:
        e = evidence[i]
        reasons.append({"kind": e["kind"], "line": e["line"], "reels": e["reels"], "comments": e["comments"]})

    out = {
        "headline": (found.get("headline") or "").strip()[:140] or f"New words on your best clip, {len(openings)} ways",
        "summary": summary(plan, clip),
        "why": no_claims(found.get("why") or "")[:600],
        "clip": clip,
        "openings": openings,
        "opening_details": details,
        "style": style,
        "style_name": STYLE_NAMES[style],
        "style_why": (found.get("style_why") or "").strip()[:240],
        "caption": caption,
        "versions": len(openings),
        "reasons": reasons,
        "other_clips": [c for c in footage if c["post_id"] != clip["post_id"]][:5],
        "made_at": now.isoformat(),
        "day": now.date().isoformat(),
        "started_test_id": None,
        "history": (before + [{"post_id": clip["post_id"], "first_line": openings[0], "day": now.date().isoformat()}])[
            -20:
        ],
    }
    creator.today = out
    session.flush()
    return out


def mark_seen(creator: Creator) -> bool:
    """Note that she has been shown the current pick, so it counts when choosing the next one.
    True if this changed anything (the caller commits)."""
    today = creator.today or {}
    history = today.get("history") or []
    if not today.get("headline") or not history or history[-1].get("seen"):
        return False
    creator.today = {**today, "history": history[:-1] + [{**history[-1], "seen": True}]}
    return True


def public(today: dict | None) -> dict | None:
    """What the app shows: the stored pick without its history."""
    if not today or not today.get("headline"):
        return None
    return {k: v for k, v in today.items() if k != "history"}


def claim_refresh(creator: Creator, now: datetime | None = None) -> bool:
    """True once a day per creator while today's pick is missing: the caller should queue one.

    Marks the attempt, so a creator without enough watched reels costs one model call a day at
    most, however often they open Home."""
    now = now or datetime.now(UTC)
    day = now.date().isoformat()
    today = creator.today or {}
    if not is_stale(today, now) or today.get("tried_day") == day:
        return False
    creator.today = {**today, "tried_day": day}
    return True


def is_stale(today: dict | None, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    return not today or today.get("day") != now.date().isoformat()
