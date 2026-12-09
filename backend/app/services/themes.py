"""What viewers keep saying in comments, and the video ideas that follow from it.

Audience detection (app.services.audience) asks WHO is commenting. This asks WHAT they say:
questions that keep coming up, things they ask for, doubts they raise and topics they latch on
to. Each theme can carry a video idea that answers it, which the creator can pick up as their
next concept, and the themes are passed to the brief writer.

Themes are held at group level, without usernames, and replaced on every run.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.integrations.model_client import ModelClient, input_fingerprint, logged_call, same_as_last_call
from app.models import Comment, CommentTheme, Concept, Creator, IgAccount, Post
from app.services.audience import LOOKBACK, MAX_COMMENTS, MAX_PER_POST

MIN_COMMENTS = 2  # a theme needs at least this many comments
MIN_TOTAL = 5
KINDS = ("question", "request", "objection", "topic")


def recent_comments(session: Session, creator: Creator, now: datetime) -> tuple[list[str], list[str]]:
    """Recent comment texts and, for each, the id of the post it was left on."""
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    posts = session.scalars(
        select(Post)
        .where(Post.ig_account_id.in_(acct_ids), Post.published_at >= now - LOOKBACK)
        .order_by(Post.published_at.desc())
    )
    texts: list[str] = []
    owner: list[str] = []
    for post in posts:
        rows = session.scalars(
            select(Comment).where(Comment.post_id == post.id).order_by(Comment.commented_at.desc()).limit(MAX_PER_POST)
        )
        for c in rows:
            if len(texts) >= MAX_COMMENTS:
                return texts, owner
            if len(c.text.strip()) >= 8:
                texts.append(c.text.strip())
                owner.append(str(post.id))
    return texts, owner


def detect_themes(
    session: Session,
    creator: Creator,
    model: ModelClient,
    now: datetime | None = None,
    only_if_changed: bool = False,
) -> list[CommentTheme]:
    """Replace the creator's themes from their recent comments. With only_if_changed, nothing is
    done (and the current themes stay) when the comments and ideas are the same as last time."""
    now = now or datetime.now(UTC)
    texts, owner = recent_comments(session, creator, now)
    if len(texts) < MIN_TOTAL:
        return []
    ideas = [c.idea for c in session.scalars(select(Concept).where(Concept.creator_id == creator.id))]
    fingerprint = input_fingerprint("comment_themes", texts, owner, ideas[-20:])
    if only_if_changed and same_as_last_call(session, creator.id, "comment_themes", fingerprint):
        return []
    found, _ = logged_call(
        session,
        model,
        "comment_themes",
        {"creator_id": str(creator.id), "n_comments": len(texts), "fingerprint": fingerprint},
        "comment_themes",
        creator_id=creator.id,
        comments=texts,
        existing_ideas=ideas[-20:],
        # Last run's labels, so the same comments keep the same theme from day to day.
        previous=[t.label for t in current(session, creator.id)][:8],
    )
    session.execute(delete(CommentTheme).where(CommentTheme.creator_id == creator.id))
    out = []
    for t in found:
        idx = t["comment_indexes"]
        if len(idx) < MIN_COMMENTS or t["kind"] not in KINDS:
            continue
        row = CommentTheme(
            creator_id=creator.id,
            kind=t["kind"],
            label=t["label"],
            comment_count=len(idx),
            post_ids=sorted({owner[i] for i in idx}),
            examples=[texts[i][:160] for i in idx[:2]],
            idea=(t.get("idea") or "").strip() or None,
            seen_at=now,
        )
        session.add(row)
        out.append(row)
    session.flush()
    return out


def current(session: Session, creator_id) -> list[CommentTheme]:
    return list(
        session.scalars(
            select(CommentTheme)
            .where(CommentTheme.creator_id == creator_id)
            .order_by(CommentTheme.comment_count.desc(), CommentTheme.label)
        )
    )


WORDS = {
    "question": "Viewers keep asking",
    "request": "Viewers keep asking for",
    "objection": "Viewers push back with",
    "topic": "Viewers keep bringing up",
}


def for_brief(session: Session, creator_id, limit: int = 5) -> list[str]:
    return [
        f"[comments] {WORDS[t.kind]}: {t.label} ({t.comment_count} comments)"
        for t in current(session, creator_id)[:limit]
    ]
