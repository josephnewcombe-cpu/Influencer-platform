"""How on-screen words look, in one place: the app's own text styles and fonts, and how they map
onto the tag vocabulary's words for what the model sees on past reels."""

from __future__ import annotations

# The app's text styles, and the background each one draws.
STYLE_BACKGROUND = {"classic": "no_box", "label": "white_box", "shade": "dark_box"}
BACKGROUND_STYLE = {v: k for k, v in STYLE_BACKGROUND.items()}

BACKGROUND_LABELS = {
    "no_box": "words straight on the video (no background)",
    "white_box": "words on a white background",
    "dark_box": "words on a dark box",
    "colour_box": "words on a coloured background",
}
SHORT_BACKGROUND = {
    "no_box": "No background",
    "white_box": "White background",
    "dark_box": "Dark box",
    "colour_box": "Coloured background",
}
STYLE_LABELS = {s: BACKGROUND_LABELS[b] for s, b in STYLE_BACKGROUND.items()}

FONT_LABELS = {
    "plain": "a clean, plain font",
    "bold": "a strong, tall headline font",
    "serif": "a serif font",
    "typewriter": "a typewriter font",
    "handwritten": "a handwritten font",
}
SHORT_FONT = {
    "plain": "Clean",
    "bold": "Strong",
    "serif": "Serif",
    "typewriter": "Typewriter",
    "handwritten": "Handwritten",
}
