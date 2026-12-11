"""Gemini implementation of ModelClient, over the REST API.

Every method asks for JSON against a fixed schema, so outputs can be validated and stored.
Video goes to the model as a file (picture and sound together); the opening seconds are sent
a second time at a higher frame rate because the hook is decided in the first second.
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import httpx

from app.domain.tags import VOCABULARY, validate_tags
from app.integrations.model_client import ModelResult

BASE = "https://generativelanguage.googleapis.com"
INLINE_VIDEO_LIMIT = 15 * 1024 * 1024
HOOK_SECONDS = 3
HOOK_FPS = 8

SYSTEM = (
    "You work inside a testing tool for small Instagram creators. Write in plain, natural "
    "English a creator would use themselves. Never invent statistics. Return only what the "
    "schema asks for."
)


class ModelError(Exception):
    pass


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "OBJECT", "properties": props, "required": required or list(props)}


def _arr(items: dict) -> dict:
    return {"type": "ARRAY", "items": items}


STR = {"type": "STRING"}
INT = {"type": "INTEGER"}

SLOT_KINDS_FULL = ["opener", "core", "ending", "cutaway"]


class GeminiModelClient:
    provider = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-flash-latest", http: httpx.Client | None = None):
        if not api_key:
            raise RuntimeError("CTP_GEMINI_API_KEY is not set")
        self.model = model
        self.http = http or httpx.Client(timeout=180, headers={"x-goog-api-key": api_key})

    # --- transport ---

    def _generate(self, parts: list[dict], schema: dict | None, temperature: float = 0.7) -> tuple[object, dict]:
        config: dict = {"temperature": temperature}
        if schema is not None:
            config |= {"responseMimeType": "application/json", "responseSchema": schema}
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": config,
        }
        last: Exception | None = None
        for attempt in range(3):
            try:
                r = self.http.post(f"{BASE}/v1beta/models/{self.model}:generateContent", json=body)
            except httpx.HTTPError as exc:
                last = exc
            else:
                if r.status_code == 200:
                    data = r.json()
                    try:
                        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                    except (KeyError, IndexError) as exc:
                        raise ModelError(f"Gemini returned no content: {json.dumps(data)[:300]}") from exc
                    usage = data.get("usageMetadata", {})
                    return (json.loads(text) if schema is not None else text.strip()), usage
                last = ModelError(f"Gemini {r.status_code}: {r.text[:300]}")
                if r.status_code not in (429, 500, 502, 503, 504):
                    break
            time.sleep(2 * (attempt + 1))
        raise last if isinstance(last, ModelError) else ModelError(str(last))

    def _result(self, output, usage: dict) -> ModelResult:
        return ModelResult(output, self.provider, self.model, None, usage)

    def _video_parts(self, path: Path) -> list[dict]:
        """The whole video at the default sampling, then the opening seconds at a higher frame rate."""
        if path.stat().st_size <= INLINE_VIDEO_LIMIT:
            ref = {"inlineData": {"mimeType": "video/mp4", "data": base64.b64encode(path.read_bytes()).decode()}}
        else:
            ref = {"fileData": {"mimeType": "video/mp4", "fileUri": self._upload(path)}}
        return [
            ref,
            {**ref, "videoMetadata": {"startOffset": "0s", "endOffset": f"{HOOK_SECONDS}s", "fps": HOOK_FPS}},
        ]

    def _upload(self, path: Path) -> str:
        size = path.stat().st_size
        start = self.http.post(
            f"{BASE}/upload/v1beta/files",
            headers={
                "X-Goog-Upload-Protocol": "resumable",
                "X-Goog-Upload-Command": "start",
                "X-Goog-Upload-Header-Content-Length": str(size),
                "X-Goog-Upload-Header-Content-Type": "video/mp4",
            },
            json={"file": {"display_name": path.name}},
        )
        start.raise_for_status()
        with path.open("rb") as f:
            done = self.http.post(
                start.headers["x-goog-upload-url"],
                headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
                content=f.read(),
            )
        done.raise_for_status()
        file = done.json()["file"]
        for _ in range(60):
            if file.get("state") == "ACTIVE":
                return file["uri"]
            if file.get("state") == "FAILED":
                raise ModelError("Gemini could not process the video")
            time.sleep(2)
            file = self.http.get(f"{BASE}/v1beta/{file['name']}").json()
        raise ModelError("Gemini took too long to process the video")

    # --- ModelClient ---

    def expand_audience(self, *, viewer, feeling, captions=None):
        mind = f" What is on that viewer's mind, in the creator's words: {feeling!r}." if feeling.strip() else ""
        recent = (
            "\nCaptions from their recent reels, as a guide to what they actually post:\n"
            + "\n".join(f"- {c}" for c in captions)
            if captions
            else ""
        )
        prompt = (
            f"A creator says they make videos for: {viewer!r}.{mind}{recent}\n"
            "Suggest six specific groups of viewers worth testing. Each is one short, everyday phrase a "
            "creator would say out loud: who they are and the situation or worry they are in. No marketing "
            "jargon. Make them different enough that a video made for one would not suit another. Stay close "
            "to what the creator said; do not add medical or other sensitive labels they did not use."
        )
        out, usage = self._generate([{"text": prompt}], _arr(STR))
        return self._result([s.strip() for s in out if s.strip()][:6], usage)

    def write_brief(self, *, concept, goal, mode, fmt, hypotheses, playbook, winner=None):
        goal_note = {
            "grow": "Goal: growth. Broad hooks and endings that invite a share or follow.",
            "sell": "Goal: sales. Openers that lead with the problem; endings that point to the product or a save.",
            "brand": "Goal: brand deals. Formats that show the creator can carry a message and hold attention.",
        }[goal]
        lines = [
            f"Concept to film: {concept!r}.",
            goal_note,
            "Audiences being tested: " + ("; ".join(hypotheses) or "not set yet") + ".",
        ]
        if playbook:
            lines.append(
                "What we know about this creator so far. Lines marked [works], [avoid] or [spent] come from "
                "controlled tests and carry the most weight. Lines marked [comments] are things viewers keep "
                "saying: where one fits this concept, let a hook or slot speak to it. Lines marked "
                "[past reels, untested] are patterns in older posts: lean towards them but still vary.\n- "
                + "\n- ".join(playbook)
            )
        stretching = mode == "stretch" and bool(winner)
        if stretching:
            lines.append(
                f"Mode: stretch. A winner exists: hook {winner.get('hook')!r}"
                + (f", built from: {'; '.join(winner['elements'])}" if winner.get("elements") else "")
                + ". Stay close to it and vary one thing at a time."
            )
        else:
            lines.append("Mode: explore. Make the options clearly different from each other.")
        if fmt == "light":
            lines.append(
                "Write a light brief: ONE slot of kind light_clip (position 0) telling the creator what 5 to 10 "
                "second clip to film, leaving room at the top of the frame for text."
            )
            if stretching and winner.get("hook"):
                lines.append(
                    f"Then write five on-screen hooks under 60 characters. The first must be the winning hook, "
                    f"word for word: {winner['hook']!r}. The other four are close variations of it that each "
                    "change one thing only (turn it into a question, shorten it, address the viewer directly, "
                    "swap one key word). They must still be recognisably the same idea."
                )
            else:
                lines.append(
                    "Then write five on-screen hooks to test on that clip, each under 60 characters, each a "
                    "different type of hook (question, claim, named concept, story opener, direct address)."
                )
            kinds = ["light_clip"]
        else:
            lines.append(
                "Write a full brief for a 10 to 15 minute shoot: three opener slots (positions 0-2, different "
                "first lines or visuals for the same idea), one core slot, two ending slots (different calls to "
                "action suited to the goal), and two or three cutaway slots. Also write three short on-screen "
                "hooks under 60 characters."
            )
            kinds = SLOT_KINDS_FULL
        lines.append(
            "Instructions set structure only (for example 'open with a question about X'); the words stay the "
            "creator's own. One or two sentences per slot."
        )
        schema = _obj(
            {
                "slots": _arr(_obj({"kind": {"type": "STRING", "enum": kinds}, "position": INT, "instruction": STR})),
                "hooks": _arr(STR),
            }
        )
        out, usage = self._generate([{"text": "\n".join(lines)}], schema)
        return self._result(_normalise_brief(out, fmt), usage)

    def draft_copy(self, *, concept, past_captions, n):
        style = "\n".join(f"- {c[:300]}" for c in past_captions[:10]) or "(none yet: keep it simple and conversational)"
        prompt = (
            f"Write {n} different Instagram reel captions and matching short on-screen hooks for the concept "
            f"{concept!r}. Match the voice of this creator's past captions:\n{style}\n"
            "Captions: one to three sentences, no hashtag walls (two at most), no emoji unless the past captions "
            "use them. Hooks: under 60 characters."
        )
        out, usage = self._generate([{"text": prompt}], _arr(_obj({"hook_text": STR, "caption": STR})))
        if not out:
            raise ModelError("Gemini returned no copy")
        out = [out[i % len(out)] for i in range(n)]
        return self._result(out, usage)

    def tag_video(self, *, video_path, caption):
        props = {}
        for key, spec in VOCABULARY.items():
            if spec["type"] == "enum":
                props[key] = {"type": "STRING", "enum": spec["values"]}
            elif spec["type"] == "int":
                props[key] = INT
            elif spec["type"] == "number":
                props[key] = {"type": "NUMBER"}
            else:
                props[key] = STR
        prompt = (
            "Describe this reel using the fixed tag vocabulary. The second copy of the video is the opening "
            f"{HOOK_SECONDS} seconds at a higher frame rate: use it for hook_type, hook_text (word for word, "
            "on-screen or spoken) and opening_visual (what is on screen in the first second). audience_cue is "
            "who the reel addresses, stated or implied. pace_cuts is the number of cuts. summary is one plain "
            "sentence saying what happens in the reel. intent is one plain sentence saying what the reel is "
            "trying to get the viewer to feel or do. objective is the creator's most likely aim: grow (reach new "
            "people), sell (a product or service), brand (show off a partner or the creator's fit for one), "
            "community (speak to existing followers) or other. text_background, text_font and text_position describe "
            "the main words written on screen (not subtitles of speech): text_background is no_box (letters "
            "straight on the picture, with or without an outline or shadow), white_box (on a white or very light "
            "label), dark_box (on a black or dark see-through box) or colour_box (on a coloured label); text_font "
            "is plain (an ordinary clean sans), bold (a heavy or tall condensed headline face), serif, typewriter "
            "or handwritten (script or marker); text_position is where most of it sits. Use no_text for all "
            "three when there are no words on screen. Keep the other free-text tags under ten words. "
            "If no video is attached, work from the caption alone and do not invent visuals."
            f"\nCaption: {caption!r}"
        )
        path = Path(video_path)
        parts = [*self._video_parts(path), {"text": prompt}] if path.is_file() else [{"text": prompt}]
        out, usage = self._generate(parts, _obj(props), temperature=0.1)
        return self._result(validate_tags(out), usage)

    def group_comments(self, *, comments, hypotheses=()):
        numbered = "\n".join(f"{i}: {c[:400]}" for i, c in enumerate(comments))
        hyp = "\n".join(f"{i}: {h}" for i, h in enumerate(hypotheses)) or "(none)"
        prompt = (
            "These are comments on one creator's reels, numbered. Group the comments by WHO is speaking and "
            "what situation they describe (for example 'parents describing their own child'), not by sentiment. "
            "Skip generic praise, emoji-only comments and spam. A group must describe a kind of person or their "
            "situation; do not make a group out of people who only ask a practical question. Label each group "
            "in under ten words, at group level only: never describe an individual. A comment may belong to "
            "at most one group.\n"
            f"Audience hypotheses the creator is testing, numbered:\n{hyp}\n"
            "For each group give hypothesis_index: the number of the hypothesis it clearly supports, or -1 if "
            f"it matches none.\n\nComments:\n{numbered}"
        )
        schema = _arr(_obj({"label": STR, "comment_indexes": _arr(INT), "hypothesis_index": INT}))
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.2)
        groups = []
        for g in out:
            idx = sorted({i for i in g.get("comment_indexes", []) if 0 <= i < len(comments)})
            h = g.get("hypothesis_index", -1)
            if idx and g.get("label"):
                groups.append(
                    {
                        "label": g["label"].strip(),
                        "comment_indexes": idx,
                        "hypothesis_index": h if isinstance(h, int) and 0 <= h < len(hypotheses) else None,
                    }
                )
        return self._result(groups, usage)

    def comment_themes(self, *, comments, existing_ideas=(), previous=()):
        numbered = "\n".join(f"{i}: {c[:400]}" for i, c in enumerate(comments))
        done = "\n".join(f"- {i}" for i in existing_ideas) or "(none)"
        prompt = (
            "These are comments on one creator's reels, numbered. Find what viewers keep SAYING, so the "
            "creator knows what to make next. Group comments into themes of four kinds: question (the same "
            "thing asked more than once), request (something they want the creator to make or show), "
            "objection (a doubt, disagreement or reason it would not work for them) and topic (a subject "
            "they keep bringing up or reacting to). Skip generic praise, emoji-only comments, tags of friends "
            "and spam. A theme needs at least two comments; a comment belongs to at most one theme. Give at "
            "most eight themes, strongest first. label is the theme in the viewers' own kind of words, under "
            "twelve words, never naming or describing an individual. idea is one concrete reel the creator "
            "could film that answers the theme, under fifteen words, written as the creator would say it; "
            "leave idea empty if nothing useful follows or it repeats an idea already on the list below.\n"
            + STEADY.format(what="themes", labels="\n".join(f"- {p}" for p in previous)) * bool(previous)
            + f"Ideas the creator already has:\n{done}\n\nComments:\n{numbered}"
        )
        schema = _arr(
            _obj(
                {
                    "kind": {"type": "STRING", "enum": ["question", "request", "objection", "topic"]},
                    "label": STR,
                    "comment_indexes": _arr(INT),
                    "idea": STR,
                }
            )
        )
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.3)
        themes = []
        for t in out[:8]:
            idx = sorted({i for i in t.get("comment_indexes", []) if 0 <= i < len(comments)})
            if idx and t.get("label"):
                themes.append(
                    {
                        "kind": t["kind"],
                        "label": t["label"].strip(),
                        "comment_indexes": idx,
                        "idea": (t.get("idea") or "").strip(),
                    }
                )
        return self._result(themes, usage)

    def creative_audit(self, *, reels, viewer, goal):
        lines = []
        for i, r in enumerate(reels):
            seen = "watched" if r.get("watched") else "caption only, visuals unknown"
            notes = "; ".join(f"{k}={r[k]}" for k in r if k not in ("caption", "watched") and r[k] not in (None, ""))
            lines.append(f"{i} ({seen}): {notes}\n   caption: {r.get('caption', '')!r}")
        prompt = (
            "You are giving a small Instagram creator an honest creative review of their recent reels, numbered "
            "below with notes on each. Judge the page as a stranger landing on it would: is it clear what this "
            "page is about and who it is for, and do the reels pull the same way?\n"
            "about: one plain sentence, under twenty words, saying what the page comes across as being about and "
            "for whom. If it is unclear, say that it is unclear and why.\n"
            "steady: up to three short things the reels already do consistently and should keep.\n"
            "issues: up to four real inconsistencies, most costly first, each in one area: message (the subject "
            "or promise changes from reel to reel), viewer (different reels speak to different people), tone "
            "(the voice or mood of the writing changes), look (opening shots, format or on-screen text style "
            "vary; judge this only from reels marked watched), aim (reels chase different goals such as "
            "selling, growing and chatting to followers without a pattern), ending (what viewers are asked to "
            "do keeps changing or is missing). reel_indexes lists the reels that show the problem. finding says "
            "what is inconsistent in one or two plain sentences, naming the competing things. fix is one concrete "
            "thing to do in the next few reels, under twenty-five words.\n"
            "Rules: variety inside one clear subject is healthy and is not an issue. Report an issue only when "
            "at least two reels show it. Report nothing you cannot point to; an empty issues list is a fine "
            "answer. Never comment on the creator's appearance, body, voice quality or background. Write to the "
            "creator as 'you', in plain words, with no marketing terms such as 'brand', 'niche', 'positioning' "
            "or 'pillar'.\n"
            f"What they want most right now: {goal}. Who they say they make reels for: {viewer or 'not said'}.\n\n"
            "Reels, newest first:\n" + "\n".join(lines)
        )
        schema = _obj(
            {
                "about": STR,
                "steady": _arr(STR),
                "issues": _arr(
                    _obj(
                        {
                            "area": {"type": "STRING", "enum": ["message", "viewer", "tone", "look", "aim", "ending"]},
                            "finding": STR,
                            "reel_indexes": _arr(INT),
                            "fix": STR,
                        }
                    )
                ),
            }
        )
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.2)
        return self._result(out or {}, usage)

    def voice_profile(self, *, strong, weak):
        def block(caps):
            return "\n".join(f"- {c!r}" for c in caps)

        prompt = (
            "Below are captions one Instagram creator wrote. The first set is from their reels that travelled "
            "furthest, the second from the ones that travelled least. Describe how this person writes and what "
            "separates the two sets, so that new captions can be written in their voice at its best.\n"
            "sounds_like: one sentence, under twenty-five words, describing the voice as a friend would (how it "
            "feels to read, sentence length, how personal it is).\n"
            "keep: up to four habits of theirs that show up in the stronger set and should stay. Be concrete "
            "about the writing: how they open, rhythm, line breaks, the words they reach for, how they end.\n"
            "sharpen: up to three changes that would move their weaker captions toward their stronger ones. "
            "what is the change in under fifteen words, phrased as something to do. why says in one sentence "
            "what in the two sets shows it. Only include a change the captions themselves support; fewer is "
            "fine, and none is fine if the two sets read alike.\n"
            "Rules: this is about their own voice, never about sounding like someone else. Do not suggest "
            "hashtags, emoji or length changes unless the two sets clearly differ on them. Write to the creator "
            "as 'you', in plain words, with no marketing terms.\n\n"
            f"Captions from reels that travelled furthest:\n{block(strong)}\n\n"
            f"Captions from reels that travelled least:\n{block(weak)}"
        )
        schema = _obj({"sounds_like": STR, "keep": _arr(STR), "sharpen": _arr(_obj({"what": STR, "why": STR}))})
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.2)
        return self._result(out or {}, usage)

    def content_plan(self, *, idea, first_line, fmt, why, voice, examples, usual_length, viewer, goal):
        how = {
            "clip_with_text": "a short silent clip of the creator doing something ordinary, with the words on "
            "screen and music under it. Usually one shot, six to ten seconds; two shots at most.",
            "talking_to_camera": "the creator talking to the camera. Break what they say into short beats, one "
            "shot per beat, and keep the whole thing under forty-five seconds.",
            "voiceover": "everyday clips with the creator's voice over them. Three to five shots.",
        }[fmt]
        style = "\n".join(f"- {c!r}" for c in examples) or "(none yet: keep it simple and conversational)"
        notes = []
        if voice.get("sounds_like"):
            notes.append(f"How they write: {voice['sounds_like']}")
        if voice.get("keep"):
            notes.append("Habits to keep: " + "; ".join(voice["keep"]))
        if voice.get("sharpen"):
            notes.append("Apply these improvements: " + "; ".join(s["what"] for s in voice["sharpen"]))
        prompt = (
            "Write everything a small Instagram creator needs to make one reel today and post it themselves in "
            "Instagram.\n"
            f"The reel: {idea!r}. The words that open it on screen, fixed and not to be changed: {first_line!r}.\n"
            f"Why this reel: {why or 'it fits what has worked for them'}\n"
            f"How to shoot it: {how}\n"
            f"Who it is for: {viewer or 'their usual viewers'}. What they want most: {goal}.\n"
            + "\n".join(notes)
            + "\n\non_screen: the text overlays in the order they appear, one to four of them, each under ninety "
            "characters. The first is the fixed opening, word for word. The rest carry the thought on and land "
            "it; do not pad.\n"
            "shots: the shot list in order. shot says what to film in one plain sentence that someone holding "
            "a phone can follow (where they are, what they are doing, how close), using ordinary moments at home "
            "or out and about, never anything that needs equipment or another person. seconds is how long it "
            "runs. say is what they say aloud in that shot, in their own words, or empty if nothing is spoken.\n"
            f"caption: the caption, written the way this creator writes. Their captions usually run to about "
            f"{usual_length} characters, so write to roughly that length, with their line breaks and rhythm. Open "
            "with a first line that could stand alone. Do not repeat the on-screen text word for word.\n"
            "caption_short: a two or three sentence version of the same caption.\n"
            "ask: the one thing to ask viewers to do at the end, as a line they could use, in their voice.\n"
            "sound: one short suggestion for sound, such as the kind of music, or 'your voice only'.\n"
            "Rules: it must sound like the same person who wrote the captions below, at their best; copy their "
            "rhythm, sentence length and punctuation, and reuse none of their sentences. This is the most "
            "important rule: the caption is published under their name as their own life, so every personal "
            "detail in it (a thing that happened, a place, a habit, an object, what their child did, how long "
            "something lasted) must already appear in the captions below. You may retell those details in new "
            "words. Never make up a new one, however plausible. Where the caption needs a detail they have not "
            "given, leave a gap for them to fill in square brackets, like [what set them off] or [the moment "
            "you noticed]; two or three such gaps is normal and welcome. Use "
            "hashtags and emoji only if their captions do. No marketing words. Nothing about their appearance.\n\n"
            f"Captions from their strongest reels, for voice:\n{style}"
        )
        schema = _obj(
            {
                "on_screen": _arr(STR),
                "shots": _arr(_obj({"shot": STR, "seconds": INT, "say": STR})),
                "caption": STR,
                "caption_short": STR,
                "ask": STR,
                "sound": STR,
            }
        )
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.7)
        return self._result(out or {}, usage)

    def group_topics(self, *, topics, n, previous=()):
        numbered = "\n".join(f"{i}: {t}" for i, t in enumerate(topics))
        prompt = (
            f"Below are short notes on what each of one creator's reels is about, numbered. Sort them into at "
            f"most {n} subjects, so the creator can see which subjects they keep returning to. A subject is what "
            "the reel is about for the viewer, specific enough to act on: split a broad area into the distinct "
            "angles the creator actually takes, and keep reels together only when a viewer would say they are "
            "about the same thing. label names the subject in two to six plain words, in the creator's own terms, "
            "with no marketing words. indexes lists the reels in it. Put each reel in one subject only. Leave out "
            "reels that fit nowhere; do not make a catch-all group.\n"
            + STEADY.format(what="subjects", labels="\n".join(f"- {p}" for p in previous)) * bool(previous)
            + "\n"
            + numbered
        )
        schema = _arr(_obj({"label": STR, "indexes": _arr(INT)}))
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.1)
        return self._result(out or [], usage)

    def next_reels(self, *, evidence, avoid, viewer, page, goal, n, already=(), rejected=(), liked=()):
        lines = [
            f"{i} [{e['kind']}] {e['line']}" + (f" ({e['detail']})" if e.get("detail") else "")
            for i, e in enumerate(evidence)
        ]
        prompt = (
            f"A small Instagram creator wants to know what to film next. Suggest {n} reels, each resting on one "
            "numbered piece of evidence from their own account below. Kinds of evidence: winner (an opening line "
            "that travelled far), same_clip (the same footage did very differently with different words), "
            "comments (what viewers keep saying or asking), pattern (a trait strong reels share), subject (a "
            "subject whose reels travel further than the rest).\n"
            "For each reel give: idea, one plain sentence saying what the reel is about, under twenty words; "
            "first_line, the words on screen in the first three seconds, under ninety characters, written in the "
            "creator's own voice as heard in their winning lines; format, how to shoot it; based_on, the number "
            "of the one piece of evidence it rests on.\n"
            "Rules: each reel must be a new angle, not a repeat. Never reuse or lightly reword an opening line "
            "quoted in the evidence; take what made it work (the feeling, the honesty, who it speaks to) into a "
            "different moment or question. Spread the reels across different kinds of evidence where the evidence "
            "allows, and use a comments item for at least one when there is one. Use each piece of evidence once "
            "at most. Do not invent facts about the creator's life; stay inside what the evidence shows they "
            "talk about. No numbers, no hashtags, no marketing words such as 'brand', 'niche' or 'content'. "
            "Nothing about the creator's appearance.\n"
            f"What they want most right now: {goal}. Who they make reels for: {viewer or 'not said'}. "
            f"How the page comes across: {page or 'not known'}.\n"
            + ("Openings that fell flat, to steer away from this style: " + " | ".join(avoid) + "\n" if avoid else "")
            + ("Ideas already suggested, never suggest these again: " + " | ".join(already) + "\n" if already else "")
            + feedback_rules(rejected)
            + taste_rules(liked)
            + "\nEvidence:\n"
            + "\n".join(lines)
        )
        schema = _arr(
            _obj(
                {
                    "idea": STR,
                    "first_line": STR,
                    "format": {"type": "STRING", "enum": ["clip_with_text", "talking_to_camera", "voiceover"]},
                    "based_on": INT,
                }
            )
        )
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.7)
        return self._result(out or [], usage)

    def more_options(self, *, kind, concept, current, voice, nudge, n):
        what = (
            "lines of on-screen text for the first three seconds of the reel, each under 60 characters"
            if kind == "hook"
            else "captions for the reel, each one to three sentences, with two hashtags at most"
        )
        lines = [
            f"A creator is choosing the wording for an Instagram reel about {concept!r}. Write {n} different {what}.",
            f"What it says now: {current!r}. Do not repeat it." if current.strip() else "",
            "They must sound like this creator wrote them. Copy their rhythm, sentence length, punctuation, "
            "capitalisation and use of emoji. Use no emoji unless their own writing does.",
        ]
        if voice.get("note"):
            lines.append(f"How they describe their own voice: {voice['note']!r}. Follow this above all.")
        if voice.get("chosen"):
            lines.append("Wording they approved before (a strong guide):\n- " + "\n- ".join(voice["chosen"]))
        if voice.get("captions"):
            lines.append("Their past captions:\n- " + "\n- ".join(c[:300] for c in voice["captions"]))
        if voice.get("viewer"):
            lines.append(f"Who they make reels for: {voice['viewer']!r}.")
        if nudge:
            lines.append(f"Compared with what it says now, make these {nudge}, while still sounding like them.")
        lines.append("Make the options clearly different from each other. Promise nothing the idea does not deliver.")
        out, usage = self._generate([{"text": "\n".join(x for x in lines if x)}], _arr(STR), temperature=0.9)
        seen, picks = set(), []
        for o in out or []:
            text = " ".join(str(o).split()).strip('"“”')
            if text and text.lower() not in seen and text != current.strip():
                seen.add(text.lower())
                picks.append(text[:80] if kind == "hook" else text)
        if not picks:
            raise ModelError("Gemini returned no options")
        return self._result(picks[:n], usage)

    def remix_hooks(self, *, summary, caption, original_hook, goal, hypotheses, notes, n):
        aim = {
            "grow": "make someone who has never seen this creator stop, watch and share or follow",
            "sell": "make the right buyer stop and want to know more",
            "brand": "hold attention and show the creator can carry a message",
        }[goal]
        lines = [
            "A creator is re-posting one of their own best reels with a new line of on-screen text over the "
            f"first three seconds, to learn which opening works best. The new line should {aim}.",
            f"What happens in the reel: {summary!r}.",
            f"Its caption: {caption[:400]!r}.",
            f"How it opened before: {original_hook!r}." if original_hook else "It had no clear opening line before.",
            "Audiences being tested: " + ("; ".join(hypotheses) or "not set yet") + ".",
        ]
        if notes:
            lines.append("What we know about this creator:\n- " + "\n- ".join(notes))
        lines.append(
            f"Write {n} hooks, each under 60 characters, each a different type (question, bold claim, named "
            "concept, story opener, direct address to the viewer). Each must be true to what the reel shows; "
            "promise nothing the video does not deliver. Do not repeat the original opening. No hashtags or emoji."
        )
        out, usage = self._generate([{"text": "\n".join(lines)}], _arr(STR))
        hooks = []
        for h in out:
            h = h.strip().strip('"')
            if h and h.lower() not in {x.lower() for x in hooks}:
                hooks.append(h[:80])
        return self._result(hooks[:n], usage)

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
        footage = [
            f"{i}: shows {c.get('shows') or 'unknown'}; about {c.get('about') or 'unknown'}; format "
            f"{c.get('format') or 'unknown'}; sound {c.get('sound') or 'unknown'}; "
            f"{c.get('times_usual')}x their usual views; posted {c.get('times_posted') or 1} time(s) already; "
            f"{c.get('seconds') or '?'} seconds long; "
            f"it opened with {c.get('first_line')!r}"
            for i, c in enumerate(clips)
        ]
        lines = [
            f"{i} [{e['kind']}] {e['line']}" + (f" ({e['detail']})" if e.get("detail") else "")
            for i, e in enumerate(evidence)
        ]
        keep = f"They used {style!r} last time; keep it unless the footage clearly needs another." if style else ""
        style_block = "\n".join(f"- {c!r}" for c in examples) or "(none yet: keep it simple and conversational)"
        notes = []
        if voice.get("sounds_like"):
            notes.append(f"How they write: {voice['sounds_like']}")
        if voice.get("keep"):
            notes.append("Habits to keep: " + "; ".join(voice["keep"]))
        if voice.get("sharpen"):
            notes.append("Apply these improvements: " + "; ".join(s["what"] for s in voice["sharpen"]))
        prompt = (
            "A small Instagram creator opens the app and wants ONE thing to make today, with no thinking "
            "required. They will re-post one of their own past clips with new words on screen, as "
            f"{n} trial reels that differ only in the opening words, to learn which opening works.\n"
            "Choose the clip and the evidence, and write the words.\n"
            "clip: the number of the one clip below to reuse. Prefer footage that travelled and that suits "
            "words laid over it (a clip of something happening, not someone talking). Instagram recommends "
            "footage less each time it is reposted, so prefer a clip posted once over one already reused.\n"
            "based_on: the numbers of one to three pieces of evidence the recommendation rests on, most "
            "important first. Use a comments item when one fits.\n"
            "headline: one plain instruction under fourteen words saying what to make, e.g. 'Put a new opening "
            "on your bath-time clip and test five versions'. No numbers other than how many versions.\n"
            "why: two or three plain sentences explaining why this, today, joining the clip to the evidence. "
            "Use no numbers at all (the app shows its own).\n"
            f"openings: {n} lines of on-screen text for the first three seconds, each under seventy characters, "
            "in this creator's own spoken voice (how they would say it out loud, not a headline). "
            + opening_rules(hooks or {}, n)
            + truth_rules(clips[0].get("seconds") if len(clips) == 1 else None)
            + "Each must be true to what the clip shows and to the evidence. Never reuse or lightly reword a "
            "line that appears in the evidence or the clip list. " + OPENING_FIELDS + "\n"
            "style: how the words are drawn over the clip: 'classic' (bold white words with a dark outline, "
            "best on calm or dark footage), 'label' (dark words on a white label, best on busy or bright "
            "footage), or 'shade' (white words on a see-through dark panel, a safe middle). Judge from what the "
            "clip shows. " + keep + "\n"
            "style_why: one short sentence saying why that style suits this clip.\n"
            f"caption: one caption used on every version, written the way this creator writes, roughly "
            f"{usual_length} characters, with their line breaks and rhythm. Do not repeat any opening word for "
            "word. It is published under their name as their own life, so every personal detail (a thing that "
            "happened, a place, a habit, an object, what their child did, how long something lasted) must "
            "already appear in their captions below. Where it needs a detail they have not given, leave a gap in "
            "square brackets, like [what set them off]; two or three gaps is normal and welcome. Never make one "
            "up. Hashtags and emoji only if their captions use them.\n"
            "Rules: no marketing words such as 'brand', 'niche' or 'content'. Nothing about their appearance.\n"
            f"What they want most right now: {goal}. Who they make reels for: {viewer or 'not said'}.\n"
            + "\n".join(notes)
            + ("\nLines to steer away from (flat, or suggested recently): " + " | ".join(avoid) if avoid else "")
            + feedback_rules(rejected)
            + taste_rules(liked)
            + "\n\nClips:\n"
            + "\n".join(footage)
            + "\n\nEvidence:\n"
            + "\n".join(lines)
            + f"\n\nTheir captions, for voice:\n{style_block}"
        )
        schema = _obj(
            {
                "clip": INT,
                "based_on": _arr(INT),
                "headline": STR,
                "why": STR,
                "openings": _arr(OPENING_SCHEMA),
                "style": {"type": "STRING", "enum": ["classic", "label", "shade"]},
                "style_why": STR,
                "caption": STR,
            }
        )
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.7)
        return self._result(out or {}, usage)

    def today_opening(self, *, clip, evidence, hooks, voice, keep, rejected, n, examples=(), liked=()):
        lines = [
            f"{i} [{e['kind']}] {e['line']}" + (f" ({e['detail']})" if e.get("detail") else "")
            for i, e in enumerate(evidence)
        ]
        notes = []
        if voice.get("sounds_like"):
            notes.append(f"How they write and talk: {voice['sounds_like']}")
        if voice.get("keep"):
            notes.append("Habits to keep: " + "; ".join(voice["keep"]))
        prompt = (
            "A small Instagram creator is testing several opening lines (on-screen text for the first three "
            "seconds) over one of their own clips. They turned one down and want a replacement.\n"
            f"The clip shows: {clip.get('shows') or clip.get('about') or 'unknown'}.\n"
            f"Openings they are keeping: {' | '.join(keep) or 'none'}.\n"
            f"Write {n} alternative openings, each under seventy characters, in their own spoken voice, each "
            "clearly different from the ones they are keeping. "
            + opening_rules(hooks or {}, n, replacing=True)
            + truth_rules(clip.get("seconds"))
            + OPENING_FIELDS
            + "\n"
            + "\n".join(notes)
            + feedback_rules(rejected)
            + taste_rules(liked)
            + "\n\nEvidence:\n"
            + "\n".join(lines)
            + "\n\nTheir captions (the only source for personal details):\n"
            + ("\n".join(f"- {c!r}" for c in examples) or "(none)")
        )
        out, usage = self._generate([{"text": prompt}], _arr(OPENING_SCHEMA), temperature=0.8)
        return self._result(out or [], usage)

    def read_question(self, *, question, traits, measures):
        catalogue = "\n".join(
            f"- {t['key']}: {t['name']}. Values: " + "; ".join(f"{v} = {label}" for v, label in t["values"].items())
            for t in traits
        )
        ways = "\n".join(f"- {m['key']}: {m['name']}" for m in measures)
        prompt = (
            "A small Instagram creator asked a question about what works on their reels. We can only answer "
            "questions that compare reels on one of the traits below, using the values listed. Read the question "
            "and say which trait it is about (or none if it fits none of them), which values it compares (empty "
            "if it asks which is best of all of them; if it names one value against 'without' or 'no' that "
            "value, include the value that means without), and which measure of 'better' it means (usual if it "
            "does not say). restated is the question in under twelve plain words, as the creator would say it.\n"
            f"Traits:\n{catalogue}\n\nMeasures:\n{ways}\n\nQuestion: {question!r}"
        )
        schema = _obj(
            {
                "trait": {"type": "STRING", "enum": [t["key"] for t in traits] + ["none"]},
                "sides": _arr(STR),
                "measure": {"type": "STRING", "enum": [m["key"] for m in measures]},
                "restated": STR,
            }
        )
        out, usage = self._generate([{"text": prompt}], schema, temperature=0.1)
        return self._result(out or {}, usage)

    def word_verdict(self, *, evidence):
        prompt = (
            "Explain this test verdict to the creator in two or three plain sentences, as a coach would. "
            "State the call, how sure we are, and what to do next. If the evidence names a winning hook or "
            "element, quote it. Use ONLY facts present in the evidence "
            "below: do not add numbers, causes or advice that are not in it. Do not mention spreads, margins "
            "or statistics jargon; say 'more than your normal ups and downs' instead.\n"
            f"Evidence (JSON):\n{json.dumps(_slim_evidence(evidence), default=str)}"
        )
        out, usage = self._generate([{"text": prompt}], None, temperature=0.3)
        return self._result(out, usage)


def _normalise_brief(out: dict, fmt: str) -> dict:
    """Keep only valid slots, renumber positions per kind, and enforce the slot counts."""
    limits = {"light_clip": 1} if fmt == "light" else {"opener": 3, "core": 1, "ending": 2, "cutaway": 4}
    counts: dict[str, int] = {}
    slots = []
    for s in out.get("slots", []):
        kind = s.get("kind")
        if kind not in limits or counts.get(kind, 0) >= limits[kind] or not s.get("instruction"):
            continue
        slots.append({"kind": kind, "position": counts.get(kind, 0), "instruction": s["instruction"].strip()})
        counts[kind] = counts.get(kind, 0) + 1
    need = {"light_clip": 1} if fmt == "light" else {"opener": 2, "core": 1, "ending": 1}
    for kind, n in need.items():
        if counts.get(kind, 0) < n:
            raise ModelError(f"brief is missing {kind} slots")
    hooks = []
    for h in out.get("hooks", []):
        h = " ".join(str(h).split())
        if h and h.lower() not in {x.lower() for x in hooks}:
            hooks.append(h[:80])
    if fmt == "light" and len(hooks) < 2:
        raise ModelError("brief needs at least two hooks")
    return {"slots": slots, "hooks": hooks[:6]}


def _slim_evidence(evidence: dict) -> dict:
    keep = ("call", "confidence", "reason", "next_step", "lead_metric", "n_variants", "n_read", "min_reach",
            "round_number", "winner", "winning_elements_plain", "fatigue")  # fmt: skip
    return {k: evidence[k] for k in keep if k in evidence}


def opening_rules(hooks: dict, n: int, replacing: bool = False) -> str:
    """How the openings should be spread, from what has worked for this creator."""
    if replacing:
        return _replacing_rules(hooks)
    rules = []
    results = hooks.get("results") or []
    if results:
        rules.append(
            "How each kind of opening has done for them (usual views): "
            + "; ".join(f"{r['name']}: {r['usual_views']} over {r['reels']} reels" for r in results)
            + "."
        )
    if hooks.get("lead_type"):
        lead = max(n - 1, 1)
        rules.append(
            f"{hooks['lead_name'].capitalize()} clearly works best for them, so make {lead - 1} or {lead} of the "
            f"openings that kind, each from a different angle or moment, and make the rest a wildcard of "
            "another kind, so the test still learns something new."
        )
    else:
        rules.append("No kind of opening clearly wins for them yet, so make each opening a different kind.")
    subjects = hooks.get("subjects") or []
    if subjects:
        rules.append(
            f"Their reels travel furthest when they are about {subjects[0]['label']!r}"
            + (f" (then {subjects[1]['label']!r})" if len(subjects) > 1 else "")
            + ". At least two openings must be about the strongest of these and say so plainly, using the "
            "words they would use for it."
        )
    theme = hooks.get("top_theme")
    if theme:
        quotes = " | ".join(theme.get("examples") or [])
        rules.append(
            f"What their comments say most ({theme['comments']} comments, {theme['kind']}): {theme['label']!r}"
            + (f", for example: {quotes}" if quotes else "")
            + ". At least one opening must speak directly to this."
        )
    return " ".join(rules) + " "


OPENING_SCHEMA = _obj(
    {
        "line": STR,
        "type": {"type": "STRING", "enum": ["question", "claim", "named_concept", "story_opener", "other"]},
        "based_on": _arr(INT),
        "uses": _arr({"type": "STRING", "enum": ["subject", "comments"]}),
        "why": STR,
    }
)
OPENING_FIELDS = (
    "For each opening give: line, the words; type, which kind of opening it is; based_on, the numbers of the "
    "evidence items it rests on (at least one); uses, 'subject' if it is about their strongest subject and "
    "'comments' if it answers what their comments say most; why, one plain sentence saying what in their own "
    "account it builds on, with no numbers."
)


def feedback_rules(rejected) -> str:
    """What the creator turned down before, as standing rules for every later suggestion."""
    if not rejected:
        return ""
    lines = [
        f"- {r['what']}: {r['line']!r}" + (f", because: {r['reason']!r}" if r.get("reason") else "") for r in rejected
    ]
    return (
        "\nThey turned these down before. Treat their reasons as standing rules: do not make the same miss "
        "again, and never suggest these lines again.\n" + "\n".join(lines)
    )


def taste_rules(liked) -> str:
    """What the creator chose to make before: the creative direction they like, to lean towards."""
    if not liked:
        return ""
    lines = []
    for r in liked:
        traits = ", ".join(f"{k}: {v}" for k, v in (r.get("traits") or {}).items() if v)
        lines.append(f"- {r['what']}: {r['line']!r}" + (f" ({traits})" if traits else ""))
    return (
        "\nThey picked these as things they want to make. Lean towards what these have in common (the kind of "
        "opening, the subject, the way of shooting), without repeating them.\n" + "\n".join(lines)
    )


def _replacing_rules(hooks: dict) -> str:
    rules = []
    if hooks.get("lead_type"):
        rules.append(
            f"{hooks['lead_name'].capitalize()} works best for them; prefer that kind unless their reason "
            "for turning the last one down says otherwise."
        )
    subjects = hooks.get("subjects") or []
    if subjects:
        rules.append(f"Where it fits, make it about {subjects[0]['label']!r}, their strongest subject, in their words.")
    theme = hooks.get("top_theme")
    if theme:
        rules.append(f"Their comments say this most: {theme['label']!r}; an opening that answers it is welcome.")
    return " ".join(rules) + " "


STEADY = (
    "Last time their {what} were labelled as below. Where comments or reels still fit one, reuse that label "
    "word for word, so what the creator sees stays steady from one day to the next; add a new label only for "
    "something genuinely new.\n{labels}\n"
)


def truth_rules(seconds) -> str:
    """What every opening must not do: invent her life, or promise what the clip can't show."""
    length = f"The clip runs about {seconds} seconds and " if seconds else "The clip "
    return (
        "Every personal detail in an opening (something that happened, what their child did, a diagnosis, a "
        "time, a number, how long something lasted) must already appear in their own captions or the evidence; "
        "where it does not, speak to the feeling or the question instead of describing an event. "
        f"{length}shows only what is described, with these words over it: never promise a reveal, a story, "
        "steps or a payoff it can't show (no 'here's what happened', 'watch till the end', 'here's how'). "
    )
