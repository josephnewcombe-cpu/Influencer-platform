"""Tagging reels from the video itself.

The model watches each reel (picture and sound) and describes it with the fixed tag vocabulary:
what it is, what it is trying to do, how it opens. Past reels are fetched from Instagram's
short-lived media link; versions this app published are read from our own render. Each reel is
tagged in its own step so one slow or failed video never holds up the rest.
"""

from __future__ import annotations

import logging
import tempfile
from contextlib import contextmanager
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import looks
from app.domain.tags import VOCABULARY_VERSION
from app.integrations.model_client import ModelClient, logged_call
from app.models import IgAccount, Post, TagSet, Variant

log = logging.getLogger(__name__)

MAX_VIDEO_BYTES = 200 * 1024 * 1024


@contextmanager
def local_video(source: str | None):
    """Yield a local path for a video given as a path or an http link, or None if there is none."""
    if not source:
        yield None
        return
    if not source.startswith("http"):
        yield source if Path(source).is_file() else None
        return
    with tempfile.NamedTemporaryFile(suffix=".mp4") as tmp:
        try:
            size = 0
            with httpx.stream("GET", source, follow_redirects=True, timeout=120) as r:
                r.raise_for_status()
                for chunk in r.iter_bytes(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_VIDEO_BYTES:
                        raise ValueError("video too large to tag")
                    tmp.write(chunk)
            tmp.flush()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("could not fetch a reel for tagging: %s", exc)
            yield None
            return
        yield tmp.name


def needs_tagging(session: Session, post: Post) -> bool:
    """True until the post has tags in the current vocabulary made from the video."""
    ts = session.scalar(select(TagSet).where(TagSet.post_id == post.id).order_by(TagSet.created_at.desc()))
    return ts is None or ts.vocabulary_version != VOCABULARY_VERSION or ts.source != "video"


def tag_post(session: Session, post: Post, model: ModelClient, source: str | None) -> TagSet:
    """Tag one post, from the video when it can be fetched and from the caption otherwise."""
    acct = session.get(IgAccount, post.ig_account_id)
    with local_video(source) as path:
        tags, call = logged_call(
            session,
            model,
            "tag",
            {"post_id": str(post.id), "watched": bool(path)},
            "tag_video",
            creator_id=acct.creator_id,
            video_path=path or post.ig_media_id,
            caption=post.caption or "",
        )
        if path and not post.fingerprint:
            # The file is here anyway: note its length and footage, to spot a repeat later.
            from app.services import similar

            similar.stamp(post, path)
    tags = with_known_text(session, post, tags, watched=bool(path))
    ts = session.scalar(select(TagSet).where(TagSet.post_id == post.id))
    if ts is None:
        ts = TagSet(post_id=post.id, variant_id=post.variant_id)
        session.add(ts)
    ts.vocabulary_version = VOCABULARY_VERSION
    ts.tags = tags
    ts.source = "video" if path else "caption"
    ts.model_call_id = call.id
    session.flush()
    return ts


TEXT_KEYS = ("text_background", "text_font", "text_position")


def with_known_text(session: Session, post: Post, tags: dict, watched: bool) -> dict:
    """Correct the on-screen text tags with what we know for certain.

    A version this app made carries its exact style and font in its recipe, so those win over
    what the model thought it saw. A reel read from its caption alone has no look we could know,
    so its text tags are set to no_text, which every comparison skips."""
    tags = dict(tags)
    if post.variant_id:
        from app.domain.recipe import Recipe

        variant = session.get(Variant, post.variant_id)
        if variant is not None:
            recipe = Recipe.model_validate(variant.recipe)
            if recipe.hook_text.strip():
                tags["text_background"] = looks.STYLE_BACKGROUND.get(recipe.text_style, tags.get("text_background"))
                tags["text_font"] = recipe.font
                tags["text_position"] = "top"  # the app draws its words a fifth of the way down
                return tags
    if not watched:
        for k in TEXT_KEYS:
            tags[k] = "no_text"
    return tags


def sources_for_account(session: Session, acct: IgAccount, ig, token: str, storage, limit: int = 150) -> dict:
    """Where to read each untagged post's video from: {post_id: path or link}."""
    out: dict = {}
    links = {m.ig_media_id: m.media_url for m in ig.list_reels(token, acct.ig_user_id, limit=limit)}
    for post in session.scalars(select(Post).where(Post.ig_account_id == acct.id)):
        if not needs_tagging(session, post):
            continue
        source = None
        if post.variant_id:
            variant = session.get(Variant, post.variant_id)
            if variant and variant.render_path:
                source = storage.source(variant.render_path)
        source = source or links.get(post.ig_media_id)
        if source:
            out[post.id] = source
    return out
