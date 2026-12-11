"""Assemble a test's readings, run the verdict engine, store the verdict for human review."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.domain import looks
from app.domain import verdict as engine
from app.domain.recipe import Recipe
from app.integrations.model_client import ModelClient, logged_call
from app.models import (
    AudienceHypothesis,
    Clip,
    Concept,
    ConceptStatus,
    Creator,
    IgAccount,
    LeadMetric,
    MetricSnapshot,
    Mode,
    Post,
    Slot,
    SnapshotAge,
    Test,
    TestStatus,
    Variant,
    VariantKind,
    Verdict,
    VerdictCall,
)
from app.services import playbook
from app.services.accounts import raise_alert

READ_AGE_PREFERENCE = (SnapshotAge.H72, SnapshotAge.D7, SnapshotAge.BACKFILL, SnapshotAge.H24)


def get_thresholds() -> engine.Thresholds:
    return engine.Thresholds.from_overrides(get_settings().verdict_thresholds)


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


def element_labels(session: Session, variants: list[Variant]) -> dict[str, dict[str, str]]:
    """Plain descriptions of each element level, so findings read as words and not ids."""
    labels: dict[str, dict[str, str]] = {
        "hook": {},
        "opener": {},
        "ending": {},
        "clip": {},
        "style": dict(looks.STYLE_LABELS),
        "font": dict(looks.FONT_LABELS),
    }
    takes: dict[str, int] = {}
    for v in variants:
        r = Recipe.model_validate(v.recipe)
        if r.hook_text.strip():
            labels["hook"][r.hook_text.strip().lower()] = r.hook_text.strip()
        for kind, clip_id in (("opener", r.opener_clip_id), ("ending", r.ending_clip_id)):
            if clip_id and str(clip_id) not in labels[kind]:
                clip = session.get(Clip, clip_id)
                slot = clip and session.get(Slot, clip.slot_id)
                labels[kind][str(clip_id)] = slot.instruction if slot else kind
        if r.light_clip_id and str(r.light_clip_id) not in labels["clip"]:
            takes[str(r.light_clip_id)] = len(takes) + 1
            labels["clip"][str(r.light_clip_id)] = f"take {takes[str(r.light_clip_id)]}"
    return labels


def compute_verdict(
    session: Session,
    test: Test,
    model: ModelClient | None = None,
    thresholds: engine.Thresholds | None = None,
) -> Verdict:
    thresholds = thresholds or get_thresholds()
    concept = session.get(Concept, test.concept_id)
    creator = session.get(Creator, concept.creator_id)
    account_ids = list(session.scalars(select(IgAccount.id).where(IgAccount.creator_id == concept.creator_id)))
    count_metric = test.lead_metric is not LeadMetric.WATCH_SHARE

    variants = list(
        session.scalars(select(Variant).where(Variant.test_id == test.id, Variant.kind == VariantKind.TEST))
    )
    results, test_post_ids = [], set()
    for v in variants:
        post = session.scalar(select(Post).where(Post.variant_id == v.id).order_by(Post.published_at))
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
        select(Variant, Post, Test)
        .join(Post, Post.variant_id == Variant.id)
        .join(Test, Test.id == Variant.test_id)
        .join(Concept, Concept.id == Test.concept_id)
        .where(Concept.creator_id == concept.creator_id)
        .order_by(Post.published_at)
    ).all()
    has_reroll = set()
    concept_series = []
    for v, post, t in rows:
        key = Recipe.model_validate(v.recipe).meaning_key()
        val, _ = _value(test.lead_metric, _snapshot(session, post), post)
        if val is not None:
            groups.setdefault(key, []).append(val)
            if t.concept_id == concept.id:
                concept_series.append(val)
        if v.kind == VariantKind.REROLL:
            has_reroll.add(key)
    reroll_groups = [g for k, g in groups.items() if k in has_reroll]

    baseline = engine.build_baseline(history, reroll_groups, thresholds)
    result = engine.decide(results, baseline, test.round_number, thresholds, count_metric=count_metric)
    evidence = result.to_evidence()
    evidence["call"] = result.call.value
    evidence["confidence"] = result.confidence.value
    evidence["lead_metric"] = test.lead_metric.value

    # Words for the elements, so the playbook and the explanation can name them.
    labels = element_labels(session, variants)
    plain = []
    for eff in evidence["winning_elements"]:
        eff["label"] = labels.get(eff["element_type"], {}).get(eff["level"], eff["level"])
        plain.append(f"{eff['element_type']}: {eff['label']}")
    evidence["winning_elements_plain"] = plain
    if result.winner_variant_id:
        wv = next(v for v in variants if str(v.id) == result.winner_variant_id)
        wr = Recipe.model_validate(wv.recipe)
        evidence["winner"] = {
            "hook": wr.hook_text,
            "caption": wr.caption,
            "elements": [
                f"{k}: {labels[k][lvl]}" for k, lvl in wr.elements().items() if k != "hook" and lvl in labels.get(k, {})
            ],
        }

    # Fatigue: a stretched formula whose latest posts all sit well below its early ones.
    if creator.mode is Mode.STRETCH and engine.fatigue(concept_series, baseline.spread, thresholds):
        evidence["fatigue"] = True
        evidence["next_step"] = "This formula is tiring. Bank what it taught you and go back to exploring new concepts."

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
    """A person approves the verdict before the creator sees it. Releasing it updates the
    playbook, the audience hypothesis the concept was testing, and the creator's mode."""
    if explanation:
        verdict.explanation = explanation
    first_release = verdict.released_at is None
    verdict.reviewed_by = reviewer
    verdict.released_at = verdict.released_at or datetime.now(UTC)
    if not first_release:
        session.flush()
        return verdict

    test = session.get(Test, verdict.test_id)
    concept = session.get(Concept, test.concept_id)
    creator = session.get(Creator, concept.creator_id)
    hypothesis = concept.hypothesis_id and session.get(AudienceHypothesis, concept.hypothesis_id)
    ev = verdict.evidence

    if ev.get("fatigue"):
        concept.status = ConceptStatus.RETIRED
        creator.mode = Mode.EXPLORE
        playbook.record(
            session, creator.id, "concept", concept.idea, "spent",
            f"'{concept.idea}' worked, then tired. Time for a new concept.", test.id, 1.0,
        )  # fmt: skip
        raise_alert(
            session, creator.id, "formula_fatigue",
            f"Results for '{concept.idea}' have faded. The formula is spent, so your next brief goes back to "
            "exploring new ideas.", test_id=test.id,
        )  # fmt: skip
    elif verdict.call == VerdictCall.WINNER:
        concept.status = ConceptStatus.WON
        creator.mode = Mode.STRETCH
        for eff in ev.get("winning_elements", []):
            label = eff.get("label") or eff["level"]
            name = playbook.ELEMENT_NAMES.get(eff["element_type"], eff["element_type"])
            playbook.record(
                session, creator.id, eff["element_type"], label, "works",
                f"{name} “{label}” beat the alternatives on '{concept.idea}'.",
                test.id, float(eff["effect_in_spreads"]),
            )  # fmt: skip
        if ev.get("winner", {}).get("hook") and not any(
            e["element_type"] == "hook" for e in ev.get("winning_elements", [])
        ):
            hook = ev["winner"]["hook"]
            playbook.record(
                session, creator.id, "hook", hook, "works",
                f"Hook “{hook}” was the winning variant on '{concept.idea}'.", test.id, 1.0,
            )  # fmt: skip
        if hypothesis:
            _score_hypothesis(hypothesis, test.id, +1)
    elif verdict.call == VerdictCall.PIVOT:
        concept.status = ConceptStatus.PIVOTED
        creator.mode = Mode.EXPLORE
        playbook.record(
            session, creator.id, "concept", concept.idea, "avoid",
            f"'{concept.idea}' stayed flat across {test.round_number} rounds whatever the hook.", test.id, 1.0,
        )  # fmt: skip
        if hypothesis:
            _score_hypothesis(hypothesis, test.id, -1)
    # A test that was answering one of her questions now answers it.
    from app.services import questions

    questions.settle(session, test, verdict)
    session.flush()
    return verdict


def _score_hypothesis(h: AudienceHypothesis, test_id, delta: int) -> None:
    from app.services.audience import rescore

    ev = dict(h.evidence or {})
    tests = dict(ev.get("tests", {}))
    tests[str(test_id)] = delta
    ev["tests"] = tests
    h.evidence = ev
    rescore(h)


def winner_for(session: Session, concept: Concept) -> dict | None:
    """The latest released winning verdict's winner, for a stretch brief."""
    v = session.scalar(
        select(Verdict)
        .join(Test)
        .where(Test.concept_id == concept.id, Verdict.call == VerdictCall.WINNER, Verdict.released_at.is_not(None))
        .order_by(Verdict.released_at.desc())
    )
    if v is None:
        return None
    ev = v.evidence
    if ev.get("winner"):
        return ev["winner"]
    plain = ev.get("winning_elements_plain") or []
    hook = next((e["label"] for e in ev.get("winning_elements", []) if e["element_type"] == "hook"), None)
    return {"hook": hook, "elements": plain} if plain else None
