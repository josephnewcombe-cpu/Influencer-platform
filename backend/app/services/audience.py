"""Audience detection from comment text.

Comments across recent posts are grouped by who is speaking. A group that recurs on two or
more posts is evidence for an audience. Groups are matched to the creator's hypotheses, so
each hypothesis gains support; a group that matches none becomes a new possible audience.

Labels are held at group level only and never attached to a person. Comments are stored and
sent to the model without usernames.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.model_client import ModelClient, input_fingerprint, logged_call, same_as_last_call
from app.models import (
    AudienceHypothesis,
    Comment,
    Creator,
    HypothesisSource,
    HypothesisStatus,
    IgAccount,
    Post,
)

MIN_POSTS = 2  # a group must recur across this many posts to count
MAX_COMMENTS = 300
MAX_PER_POST = 40
LOOKBACK = timedelta(days=120)
CONFIRM_AT = 3.0
COMMENT_WEIGHT = 0.5
COMMENT_CAP = 2.0  # comments alone can suggest an audience but never confirm one


def rescore(h: AudienceHypothesis) -> None:
    """Support = test results (+1 winner, -1 pivot) plus half a point per post with a matching
    comment group, capped. Confirming an audience takes at least one winning test."""
    ev = h.evidence or {}
    tests = ev.get("tests", {})
    posts = ev.get("comments", {}).get("posts", 0)
    from_comments = min(COMMENT_WEIGHT * posts, COMMENT_CAP) if posts >= MIN_POSTS else 0.0
    h.support_score = sum(tests.values()) + from_comments
    if h.status is not HypothesisStatus.DROPPED:
        won = any(d > 0 for d in tests.values())
        confirmed = won and h.support_score >= CONFIRM_AT
        h.status = HypothesisStatus.CONFIRMED if confirmed else HypothesisStatus.POSSIBLE


def detect_audiences(
    session: Session,
    creator: Creator,
    model: ModelClient,
    now: datetime | None = None,
    only_if_changed: bool = False,
) -> list[AudienceHypothesis]:
    """Returns the hypotheses that gained comment evidence in this run.

    With only_if_changed, the model is not asked again when the comments and hypotheses are
    the same as last time: the answer would be the same, and background runs happen often."""
    now = now or datetime.now(UTC)
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    posts = list(
        session.scalars(
            select(Post)
            .where(Post.ig_account_id.in_(acct_ids), Post.published_at >= now - LOOKBACK)
            .order_by(Post.published_at.desc())
        )
    )
    texts: list[str] = []
    owner: list[str] = []  # post id for each comment index
    for post in posts:
        rows = session.scalars(
            select(Comment).where(Comment.post_id == post.id).order_by(Comment.commented_at.desc()).limit(MAX_PER_POST)
        )
        for c in rows:
            if len(texts) >= MAX_COMMENTS:
                break
            if len(c.text.strip()) >= 8:
                texts.append(c.text.strip())
                owner.append(str(post.id))
    if len(set(owner)) < MIN_POSTS:
        return []

    hyps = _open_hypotheses(session, creator)
    labels = [h.label for h in hyps]
    fingerprint = input_fingerprint("comment_groups", texts, owner, labels)
    if only_if_changed and same_as_last_call(session, creator.id, "comment_groups", fingerprint):
        return []
    groups, call = logged_call(
        session,
        model,
        "comment_groups",
        {
            "creator_id": str(creator.id),
            "n_comments": len(texts),
            "n_posts": len(set(owner)),
            "fingerprint": fingerprint,
        },
        "group_comments",
        creator_id=creator.id,
        comments=texts,
        hypotheses=labels,
    )

    # Comment evidence is recomputed from scratch each run, so clear what the last run found.
    for h in hyps:
        if "comments" in (h.evidence or {}):
            h.evidence = {k: v for k, v in h.evidence.items() if k != "comments"}

    touched: dict = {}
    for g in groups:
        post_ids = sorted({owner[i] for i in g["comment_indexes"]})
        if len(post_ids) < MIN_POSTS:
            continue
        idx = g.get("hypothesis_index")
        if idx is not None:
            h = hyps[idx]
        else:
            h = AudienceHypothesis(
                creator_id=creator.id, label=g["label"], source=HypothesisSource.COMMENTS, evidence={}
            )
            session.add(h)
        prev = (h.evidence or {}).get("comments", {})
        merged_posts = sorted(set(prev.get("post_ids", [])) | set(post_ids))
        h.evidence = {
            **(h.evidence or {}),
            "comments": {
                "group_label": g["label"],
                "posts": len(merged_posts),
                "comments": prev.get("comments", 0) + len(g["comment_indexes"]),
                "post_ids": merged_posts,
                "seen_at": now.isoformat(),
            },
        }
        touched[id(h)] = h
    for h in hyps:
        rescore(h)
    for h in touched.values():
        rescore(h)
    session.flush()
    # This run can add or drop hypotheses. Record the input the next run will see if nothing
    # else changes, so a new audience found here does not trigger a second identical read.
    after = [h.label for h in _open_hypotheses(session, creator)]
    call.input_refs = {**call.input_refs, "fingerprint": input_fingerprint("comment_groups", texts, owner, after)}
    session.flush()
    return list(touched.values())


def _open_hypotheses(session: Session, creator: Creator) -> list[AudienceHypothesis]:
    return list(
        session.scalars(
            select(AudienceHypothesis)
            .where(AudienceHypothesis.creator_id == creator.id, AudienceHypothesis.status != HypothesisStatus.DROPPED)
            .order_by(AudienceHypothesis.created_at)
        )
    )
