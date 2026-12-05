"""One internal interface for every AI model call.

AI writes and labels; it never makes the verdict. Every call is logged to model_call with
its prompt version so a poor brief or label can be traced. Gemini is the starting provider;
FakeModelClient lets the whole loop run offline and in tests.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.domain.tags import VOCABULARY, VOCABULARY_VERSION, validate_tags
from app.models import ModelCall

PROMPT_VERSIONS = {
    "brief": "brief-v1",
    "copy": "copy-v1",
    "tag": f"tag-v1-vocab{VOCABULARY_VERSION}",
    "comment_groups": "comments-v1",
    "verdict_wording": "verdict-words-v1",
    "audience_expand": "audience-v1",
}


@dataclass
class ModelResult:
    output: Any
    provider: str
    model: str
    cost_usd: float | None = None


class ModelClient(Protocol):
    provider: str

    def write_brief(
        self, *, concept: str, goal: str, mode: str, fmt: str, hypotheses: list[str], playbook: list[str]
    ) -> ModelResult: ...
    def draft_copy(self, *, concept: str, past_captions: list[str], n: int) -> ModelResult: ...
    def tag_video(self, *, video_path: str, caption: str) -> ModelResult: ...
    def group_comments(self, *, comments: list[str]) -> ModelResult: ...
    def word_verdict(self, *, evidence: dict) -> ModelResult: ...
    def expand_audience(self, *, viewer: str, feeling: str) -> ModelResult: ...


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
        output={"output": result.output},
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

    def write_brief(self, *, concept, goal, mode, fmt, hypotheses, playbook):
        audience = hypotheses[0] if hypotheses else "your viewer"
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
                tags[k] = caption[:40] if k == "hook_text" else f"{k}-{h % 7}"
            h //= 7
        return self._r(validate_tags(tags))

    def group_comments(self, *, comments):
        groups: dict[str, list[int]] = {}
        for i, c in enumerate(comments):
            key = "questions" if "?" in c else "personal stories" if " my " in f" {c.lower()} " else "other"
            groups.setdefault(key, []).append(i)
        return self._r([{"label": k, "comment_indexes": v} for k, v in groups.items()])

    def word_verdict(self, *, evidence):
        return self._r(f"{evidence.get('reason', '')} {evidence.get('next_step', '')}".strip())

    def expand_audience(self, *, viewer, feeling):
        return self._r(
            [f"{viewer} who feel {feeling}", f"{viewer} just starting out", f"{viewer} who have tried everything"]
        )


class GeminiModelClient:
    """Placeholder until a Gemini API key is available (paid tier, so data isn't used for training)."""

    provider = "gemini"

    def __init__(self, api_key: str):
        if not api_key:
            raise RuntimeError("CTP_GEMINI_API_KEY is not set")
        self.api_key = api_key

    def __getattr__(self, name):
        raise NotImplementedError(f"Gemini {name} is not wired up yet")


def get_model_client() -> ModelClient:
    from app.config import get_settings

    s = get_settings()
    if s.model_mode == "fake":
        return FakeModelClient()
    return GeminiModelClient(s.gemini_api_key)
