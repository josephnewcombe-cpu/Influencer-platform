"""Assemble a test's readings, run the verdict engine, store the verdict for human review."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import verdict as engine
from app.domain.recipe import Recipe
from app.integrations.model_client import ModelClient, logged_call
from app.models import (
    Concept,
    ConceptStatus,
    IgAccount,
    LeadMetric,
    MetricSnapshot,
    PlaybookEntry,
    Post,
    SnapshotAge,
    Test,
    TestStatus,
    Variant,
    VariantKind,
    Verdict,
    VerdictCall,
)

READ_AGE_PREFERENCE = (SnapshotAge.H72, SnapshotAge.D7, SnapshotAge.BACKFILL, SnapshotAge.H24)


def _snapshot(session: Session, post: Post, ages=READ_AGE_PREFERENCE) -> MetricSnapshot | None:
    snaps = {s.age: s for s in session.scalars(select(MetricSnapshot).where(MetricSnapshot.post_id == post.id))}
    for a in ages:
        if a in snaps:
            return snaps[a]
    return None


def _value(metric: LeadMetric, snap: MetricSnapshot | None, post: Post) -> tuple[float | None, int]:
    if snap is None:
        return None, 0
    v = engine.lead_value(
        metric,
        reach=snap.reach,
        shares=snap.shares,
        saves=snap.saves,
        avg_watch_time_ms=snap.avg_watch_time_ms,
        duration_s=post.duration_s,
    )
    return v, snap.reach or 0


def compute_verdict(
    session: Session,
    test: Test,
    model: ModelClient | None = None,
    thresholds: engine.Thresholds = engine.DEFAULT_THRESHOLDS,
) -> Verdict:
    concept = session.get(Concept, test.concept_id)
    account_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == concept.creator_id)))

    results, test_post_ids = [], set()
    for v in session.scalars(select(Variant).where(Variant.test_id == test.id, Variant.kind == VariantKind.TEST)):
        post = session.scalar(select(Post).where(Post.variant_id == v.id))
        if post is None:
            continue
        test_post_ids.add(post.id)
        val, reach = _value(test.lead_metric, _snapshot(session, post, (SnapshotAge.H72,)), post)
        results.append(engine.VariantResult(str(v.id), Recipe.model_validate(v.recipe).elements(), reach, val))

    # Baseline: the creator's other posts.
    history = []
    for post in session.scalars(select(Post).where(Post.ig_account_id.in_(account_ids))):
        if post.id in test_post_ids:
            continue
        val, _ = _value(test.lead_metric, _snapshot(session, post), post)
        if val is not None:
            history.append(val)

    # Re-roll groups: near-identical posts that share a meaning key.
    groups: dict[tuple, list[float]] = {}
    rows = session.execute(
        select(Variant, Post)
        .join(Post, Post.variant_id == Variant.id)
        .join(Test, Test.id == Variant.test_id)
        .join(Concept, Concept.id == Test.concept_id)
        .where(Concept.creator_id == concept.creator_id)
    ).all()
    has_reroll = set()
    for v, post in rows:
        key = Recipe.model_validate(v.recipe).meaning_key()
        val, _ = _value(test.lead_metric, _snapshot(session, post), post)
        if val is not None:
            groups.setdefault(key, []).append(val)
        if v.kind == VariantKind.REROLL:
            has_reroll.add(key)
    reroll_groups = [g for k, g in groups.items() if k in has_reroll]

    baseline = engine.build_baseline(history, reroll_groups, thresholds)
    result = engine.decide(results, baseline, test.round_number, thresholds)
    evidence = result.to_evidence()
    evidence["lead_metric"] = test.lead_metric.value

    explanation = None
    if model is not None:
        explanation, _ = logged_call(
            session,
            model,
            "verdict_wording",
            {"test_id": str(test.id)},
            "word_verdict",
            test_id=test.id,
            creator_id=concept.creator_id,
            evidence=evidence,
        )
    row = Verdict(
        test_id=test.id, call=result.call, confidence=result.confidence, evidence=evidence, explanation=explanation
    )
    session.add(row)
    test.status = TestStatus.READ
    session.flush()
    return row


def release_verdict(session: Session, verdict: Verdict, reviewer: str, explanation: str | None = None) -> Verdict:
    """A person approves the verdict before the creator sees it (phase 2)."""
    if explanation:
        verdict.explanation = explanation
    verdict.reviewed_by = reviewer
    verdict.released_at = datetime.now(UTC)
    test = session.get(Test, verdict.test_id)
    concept = session.get(Concept, test.concept_id)
    if verdict.call == VerdictCall.WINNER:
        concept.status = ConceptStatus.WON
        for eff in verdict.evidence.get("winning_elements", []):
            session.add(
                PlaybookEntry(
                    creator_id=concept.creator_id,
                    finding=f"{eff['element_type']} '{eff['level']}' beat the rest by "
                    f"{eff['effect_in_spreads']:.1f}x normal spread on '{concept.idea}'",
                    element_type=eff["element_type"],
                    supporting_test_ids=[str(test.id)],
                    strength=float(eff["effect_in_spreads"]),
                )
            )
    elif verdict.call == VerdictCall.PIVOT:
        concept.status = ConceptStatus.PIVOTED
    session.flush()
    return verdict
