"""One internal interface for every AI model call.

AI writes and labels; it never makes the verdict. Every call is logged to model_call with
its prompt version so a poor brief or label can be traced. Gemini is the starting provider;
FakeModelClient lets the whole loop run offline and in tests.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.tags import VOCABULARY, VOCABULARY_VERSION, validate_tags
from app.models import ModelCall

PROMPT_VERSIONS = {
    "brief": "brief-v2",
    "copy": "copy-v1",
    "tag": f"tag-v3-vocab{VOCABULARY_VERSION}",
    "comment_groups": "comments-v2",
    "comment_themes": "themes-v2",
    "remix_hooks": "remix-v1",
    "verdict_wording": "verdict-words-v1",
    "audience_expand": "audience-v2",
    "more_options": "options-v1",
    "creative_audit": "creative-v1",
    "next_reels": "next-v2",
    "group_topics": "topics-v2",
    "voice_profile": "voice-v1",
    "content_plan": "plan-v2",
    "today": "today-v4",
    "question": "question-v1",
}


@dataclass
class ModelResult:
    output: Any
    provider: str
    model: str
    cost_usd: float | None = None
    usage: dict = field(default_factory=dict)  # token counts, when the provider reports them


class ModelClient(Protocol):
    provider: str

    def write_brief(
        self,
        *,
        concept: str,
        goal: str,
        mode: str,
        fmt: str,
        hypotheses: list[str],
        playbook: list[str],
        winner: dict | None = None,
    ) -> ModelResult: ...
    def draft_copy(self, *, concept: str, past_captions: list[str], n: int) -> ModelResult: ...
    def tag_video(self, *, video_path: str, caption: str) -> ModelResult: ...
    def group_comments(self, *, comments: list[str], hypotheses: list[str] = ()) -> ModelResult: ...
    def comment_themes(
        self, *, comments: list[str], existing_ideas: list[str] = (), previous: list[str] = ()
    ) -> ModelResult: ...
    def remix_hooks(
        self,
        *,
        summary: str,
        caption: str,
        original_hook: str,
        goal: str,
        hypotheses: list[str],
        notes: list[str],
        n: int,
    ) -> ModelResult: ...
    def more_options(
        self, *, kind: str, concept: str, current: str, voice: dict, nudge: str | None, n: int
    ) -> ModelResult: ...
    def word_verdict(self, *, evidence: dict) -> ModelResult: ...
    def creative_audit(self, *, reels: list[dict], viewer: str, goal: str) -> ModelResult: ...
    def group_topics(self, *, topics: list[str], n: int, previous: list[str] = ()) -> ModelResult: ...
    def voice_profile(self, *, strong: list[str], weak: list[str]) -> ModelResult: ...
    def content_plan(
        self, *, idea, first_line, fmt, why, voice, examples, usual_length, viewer, goal
    ) -> ModelResult: ...
    def next_reels(
        self,
        *,
        evidence: list[dict],
        avoid: list[str],
        viewer: str,
        page: str,
        goal: str,
        n: int,
        already: list[str] = (),
        rejected: list[dict] = (),
        liked: list[dict] = (),
    ) -> ModelResult: ...
    def expand_audience(self, *, viewer: str, feeling: str, captions: list[str] | None = None) -> ModelResult: ...
    def today_pick(
        self,
        *,
        clips,
        evidence,
        avoid,
        voice,
        examples,
        usual_length,
        viewer,
        goal,
        style,
        n,
        hooks=None,
        rejected=(),
        liked=(),
    ) -> ModelResult: ...
    def today_opening(
        self, *, clip, evidence, hooks, voice, keep, rejected, n, examples=(), liked=()
    ) -> ModelResult: ...
    def read_question(self, *, question: str, traits: list[dict], measures: list[dict]) -> ModelResult: ...


def input_fingerprint(purpose: str, *parts) -> str:
    """A short hash of everything a model call reads, plus its prompt version."""
    h = hashlib.sha256(PROMPT_VERSIONS[purpose].encode())
    for part in parts:
        h.update(b"\x1f")
        h.update(repr(part).encode())
    return h.hexdigest()[:32]


def same_as_last_call(session: Session, creator_id, purpose: str, fingerprint: str) -> bool:
    """True if the creator's most recent call for this purpose read exactly the same input.

    Lets background jobs skip a call whose answer cannot have changed, for example re-reading
    comments when no new ones have arrived."""
    last = session.scalar(
        select(ModelCall.input_refs)
        .where(ModelCall.creator_id == creator_id, ModelCall.purpose == purpose)
        .order_by(ModelCall.created_at.desc())
        .limit(1)
    )
    return bool(last) and last.get("fingerprint") == fingerprint


def logged_call(
    session: Session,
    client: ModelClient,
    purpose: str,
    input_refs: dict,
    fn_name: str,
    *,
    creator_id,
    test_id=None,
    **kwargs,
) -> tuple[Any, ModelCall]:
    """Run a client method and record it in model_call."""
    started = time.monotonic()
    result: ModelResult = getattr(client, fn_name)(**kwargs)
    row = ModelCall(
        creator_id=creator_id,
        purpose=purpose,
        provider=result.provider,
        model=result.model,
        prompt_version=PROMPT_VERSIONS[purpose],
        input_refs=input_refs,
        output={"output": result.output, "usage": result.usage},
        cost_usd=result.cost_usd,
        latency_ms=int((time.monotonic() - started) * 1000),
        test_id=test_id,
    )
    session.add(row)
    session.flush()
    return result.output, row


class FakeModelClient:
    """Deterministic stand-in. Output shapes match what the real client must return."""

    provider = "fake"
    model = "fake-1"

    def _r(self, out) -> ModelResult:
        return ModelResult(out, self.provider, self.model, 0.0)

    def write_brief(self, *, concept, goal, mode, fmt, hypotheses, playbook, winner=None):
        audience = hypotheses[0] if hypotheses else "your viewer"
        if mode == "stretch" and winner and fmt == "light":
            hook = winner.get("hook") or concept
            return self._r(
                {
                    "slots": [
                        {
                            "kind": "light_clip",
                            "position": 0,
                            "instruction": f"Film a new 5-10 second take on '{concept}', staying close to what won: "
                            f"\u201c{hook}\u201d. Change only the opening shot.",
                        }
                    ],
                    "hooks": [hook, f"{hook} (here's why)", f"Still true: {hook}"],
                }
            )
        if fmt == "light":
            return self._r(
                {
                    "slots": [
                        {
                            "kind": "light_clip",
                            "position": 0,
                            "instruction": f"Film 5-10 seconds that shows '{concept}' for {audience}. "
                            "Leave space at the top of the frame for on-screen text.",
                        }
                    ],
                    "hooks": [
                        f"Nobody tells you this about {concept}",
                        f"If you're {audience}, watch this",
                        f"The {concept} mistake I made for years",
                    ],
                }
            )
        openers = ["Open with a question", "Open with a bold claim", "Open mid-story"]
        endings = (
            ["Ask viewers to follow for part two", "Ask viewers to share with a friend"]
            if goal == "grow"
            else ["Point to the product", "Ask viewers to save this"]
            if goal == "sell"
            else ["Ask a question to answer in comments", "Ask viewers to follow"]
        )
        slots = [
            {"kind": "opener", "position": i, "instruction": f"{o} about '{concept}'."} for i, o in enumerate(openers)
        ]
        slots.append(
            {"kind": "core", "position": 0, "instruction": f"Explain '{concept}' to {audience} in 20-40 seconds."}
        )
        slots += [{"kind": "ending", "position": i, "instruction": e} for i, e in enumerate(endings)]
        slots += [
            {"kind": "cutaway", "position": i, "instruction": c}
            for i, c in enumerate(["A close-up of your hands or the object", "A reaction shot"])
        ]
        return self._r({"slots": slots, "hooks": [f"About {concept}"]})

    def draft_copy(self, *, concept, past_captions, n):
        return self._r([{"hook_text": f"{concept} #{i + 1}", "caption": f"{concept} (take {i + 1})"} for i in range(n)])

    def tag_video(self, *, video_path, caption):
        h = int(hashlib.sha256((video_path + caption).encode()).hexdigest(), 16)
        tags = {}
        for k, spec in VOCABULARY.items():
            if spec["type"] == "enum":
                tags[k] = spec["values"][h % len(spec["values"])]
            elif spec["type"] == "int":
                tags[k] = h % 12
            elif spec["type"] == "number":
                tags[k] = float(h % 60)
            else:
                tags[k] = caption[:40] if k in ("hook_text", "summary") else f"{k}-{h % 7}"
            h //= 7
        return self._r(validate_tags(tags))

    def group_comments(self, *, comments, hypotheses=()):
        family = ("toddler", "my son", "my daughter", "my kid", "my child", "my little")
        groups: dict[str, list[int]] = {}
        for i, c in enumerate(comments):
            low = c.lower()
            if any(k in low for k in family):
                groups.setdefault("parents describing their own child", []).append(i)
            elif "?" in c:
                groups.setdefault("people asking how to do it", []).append(i)
        out = []
        for label, idx in groups.items():
            text = (label + " " + " ".join(comments[i] for i in idx)).lower()
            match = None
            for h_i, h in enumerate(hypotheses):
                stems = {w[:6] for w in h.lower().split() if len(w) >= 6}
                if any(stem in text for stem in stems):
                    match = h_i
                    break
            out.append({"label": label, "comment_indexes": idx, "hypothesis_index": match})
        return self._r(out)

    def comment_themes(self, *, comments, existing_ideas=(), previous=()):
        asks = [i for i, c in enumerate(comments) if "?" in c]
        keys = ("please", "more of")
        wants = [i for i, c in enumerate(comments) if "?" not in c and any(k in c.lower() for k in keys)]
        out = []
        if asks:
            out.append(
                {
                    "kind": "question",
                    "label": "how to do it themselves",
                    "comment_indexes": asks,
                    "idea": "Answer the question you get most, step by step",
                }
            )
        if wants:
            out.append({"kind": "request", "label": "more of this", "comment_indexes": wants, "idea": ""})
        return self._r(out)

    def remix_hooks(self, *, summary, caption, original_hook, goal, hypotheses, notes, n):
        kinds = ["Why", "The truth about", "Nobody tells you about", "Stop scrolling:", "My honest take on"]
        return self._r([f"{kinds[i % len(kinds)]} {summary[:30]}" for i in range(n)])

    def more_options(self, *, kind, concept, current, voice, nudge, n):
        tone = f" ({nudge})" if nudge else ""
        if kind == "hook":
            starts = ["What if", "The truth about", "Nobody tells you:", "Stop scrolling.", "I was wrong about"]
            return self._r([f"{starts[i % len(starts)]} {concept[:34]}{tone}" for i in range(n)])
        return self._r([f"{concept}, take {i + 1}{tone}. Save this for later." for i in range(n)])

    def creative_audit(self, *, reels, viewer, goal):
        topics = [r.get("topic") or "" for r in reels]
        odd = [i for i, t in enumerate(topics) if t != topics[0]]
        issues = []
        if len(odd) >= 2:
            issues.append(
                {
                    "area": "message",
                    "finding": f"{len(odd)} of your reels are about something other than {topics[0]}.",
                    "reel_indexes": odd,
                    "fix": f"Make your next three reels about {topics[0]}.",
                }
            )
        return self._r({"about": f"Reels about {topics[0]}", "steady": ["You post to camera"], "issues": issues})

    def voice_profile(self, *, strong, weak):
        return self._r(
            {
                "sounds_like": "Short, plain and direct.",
                "keep": ["You open on the point"],
                "sharpen": [{"what": "Start with what happened to you", "why": f"{len(strong)} strong captions do"}],
            }
        )

    def content_plan(self, *, idea, first_line, fmt, why, voice, examples, usual_length, viewer, goal):
        return self._r(
            {
                "on_screen": [first_line, "Here is what changed"],
                "shots": [{"shot": f"You, close up, for: {idea[:40]}", "seconds": 7, "say": ""}],
                "caption": f"{idea} Tell me if this is you.",
                "caption_short": idea,
                "ask": "Ask them to comment",
                "sound": "Quiet music",
            }
        )

    def group_topics(self, *, topics, n, previous=()):
        groups: dict[str, list[int]] = {}
        for i, t in enumerate(topics):
            groups.setdefault(t.lower(), []).append(i)
        return self._r([{"label": k.capitalize(), "indexes": v} for k, v in list(groups.items())[:n]])

    def next_reels(self, *, evidence, avoid, viewer, page, goal, n, already=(), rejected=(), liked=()):
        return self._r(
            [
                {
                    "idea": f"A reel built on: {e['line'][:60]}",
                    "first_line": f"New opening {i + 1} for {viewer or 'you'}",
                    "format": "clip_with_text",
                    "based_on": i,
                }
                for i, e in enumerate(evidence[:n])
            ]
        )

    def today_opening(self, *, clip, evidence, hooks, voice, keep, rejected, n, examples=(), liked=()):
        why = rejected[-1]["reason"] if rejected else ""
        return self._r(
            [
                {"line": f"Another way in, take {i + 1}", "type": "story_opener", "based_on": [0], "why": why}
                for i in range(n)
            ]
        )

    def today_pick(
        self,
        *,
        clips,
        evidence,
        avoid,
        voice,
        examples,
        usual_length,
        viewer,
        goal,
        style,
        n,
        hooks=None,
        rejected=(),
        liked=(),
    ):
        about = (clips[0].get("about") or "this clip")[:40]
        return self._r(
            {
                "clip": 0,
                "based_on": [0, len(evidence) - 1],
                "headline": f"Put new words on your {about.lower()} clip and test {n} openings",
                "why": "This clip already travelled, and your comments ask about the same thing.",
                "openings": [
                    {
                        "line": [
                            f"Nobody tells you about {about.lower()}",
                            "The moment I knew it had to change",
                            "If this is your evening too, you're not alone",
                            "What I wish I'd known a year ago",
                            "Be honest: does yours do this?",
                        ][i % 5],
                        "type": "story_opener" if i else "question",
                        "based_on": [i % len(evidence)],
                        "uses": ["comments"] if i == 0 else [],
                        "why": "Rests on what your reels and comments show.",
                    }
                    for i in range(n)
                ],
                "style": style or "shade",
                "style_why": "The clip is busy, so a dark panel keeps the words readable.",
                "caption": f"{about}. [what happened next] Tell me if this is you.",
            }
        )

    # Words that point at each trait and side, for the stand-in's reading of a question.
    _TRAIT_WORDS = (
        ("text_font", ("font", "typeface", "lettering")),
        ("text_background", ("background", " bg", "box", "label", "highlight")),
        ("text_position", ("position", "top of", "bottom of", "middle of")),
        ("hook_type", ("hook", "opening", "first line", "question")),
        ("call_to_action", ("call to action", "cta", "ask people", "ending")),
        ("sound", ("music", "sound", "song", "audio")),
        ("format", ("talking", "voiceover", "voice over", "to camera")),
        ("length", ("long", "short", "length", "seconds")),
    )
    _SIDE_WORDS = {
        "text_background": (
            ("white_box", ("white",)),
            ("dark_box", ("dark", "black")),
            ("colour_box", ("colour", "color", "coloured", "colored")),
            ("no_box", ("without", "no bg", "no background", "no box", "plain text", "none")),
        ),
        "text_font": (
            ("bold", ("bold", "strong", "heavy")),
            ("serif", ("serif",)),
            ("typewriter", ("typewriter",)),
            ("handwritten", ("handwritten", "script", "handwriting")),
            ("plain", ("plain", "clean", "simple")),
        ),
    }

    def read_question(self, *, question, traits, measures):
        q = " " + question.lower()
        known = {t["key"]: t for t in traits}
        trait = next((k for k, words in self._TRAIT_WORDS if k in known and any(w in q for w in words)), "none")
        sides = [v for v, words in self._SIDE_WORDS.get(trait, ()) if any(w in q for w in words)]
        measure = "usual"
        for key, words in (("follows", ("follow",)), ("views", ("view", "reach")), ("shares", ("share",)),
                           ("saves", ("save",)), ("watch", ("watch",))):  # fmt: skip
            if any(w in q for w in words):
                measure = key
                break
        name = known[trait]["name"] if trait in known else ""
        return self._r({"trait": trait, "sides": sides, "measure": measure, "restated": f"Which {name} works best?"})

    def word_verdict(self, *, evidence):
        return self._r(f"{evidence.get('reason', '')} {evidence.get('next_step', '')}".strip())

    def expand_audience(self, *, viewer, feeling, captions=None):
        first = f"{viewer} who feel {feeling}" if feeling.strip() else f"{viewer} looking for quick wins"
        return self._r([first, f"{viewer} just starting out", f"{viewer} who have tried everything"])


def get_model_client() -> ModelClient:
    from app.config import get_settings

    s = get_settings()
    if s.model_mode == "fake":
        return FakeModelClient()
    from app.integrations.gemini import GeminiModelClient

    return GeminiModelClient(s.gemini_api_key, s.gemini_model)
