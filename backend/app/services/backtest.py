"""Back-test a creator's stored history against the verdict rules."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import backtest as bt
from app.domain.verdict import LEAD_METRIC_FOR_GOAL
from app.models import Creator, IgAccount, LeadMetric, Post
from app.services.verdicts import _snapshot, _value, get_thresholds


def points_for(session: Session, creator: Creator, metric: LeadMetric) -> list[bt.Point]:
    acct_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == creator.id)))
    out = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(acct_ids)).order_by(Post.published_at)):
        val, reach = _value(metric, _snapshot(session, post), post)
        out.append(bt.Point(str(post.id), post.published_at, val, reach, (post.caption or "")[:60]))
    return out


def report(session: Session, creator: Creator) -> dict:
    metric = LEAD_METRIC_FOR_GOAL[creator.goal]
    count_metric = metric is not LeadMetric.WATCH_SHARE
    points = points_for(session, creator, metric)
    t = get_thresholds()
    replay = bt.replay_history(points, t, count_metric)
    return {
        "lead_metric": metric.value,
        "posts": len(points),
        "stand_outs": [r for r in replay if r["stand_out"]],
        "replay": replay,
        "sweep": bt.sweep(points, count_metric=count_metric),
    }
