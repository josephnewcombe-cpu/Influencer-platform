"""A first test with no filming: new openings on a reel the creator has already posted.

The reel's video is copied from Instagram into our storage and used as the one clip of a
light-format test. The model writes fresh hooks for it, so the creator can be approving
versions within their first session instead of waiting until they next film.
"""

from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import render
from app.domain.verdict import LEAD_METRIC_FOR_GOAL
from app.integrations.model_client import ModelClient, logged_call
from app.models import (
    AudienceHypothesis,
    Brief,
    BriefFormat,
    Clip,
    ClipStatus,
    Concept,
    Creator,
    HypothesisStatus,
    IgAccount,
    Mode,
    Post,
    Slot,
    SlotKind,
    TagSet,
    Test,
    Variant,
)
from app.services import builder, playbook, tagging, themes

N_HOOKS = 5


class RemixError(Exception):
    pass


def _tags(session: Session, post: Post) -> dict:
    ts = session.scalar(select(TagSet).where(TagSet.post_id == post.id).order_by(TagSet.created_at.desc()))
    return (ts.tags if ts else None) or {}


def describe(session: Session, post: Post) -> str:
    """A short name for a reel: what the model saw, or the start of its caption."""
    text = _tags(session, post).get("summary") or (post.caption or "").strip().split("\n")[0]
    return text[:90] or "your reel"


def candidates(session: Session, creator: Creator, k: int = 3) -> list[dict]:
    """The creator's own best reels on their lead metric: the ones worth giving new openings."""
    from app.services.verdicts import _snapshot, _value

    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    rows = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids), Post.variant_id.is_(None))):
        val, reach = _value(metric, _snapshot(session, post), post)
        if val is not None:
            rows.append((val, reach, post))
    rows.sort(key=lambda r: r[0], reverse=True)
    return [
        {
            "post_id": str(p.id),
            "label": describe(session, p),
            "value": v,
            "reach": reach,
            "permalink": p.permalink,
            "thumbnail_url": p.thumbnail_url,
            "published_at": p.published_at,
        }
        for v, reach, p in rows[:k]
    ]


def start(
    session: Session,
    creator: Creator,
    post: Post,
    ig,
    token: str,
    storage,
    model: ModelClient,
    *,
    hooks: list[str] | None = None,
    caption: str | None = None,
    style: str | None = None,
    idea: str | None = None,
    n_hooks: int | None = None,
    vary: dict[str, list[str]] | None = None,
) -> tuple[Test, list[Variant]]:
    """Copy the reel's video into a light-format test. With hooks given (the "try this today" flow)
    the creator's own openings, caption and text style are used instead of writing new ones.

    With vary (a test that answers her question about the look), n_hooks openings are written and
    every look goes on every opening, so the look is the thing the test compares."""
    acct = session.get(IgAccount, post.ig_account_id)
    links = {m.ig_media_id: m.media_url for m in ig.list_reels(token, acct.ig_user_id)}
    link = links.get(post.ig_media_id)
    if not link:
        raise RemixError("Instagram would not give us that reel's video. Try a different reel.")

    tags = _tags(session, post)
    label = describe(session, post)
    hyps = [
        h.label
        for h in session.scalars(
            select(AudienceHypothesis).where(
                AudienceHypothesis.creator_id == creator.id, AudienceHypothesis.status != HypothesisStatus.DROPPED
            )
        )
    ]
    call = None
    if hooks is None:
        hooks, call = logged_call(
            session,
            model,
            "remix_hooks",
            {"post_id": str(post.id)},
            "remix_hooks",
            creator_id=creator.id,
            summary=label,
            caption=post.caption or "",
            original_hook=tags.get("hook_text") or "",
            goal=creator.goal.value,
            hypotheses=hyps,
            notes=playbook.for_brief(session, creator.id) + themes.for_brief(session, creator.id),
            n=n_hooks or N_HOOKS,
        )
        hooks = list(hooks)[: n_hooks or N_HOOKS]
    if len(hooks) < (1 if vary else 2):
        raise RemixError("We couldn't write new openings for that reel. Try a different one.")

    concept = Concept(creator_id=creator.id, idea=idea or f"New openings for: {label}")
    session.add(concept)
    session.flush()
    brief = Brief(
        concept_id=concept.id,
        format=BriefFormat.LIGHT,
        mode=Mode.EXPLORE,
        hooks=hooks,
        model_call_id=call.id if call else None,
    )
    session.add(brief)
    session.flush()
    slot = Slot(
        brief_id=brief.id,
        kind=SlotKind.LIGHT_CLIP,
        position=0,
        instruction=f"Nothing to film. This test reuses your reel from {post.published_at:%d %B %Y}.",
    )
    session.add(slot)
    session.flush()

    key = f"clips/{creator.id}/{slot.id}/{uuid.uuid4()}.mp4"
    with tagging.local_video(link) as path:
        if not path:
            raise RemixError("We couldn't download that reel from Instagram. Try again in a minute.")
        try:
            p = render.probe(path)
        except Exception as exc:
            raise RemixError("We couldn't read that reel's video. Try a different reel.") from exc
        problems = render.clip_problems(p)
        if problems:
            raise RemixError(" ".join(problems))
        # Storage may move the file it is given, so hand it a copy of the download.
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "reel.mp4"
            shutil.copyfile(path, copy)
            storage.put_file(key, copy)
    session.add(
        Clip(
            slot_id=slot.id,
            storage_path=key,
            duration_s=p.duration_s,
            probe={
                "width": p.width,
                "height": p.height,
                "fps": p.fps,
                "has_audio": p.has_audio,
                "from_post": str(post.id),
            },
            status=ClipStatus.READY,
        )
    )
    session.flush()
    session.refresh(brief)
    test = builder.start_test(session, brief)
    variants = builder.build_variants(session, test, model, n=len(hooks), caption=caption, text_style=style, vary=vary)
    return test, variants
