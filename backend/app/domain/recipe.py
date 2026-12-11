"""Versioned variant recipe: exactly what a variant is made of.

Recipes are what the verdict engine uses to separate the effect of each element, and what
later makes cross-creator comparison possible, so the schema is checked in code and versioned.
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field, model_validator

RECIPE_VERSION = 1


class Recipe(BaseModel):
    version: Literal[1] = RECIPE_VERSION
    format: Literal["light", "full"]

    # Full format
    opener_clip_id: uuid.UUID | None = None
    core_clip_id: uuid.UUID | None = None
    ending_clip_id: uuid.UUID | None = None
    cutaway_clip_ids: list[uuid.UUID] = Field(default_factory=list)

    # Light format
    light_clip_id: uuid.UUID | None = None

    hook_text: str = ""  # on-screen text
    # How the hook is drawn. Kept the same across an ordinary test so style is never what differs;
    # a test that answers a creator's question about the look varies one of these on purpose.
    text_style: Literal["classic", "label", "shade"] = "classic"
    font: Literal["plain", "bold", "serif", "typewriter", "handwritten"] = "plain"
    caption: str = ""

    # Cosmetic tweaks allowed only on re-rolls (mirror, crop, font).
    cosmetic: dict[str, str | bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_shape(self) -> Recipe:
        if self.format == "full":
            missing = [n for n in ("opener_clip_id", "core_clip_id", "ending_clip_id") if getattr(self, n) is None]
            if missing:
                raise ValueError(f"full-format recipe missing {', '.join(missing)}")
        elif self.light_clip_id is None:
            raise ValueError("light-format recipe needs light_clip_id")
        return self

    def elements(self) -> dict[str, str]:
        """The elements a test varies, keyed by element type. Used for element effects."""
        if self.format == "full":
            out = {
                "opener": str(self.opener_clip_id),
                "ending": str(self.ending_clip_id),
                "structure": ",".join(str(c) for c in self.cutaway_clip_ids),
            }
        else:
            out = {"clip": str(self.light_clip_id)}
        out["hook"] = self.hook_text.strip().lower()
        # The look only counts when there are words to look at. In an ordinary test it is the same
        # on every version, so it never shows up as an effect.
        if out["hook"]:
            out["style"] = self.text_style
            out["font"] = self.font
        return out

    def meaning_key(self) -> tuple:
        """What makes a variant a distinct test. Captions and cosmetic tweaks do not count."""
        e = self.elements()
        look = (e.get("style", ""), e.get("font", ""))
        if self.format == "full":
            return ("full", e["opener"], e["structure"], e["ending"], e["hook"], *look)
        return ("light", e["clip"], e["hook"], *look)
