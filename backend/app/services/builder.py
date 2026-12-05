"""Brief engine and variant builder."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.combinations import MAX_VARIANTS, MIN_VARIANTS, pick_combinations
from app.domain.recipe import RECIPE_VERSION, Recipe
from app.domain.verdict import LEAD_METRIC_FOR_GOAL
from app.integrations.model_client import ModelClient, logged_call
from app.integrations.storage import MediaStorage
from app.models import (
    AudienceHypothesis,
    Brief,
    BriefFormat,
    Clip,
    ClipStatus,
    Concept,
    Creator,
    HypothesisStatus,
    PlaybookEntry,
    Post,
    Slot,
    SlotKind,
    Test,
    TestStatus,
    Variant,
    VariantKind,
)


class BuildError(Exception):
    pass


def create_brief(session: Session, concept: Concept, fmt: BriefFormat, model: ModelClient) -> Brief:
    creator = session.get(Creator, concept.creator_id)
    hyps = [
        h.label
        for h in session.scalars(
            select(AudienceHypothesis).where(
                AudienceHypothesis.creator_id == creator.id, AudienceHypothesis.status != HypothesisStatus.DROPPED
            )
        )
    ]
    playbook = [
        p.finding
        for p in session.scalars(
            select(PlaybookEntry).where(PlaybookEntry.creator_id == creator.id).order_by(PlaybookEntry.strength.desc())
        )
    ][:10]
    out, call = logged_call(
        session,
        model,
        "brief",
        {"concept_id": str(concept.id)},
        "write_brief",
        creator_id=creator.id,
        concept=concept.idea,
        goal=creator.goal.value,
        mode=creator.mode.value,
        fmt=fmt.value,
        hypotheses=hyps,
        playbook=playbook,
    )
    brief = Brief(
        concept_id=concept.id, format=fmt, mode=creator.mode, hooks=out.get("hooks", []), model_call_id=call.id
    )
    session.add(brief)
    session.flush()
    for s in out["slots"]:
        session.add(
            Slot(brief_id=brief.id, kind=SlotKind(s["kind"]), position=s["position"], instruction=s["instruction"])
        )
    session.flush()
    return brief


def _ready_clips(session: Session, brief: Brief) -> dict[SlotKind, list[Clip]]:
    out: dict[SlotKind, list[Clip]] = {}
    for slot in brief.slots:
        ready = list(
            session.scalars(
                select(Clip)
                .where(Clip.slot_id == slot.id, Clip.status == ClipStatus.READY)
                .order_by(Clip.created_at.desc())
            )
        )
        if not ready:
            continue
        # The light format's one slot can take several takes; other slots use the latest upload.
        out.setdefault(slot.kind, []).extend(ready if slot.kind == SlotKind.LIGHT_CLIP else ready[:1])
    return out


def start_test(session: Session, brief: Brief) -> Test:
    concept = session.get(Concept, brief.concept_id)
    creator = session.get(Creator, concept.creator_id)
    rounds = session.scalars(select(Test).where(Test.concept_id == concept.id)).all()
    test = Test(
        concept_id=concept.id,
        brief_id=brief.id,
        lead_metric=LEAD_METRIC_FOR_GOAL[creator.goal],
        round_number=len(rounds) + 1,
        status=TestStatus.BUILDING,
    )
    session.add(test)
    session.flush()
    return test


def build_variants(
    session: Session, test: Test, model: ModelClient, n: int | None = None, seed: int | None = None
) -> list[Variant]:
    """Pick balanced combinations, draft copy, and store a recipe per variant (rendering is a separate job)."""
    brief = session.get(Brief, test.brief_id)
    concept = session.get(Concept, test.concept_id)
    clips = _ready_clips(session, brief)

    if brief.format == BriefFormat.LIGHT:
        light = clips.get(SlotKind.LIGHT_CLIP, [])
        if not light:
            raise BuildError("Upload the clip first.")
        hooks = brief.hooks or []
        if len(hooks) < 2:
            raise BuildError("A light-format test needs at least two hooks.")
        factors = {"clip": [str(c.id) for c in light], "hook": hooks}
    else:
        for kind, need in ((SlotKind.OPENER, 2), (SlotKind.CORE, 1), (SlotKind.ENDING, 1)):
            if len(clips.get(kind, [])) < need:
                raise BuildError(f"Upload at least {need} {kind.value} clip(s) first.")
        factors = {
            "opener": [str(c.id) for c in clips[SlotKind.OPENER]],
            "ending": [str(c.id) for c in clips[SlotKind.ENDING]],
        }
        if len(brief.hooks) >= 2:
            factors["hook"] = brief.hooks

    grid = 1
    for levels in factors.values():
        grid *= len(levels)
    target = n or min(MAX_VARIANTS, grid)
    if target < MIN_VARIANTS and grid >= MIN_VARIANTS:
        target = MIN_VARIANTS
    target = min(target, grid)
    combos = pick_combinations(factors, target, seed=seed)

    past = [p.caption for p in session.scalars(select(Post).order_by(Post.published_at.desc()).limit(20)) if p.caption]
    copy, _ = logged_call(
        session,
        model,
        "copy",
        {"test_id": str(test.id)},
        "draft_copy",
        test_id=test.id,
        creator_id=concept.creator_id,
        concept=concept.idea,
        past_captions=past,
        n=len(combos),
    )

    variants = []
    cutaways = [c.id for c in clips.get(SlotKind.CUTAWAY, [])]
    core = clips.get(SlotKind.CORE, [None])[0]
    for combo, text in zip(combos, copy, strict=True):
        hook = combo.get("hook") or text["hook_text"]
        if brief.format == BriefFormat.LIGHT:
            recipe = Recipe(format="light", light_clip_id=combo["clip"], hook_text=hook, caption=text["caption"])
        else:
            recipe = Recipe(
                format="full",
                opener_clip_id=combo["opener"],
                core_clip_id=core.id,
                ending_clip_id=combo["ending"],
                cutaway_clip_ids=cutaways,
                hook_text=hook,
                caption=text["caption"],
            )
        v = Variant(
            test_id=test.id, kind=VariantKind.TEST, recipe_version=RECIPE_VERSION, recipe=recipe.model_dump(mode="json")
        )
        session.add(v)
        variants.append(v)
    session.flush()
    return variants


def render_variant(session: Session, variant: Variant, storage: MediaStorage) -> str:
    from app.domain import render

    recipe = Recipe.model_validate(variant.recipe)
    ids = (
        [recipe.light_clip_id]
        if recipe.format == "light"
        else [recipe.opener_clip_id, recipe.core_clip_id, *recipe.cutaway_clip_ids[:1], recipe.ending_clip_id]
    )
    inputs = [storage.path_for(session.get(Clip, cid).storage_path) for cid in ids]
    key = f"renders/{variant.test_id}/{variant.id}.mp4"
    render.render(inputs, storage.path_for(key), hook_text=recipe.hook_text)
    variant.render_path = key
    session.flush()
    return key


def approve_variant(
    session: Session, variant: Variant, caption: str | None = None, hook_text: str | None = None
) -> Variant:
    """The creator approves every variant; they may edit the wording before approving."""
    recipe = Recipe.model_validate(variant.recipe)
    changed = False
    if caption is not None and caption != recipe.caption:
        recipe.caption, changed = caption, True
    if hook_text is not None and hook_text != recipe.hook_text:
        recipe.hook_text, changed = hook_text, True
        variant.render_path = None  # burned-in text changed: re-render
    if changed:
        variant.recipe = recipe.model_dump(mode="json")
    variant.approved_at = datetime.now(UTC)
    session.flush()
    return variant
