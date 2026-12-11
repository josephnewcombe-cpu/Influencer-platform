"""Content tag vocabulary. Versioned: changing it mid-stream breaks comparisons."""

VOCABULARY_VERSION = 3

# How on-screen words are drawn. "no_text" means the reel has no words on screen at all.
TEXT_BACKGROUNDS = ["no_box", "white_box", "dark_box", "colour_box", "no_text"]
TEXT_FONTS = ["plain", "bold", "serif", "typewriter", "handwritten", "no_text"]

VOCABULARY: dict[str, dict] = {
    "hook_type": {"type": "enum", "values": ["question", "claim", "named_concept", "story_opener", "other"]},
    "hook_text": {"type": "text"},
    "opening_visual": {"type": "text"},
    "topic": {"type": "text"},
    "audience_cue": {"type": "text"},
    "feeling": {"type": "text"},
    "format": {"type": "enum", "values": ["clip_with_text", "talking_to_camera", "voiceover", "other"]},
    "pace_cuts": {"type": "int"},
    "length_s": {"type": "number"},
    "sound": {"type": "enum", "values": ["music", "voice", "ambient", "mixed", "none"]},
    "call_to_action": {"type": "enum", "values": ["follow", "comment", "share", "save", "none"]},
    # Added in v2: what the reel is and what it is for.
    "summary": {"type": "text"},
    "intent": {"type": "text"},
    "objective": {"type": "enum", "values": ["grow", "sell", "brand", "community", "other"]},
    # Added in v3: how the words on screen look, so a creator can ask whether a look works.
    "text_background": {"type": "enum", "values": TEXT_BACKGROUNDS},
    "text_font": {"type": "enum", "values": TEXT_FONTS},
    "text_position": {"type": "enum", "values": ["top", "middle", "bottom", "no_text"]},
}

# Tags worth comparing against results: a small fixed set of values each.
PATTERN_KEYS = {
    "hook_type": "hook",
    "format": "format",
    "sound": "sound",
    "call_to_action": "ending",
    "objective": "aim",
    "text_background": "text background",
    "text_font": "font",
}

# Values that say a trait is missing rather than what it is, so they are never compared.
NOT_A_VALUE = (None, "", "other", "none", "no_text")

# Tags compared when deciding whether two variants are too similar to count as separate tests.
DIFFERENCE_KEYS = ("hook_type", "hook_text", "opening_visual", "audience_cue", "format")


def validate_tags(tags: dict) -> dict:
    """Return tags restricted to the vocabulary; raise on a bad enum value or missing key."""
    out: dict = {}
    for key, spec in VOCABULARY.items():
        if key not in tags:
            raise ValueError(f"missing tag {key}")
        value = tags[key]
        if spec["type"] == "enum" and value not in spec["values"]:
            raise ValueError(f"tag {key}={value!r} not in vocabulary v{VOCABULARY_VERSION}")
        if spec["type"] == "int":
            value = int(value)
        if spec["type"] == "number":
            value = float(value)
        out[key] = value
    return out


def too_similar(a: dict, b: dict) -> bool:
    def norm(v):
        return v.strip().lower() if isinstance(v, str) else v

    return all(norm(a.get(k)) == norm(b.get(k)) for k in DIFFERENCE_KEYS)
