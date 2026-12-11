"""Questions a creator asks about their own reels: "does a white background do better than none?",
"which font is best at getting followers?".

A question is read into a comparison: one trait (text background, font, kind of opening...), the
values being compared, and what "better" means. It is answered first from the creator's past
reels, with the evidence and an honest confidence. Past reels differ in many ways at once, so that
answer is only ever a hint. Where the app can change the thing asked about on a reel she has
already posted (the background behind the words, the font), it offers a test that changes only
that, run as trial reels like any other. When the test's verdict is released, its result becomes
the answer and her default look follows the winner.
"""

from __future__ import annotations

import random
import statistics
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import looks
from app.domain.tags import NOT_A_VALUE
from app.domain.verdict import LEAD_METRIC_FOR_GOAL, lead_value
from app.integrations.model_client import ModelClient, logged_call
from app.models import Creator, IgAccount, LeadMetric, Post, Question, TagSet, Test, Verdict, VerdictCall

# What a question can compare. "watched" traits can only be read from reels the model watched.
TRAITS: dict[str, dict] = {
    "text_background": {
        "name": "background behind the words",
        "values": looks.SHORT_BACKGROUND,
        "watched": True,
    },
    "text_font": {"name": "font", "values": looks.SHORT_FONT, "watched": True},
    "text_position": {
        "name": "where the words sit",
        "values": {"top": "Words at the top", "middle": "Words in the middle", "bottom": "Words at the bottom"},
        "watched": True,
    },
    "hook_type": {
        "name": "kind of opening",
        "values": {
            "question": "Opening with a question",
            "claim": "Opening with a bold claim",
            "named_concept": "Opening by naming a thing",
            "story_opener": "Opening with a story",
        },
        "watched": False,
    },
    "format": {
        "name": "way of shooting",
        "values": {
            "clip_with_text": "Clip with words on screen",
            "talking_to_camera": "Talking to camera",
            "voiceover": "Voice over a clip",
        },
        "watched": False,
    },
    "sound": {
        "name": "sound",
        "values": {"music": "Music", "voice": "Your voice", "ambient": "Natural sound", "mixed": "Voice and music"},
        "watched": False,
    },
    "call_to_action": {
        "name": "what you ask for at the end",
        "values": {
            "follow": "Asking for a follow",
            "comment": "Asking for a comment",
            "share": "Asking for a share",
            "save": "Asking for a save",
        },
        "watched": False,
    },
    "length": {
        "name": "length",
        "values": {"short": "Under 10 seconds", "medium": "10 to 30 seconds", "long": "Over 30 seconds"},
        "watched": False,
    },
}

# What "better" can mean. Instagram does not say which reel brought a follower, so a question
# about followers is answered on shares per reach, the app's measure for growth, and says so.
MEASURES: dict[str, dict] = {
    "usual": {"name": "the creator's usual measure for their goal"},
    "views": {"name": "views"},
    "shares": {"name": "shares per person reached"},
    "saves": {"name": "saves per person reached"},
    "watch": {"name": "how much of the reel people watched"},
    "follows": {"name": "getting new followers"},
}
MEASURE_METRIC = {
    "shares": LeadMetric.SHARES_PER_REACH,
    "saves": LeadMetric.SAVES_PER_REACH,
    "watch": LeadMetric.WATCH_SHARE,
    "follows": LeadMetric.SHARES_PER_REACH,
}
FOLLOWS_NOTE = (
    "Instagram doesn't say which reel brought each new follower, so this uses shares per person reached: "
    "shares are how a reel reaches people who don't follow you yet, which is where new followers come from."
)

# What the app can change on a reel that is already posted, so a test can settle the question.
TESTABLE = {"text_background": "style", "text_font": "font"}
MAX_LOOKS = 5
MAX_VERSIONS = 6

MIN_SIDE = 3  # reels a side needs before it is compared at all
MIN_CLEAR = 5  # reels each side needs before a difference can be called clear
SPARSE = 0.75  # below this share of reels with any result, compare views instead
SHUFFLES = 2000

CONFIDENCE_LABELS = {
    "clear": "A clear lead",
    "hint": "A hint",
    "even": "No real difference",
    "too_few": "Not enough reels yet",
}
CAVEAT = (
    "These reels differ in more than this one thing (the subject, the day, the opening), so treat it as a "
    "hint, not proof. A test that changes only this settles it."
)
EXAMPLES = [
    "Do words on a white background do better than words with no background?",
    "Which font is best at getting new followers?",
    "Do my reels with a question as the opening get more shares?",
    "Do shorter reels get more views?",
]


class QuestionError(Exception):
    pass


# --- Reading the question ------------------------------------------------------------------------------


def _catalogue() -> list[dict]:
    return [{"key": k, "name": t["name"], "values": t["values"]} for k, t in TRAITS.items()]


def read(session: Session, creator: Creator, text: str, model: ModelClient) -> dict:
    """What the question compares: {trait, sides, measure, restated}. trait is None when it
    compares nothing we can see on a reel."""
    out, _ = logged_call(
        session,
        model,
        "question",
        {"creator_id": str(creator.id)},
        "read_question",
        creator_id=creator.id,
        question=text,
        traits=_catalogue(),
        measures=[{"key": k, "name": m["name"]} for k, m in MEASURES.items()],
    )
    out = out or {}
    trait = out.get("trait") if out.get("trait") in TRAITS else None
    values = TRAITS[trait]["values"] if trait else {}
    sides = list(dict.fromkeys(v for v in out.get("sides") or [] if v in values))
    # One side named on its own ("does a white background work?") is compared with everything else.
    measure = out.get("measure") if out.get("measure") in MEASURES else "usual"
    return {
        "trait": trait,
        "sides": sides,
        "measure": measure,
        "restated": (out.get("restated") or "").strip()[:120],
    }


# --- Answering from past reels -------------------------------------------------------------------------


def _length_bucket(seconds: float | None) -> str | None:
    if not seconds:
        return None
    return "short" if seconds < 10 else "medium" if seconds <= 30 else "long"


def _trait_value(trait: str, tags: dict, post: Post) -> str | None:
    if trait == "length":
        return _length_bucket(post.duration_s or tags.get("length_s"))
    value = tags.get(trait)
    return None if value in NOT_A_VALUE else value


def _metric_for(creator: Creator, measure: str) -> tuple[str, LeadMetric | None]:
    """The measure's own name and the rate behind it (None for views)."""
    if measure == "views":
        return "views", None
    if measure == "usual":
        metric = LEAD_METRIC_FOR_GOAL[creator.goal]
        return {LeadMetric.SHARES_PER_REACH: "shares", LeadMetric.SAVES_PER_REACH: "saves"}.get(metric, "watch"), metric
    return ("shares" if measure == "follows" else measure), MEASURE_METRIC[measure]


def _reels(session: Session, creator: Creator, trait: str) -> list[tuple[Post, str, object]]:
    """Every reel with a value for the trait, its value and its latest reading."""
    from app.services.verdicts import _snapshot

    watched_only = TRAITS[trait]["watched"]
    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == creator.id).scalar_subquery()
    rows = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids))):
        ts = session.scalars(
            select(TagSet)
            .where(TagSet.post_id == post.id)
            .order_by((TagSet.source == "video").desc(), TagSet.created_at.desc())
        ).first()
        tags = (ts.tags if ts else None) or {}
        # The look of the words is only known from reels we watched, or versions we drew ourselves.
        if watched_only and not (ts and (ts.source == "video" or post.variant_id)):
            continue
        value = _trait_value(trait, tags, post)
        if value is None:
            continue
        snap = _snapshot(session, post)
        if snap is None:
            continue
        rows.append((post, value, snap))
    # Trials go to strangers and are read separately whenever there are enough ordinary reels.
    main = [r for r in rows if not r[0].is_trial]
    return main if len(main) >= 2 * MIN_SIDE else rows


def _value(metric: LeadMetric | None, snap, post: Post) -> float | None:
    if metric is None:
        return float(snap.views) if snap.views is not None else None
    return lead_value(
        metric,
        reach=snap.reach,
        shares=snap.shares,
        saves=snap.saves,
        avg_watch_time_ms=snap.avg_watch_time_ms,
        duration_s=post.duration_s,
    )


def _shown(word: str, value: float) -> str:
    if word == "views":
        return f"{round(value):,} views"
    if word == "watch":
        return f"{value * 100:.0f}% watched"
    per = value * 1000
    return f"{per:.1f} {word} per 1,000 reached".replace(".0 ", " ")


def _ranks(values: list[float]) -> list[float]:
    """Each value's rank among all of them, ties sharing the average rank."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def _differs(best: list[float], other: list[float], seed: str) -> float:
    """How often shuffling the reels between the two sides puts the first side at least this far
    ahead: the chance the gap is luck. Reels are compared by rank, so one viral reel cannot carry
    a side on its own."""
    ranks = _ranks(best + other)
    n = len(best)

    def lead(r: list[float]) -> float:
        return sum(r[:n]) / n - sum(r[n:]) / len(other)

    real = lead(ranks)
    rng = random.Random(seed)
    hits = 0
    for _ in range(SHUFFLES):
        rng.shuffle(ranks)
        if lead(ranks) >= real - 1e-9:
            hits += 1
    return (hits + 1) / (SHUFFLES + 1)


def answer(session: Session, creator: Creator, reading: dict) -> dict:
    """The answer from past reels: each side's typical result, a few examples, and how sure we are."""
    trait = reading["trait"]
    word, metric = _metric_for(creator, reading["measure"])
    note = FOLLOWS_NOTE if reading["measure"] == "follows" else None
    rows = [(p, v, s, _value(metric, s, p)) for p, v, s in _reels(session, creator, trait)]
    rows = [r for r in rows if r[3] is not None]
    # A small account often has no shares or saves on most reels; views are the honest read then.
    if metric is not None and metric is not LeadMetric.WATCH_SHARE and rows:
        if sum(1 for r in rows if r[3] > 0) < SPARSE * len(rows):
            word, metric = "views", None
            note = f"Most of your reels have no {word_for(reading)} yet, so this compares views instead." + (
                f" {FOLLOWS_NOTE}" if reading["measure"] == "follows" else ""
            )
            rows = [(p, v, s, float(s.views)) for p, v, s, _ in rows if s.views is not None]

    values = TRAITS[trait]["values"]
    sides_asked = reading["sides"]
    groups: dict[str, list[tuple[Post, float]]] = {}
    for post, value, _snap, val in rows:
        if value not in values:
            continue
        if len(sides_asked) == 1 and value != sides_asked[0]:
            value = "_rest"  # one side asked about, against everything else
        elif len(sides_asked) >= 2 and value not in sides_asked:
            continue
        groups.setdefault(value, []).append((post, val))

    def label(v: str) -> str:
        return "Everything else" if v == "_rest" else values[v]

    order = sides_asked if len(sides_asked) >= 2 else ([sides_asked[0], "_rest"] if sides_asked else list(values))
    sides = []
    for v in order:
        items = groups.get(v, [])
        typical = statistics.median(x for _, x in items) if items else None
        top = sorted(items, key=lambda r: r[1], reverse=True)[:3]
        sides.append(
            {
                "value": v,
                "label": label(v),
                "reels": len(items),
                "typical": typical,
                "typical_text": _shown(word, typical) if typical is not None else None,
                "examples": [
                    {
                        "post_id": str(p.id),
                        "caption": (p.caption or "").strip().split("\n")[0][:70] or None,
                        "thumbnail_url": p.thumbnail_url,
                        "permalink": p.permalink,
                        "result": _shown(word, x),
                    }
                    for p, x in top
                ],
            }
        )
    # Sides with no reels at all are left out unless the creator named them.
    sides = [s for s in sides if s["reels"] or s["value"] in sides_asked]
    enough = sorted((s for s in sides if s["reels"] >= MIN_SIDE), key=lambda s: s["typical"], reverse=True)

    out = {
        "measure": word,
        "note": note,
        "sides": sides,
        "reels_read": sum(s["reels"] for s in sides),
        "watched_only": TRAITS[trait]["watched"],
        "best": None,
        "caveat": None,
        "read_at": datetime.now(UTC).isoformat(),
    }
    what = TRAITS[trait]["name"]
    if len(enough) < 2:
        thin = ", ".join(f"{s['label'].lower()} on {s['reels']}" for s in sides) or "none of them yet"
        seen = "watched " if TRAITS[trait]["watched"] else ""
        out |= {
            "confidence": "too_few",
            "line": (
                f"Not enough of your {seen}reels to compare the {what} yet. "
                f"We need at least {MIN_SIDE} reels on each side, and so far we've seen {thin}."
            ),
        }
        out["confidence_label"] = CONFIDENCE_LABELS[out["confidence"]]
        return out

    best, runner = enough[0], enough[1]
    b_vals = [x for _, x in groups[best["value"]]]
    r_vals = [x for _, x in groups[runner["value"]]]
    # Picking the best of several sides makes a gap likelier by luck, so the chance is scaled up.
    luck = min(1.0, _differs(b_vals, r_vals, f"{creator.id}:{trait}") * (len(enough) - 1))
    times = best["typical"] / runner["typical"] if runner["typical"] else None
    gap = f"about {times:.1f}x the {word}" if times and times >= 1.05 else f"a little more {word}"
    count = f"{best['reels']} reels against {runner['reels']}"
    if luck < 0.05 and min(best["reels"], runner["reels"]) >= MIN_CLEAR and (times is None or times >= 1.15):
        confidence = "clear"
        line = f"{best['label']} has done clearly better on your reels: {gap} of {runner['label'].lower()} ({count})."
    elif luck < 0.25 and (times is None or times >= 1.1):
        confidence = "hint"
        line = (
            f"{best['label']} has done a bit better on your reels, {gap} of {runner['label'].lower()} "
            f"({count}), but it could still be luck."
        )
    else:
        confidence = "even"
        line = (
            f"No real difference so far: {best['label'].lower()} and {runner['label'].lower()} have done about "
            f"the same on your reels ({count})."
        )
    out |= {
        "confidence": confidence,
        "confidence_label": CONFIDENCE_LABELS[confidence],
        "line": line,
        "best": best["value"] if confidence != "even" else None,
        "caveat": CAVEAT,
        "chance_of_luck": round(luck, 3),
    }
    return out


def word_for(reading: dict) -> str:
    return {"shares": "shares", "saves": "saves", "follows": "shares"}.get(reading["measure"], "shares or saves")


# --- Settling it with a test ---------------------------------------------------------------------------


def looks_to_test(reading: dict) -> tuple[str | None, list[str]]:
    """The recipe factor and the looks a test would compare, or (None, []) when the app cannot draw them."""
    trait = reading.get("trait")
    factor = TESTABLE.get(trait or "")
    if factor is None:
        return None, []
    if factor == "style":
        drawable = [v for v in reading["sides"] if v in looks.BACKGROUND_STYLE]
        if len(reading["sides"]) == 1 and drawable:  # one look against the usual plain words
            drawable = list(dict.fromkeys(drawable + (["no_box"] if drawable[0] != "no_box" else ["white_box"])))
        if len(drawable) < 2:
            drawable = ["no_box", "white_box", "dark_box"] if not reading["sides"] else ["no_box", "white_box"]
        return "style", [looks.BACKGROUND_STYLE[v] for v in drawable][:MAX_LOOKS]
    chosen = [v for v in reading["sides"] if v in looks.SHORT_FONT]
    if len(reading["sides"]) == 1 and chosen:
        chosen = list(dict.fromkeys(chosen + (["plain"] if chosen[0] != "plain" else ["bold"])))
    if len(chosen) < 2:
        chosen = list(looks.SHORT_FONT)
    return "font", chosen[:MAX_LOOKS]


def _look_label(factor: str, value: str) -> str:
    return looks.SHORT_BACKGROUND[looks.STYLE_BACKGROUND[value]] if factor == "style" else looks.SHORT_FONT[value]


def offer(session: Session, creator: Creator, reading: dict) -> dict:
    """Whether a test can settle this, what it would compare, and which reels it could use."""
    factor, chosen = looks_to_test(reading)
    if factor is None:
        trait = reading.get("trait")
        why = (
            "Try this today already tests openings against each other: pick one there and the results will "
            "tell you which kind works."
            if trait == "hook_type"
            else "The app can only change the words on screen of a reel you've already posted, so this one needs "
            "filming both ways. Make one of each, post them a few days apart at the same time, and ask again."
        )
        return {"possible": False, "why_not": why}
    from app.services import today

    footage = today.clips(session, creator)

    # Footage with no words of its own already on it shows the look being tested most cleanly.
    def plain_first(c: dict) -> bool:
        ts = session.scalars(
            select(TagSet).where(TagSet.post_id == c["post_id"]).order_by(TagSet.created_at.desc())
        ).first()
        return ((ts.tags if ts else {}) or {}).get("text_background") != "no_text"

    footage = sorted(footage, key=plain_first)
    hooks = 2 if len(chosen) <= MAX_VERSIONS // 2 else 1
    return {
        "possible": bool(footage),
        "why_not": None if footage else "We need at least one reel we've watched to use as footage.",
        "factor": factor,
        "looks": [{"value": v, "label": _look_label(factor, v)} for v in chosen],
        "openings": hooks,
        "versions": hooks * len(chosen),
        "reels": [
            {
                "post_id": c["post_id"],
                "label": c.get("about") or c.get("shows") or c.get("first_line") or "One of your reels",
                "thumbnail_url": c.get("thumbnail_url"),
                "views": c.get("views"),
            }
            for c in footage[:4]
        ],
    }


def start_test(
    session: Session, creator: Creator, q: Question, post: Post, ig, token: str, storage, model: ModelClient
):
    """A test on one of her reels that changes only the look asked about, on one or two openings."""
    from app.services import remix

    if q.status in ("testing",) and q.test_id:
        raise QuestionError("This question already has a test running.")
    factor, chosen = looks_to_test(q.reading)
    if factor is None:
        raise QuestionError("The app can't test this on a reel you've already posted.")
    n_hooks = 2 if len(chosen) <= MAX_VERSIONS // 2 else 1
    test, variants = remix.start(
        session, creator, post, ig, token, storage, model,
        n_hooks=n_hooks, caption=post.caption or "", vary={factor: chosen},
        idea=f"Question: {q.reading.get('restated') or q.text}"[:200],
    )  # fmt: skip
    q.test_id = test.id
    q.status = "testing"
    session.flush()
    return test, variants


def settle(session: Session, test: Test, verdict: Verdict) -> Question | None:
    """When a question's test has a released verdict, its result becomes the answer. A clear winner
    also becomes her default look, so Try this today and later tests draw words that way."""
    q = session.scalar(select(Question).where(Question.test_id == test.id))
    if q is None:
        return None
    factor, _ = looks_to_test(q.reading)
    effects = [e for e in (verdict.evidence or {}).get("element_effects", []) if e.get("element_type") == factor]
    won = [e for e in (verdict.evidence or {}).get("winning_elements", []) if e.get("element_type") == factor]
    if verdict.call == VerdictCall.WINNER and won:
        best = won[0]["level"]
        line = f"{_look_label(factor, best)} won: it beat the other looks by more than your normal ups and downs."
        creator = session.get(Creator, q.creator_id)
        key = "text_style" if factor == "style" else "font"
        creator.onboarding = {**(creator.onboarding or {}), key: best}
        outcome = "winner"
    else:
        best = max(effects, key=lambda e: e.get("effect_in_spreads", 0))["level"] if effects else None
        line = (
            "No look stood out in the test: they did about the same, so use whichever you like."
            if verdict.call != VerdictCall.KEEP_TESTING
            else "No clear winner yet. The looks were close, so another round would tell them apart."
        )
        outcome = "no_winner"
    q.result = {
        "outcome": outcome,
        "line": line,
        "best": best if outcome == "winner" else None,
        "best_label": _look_label(factor, best) if best and outcome == "winner" else None,
        "confidence": verdict.confidence.value,
        "settled_at": datetime.now(UTC).isoformat(),
    }
    q.status = "settled"
    session.flush()
    return q


# --- Asking ---------------------------------------------------------------------------------------------


def ask(session: Session, creator: Creator, text: str, model: ModelClient) -> Question:
    text = " ".join(text.split())
    if len(text) < 6:
        raise QuestionError("Ask a whole question, for example: " + EXAMPLES[0])
    reading = read(session, creator, text, model)
    status = "answered" if reading["trait"] else "unclear"
    q = Question(creator_id=creator.id, text=text, reading=reading, status=status)
    session.add(q)
    session.flush()
    return q


def view(session: Session, creator: Creator, q: Question) -> dict:
    """The question with a fresh answer from past reels (new reels count as they arrive)."""
    out = {
        "id": str(q.id),
        "text": q.text,
        "restated": q.reading.get("restated") or None,
        "status": q.status,
        "created_at": q.created_at,
        "test_id": str(q.test_id) if q.test_id else None,
        "result": q.result,
    }
    trait = q.reading.get("trait")
    if not trait:
        names = ", ".join(t["name"] for t in TRAITS.values())
        return out | {
            "answer": None,
            "offer": None,
            "unclear": (
                "We couldn't tell what to compare. Right now we can compare your reels on: "
                f"{names}. Try asking about one of those."
            ),
        }
    return out | {
        "about": TRAITS[trait]["name"],
        "answer": answer(session, creator, q.reading),
        "offer": offer(session, creator, q.reading) if q.status in ("answered", "settled") else None,
        "unclear": None,
    }
