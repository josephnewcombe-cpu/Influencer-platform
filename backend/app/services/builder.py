"""Brief engine and variant builder."""

from __future__ import annotations

import hashlib
import tempfile
from datetime import UTC, datetime
from pathlib import Path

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
    ConceptStatus,
    Creator,
    HypothesisStatus,
    IgAccount,
    Mode,
    Post,
    Slot,
    SlotKind,
    Test,
    TestStatus,
    Variant,
    VariantKind,
)
from app.services import patterns, playbook, themes
from app.services.verdicts import winner_for

LIGHT_DEFAULT_VARIANTS = 6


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
    if concept.hypothesis_id:
        target = session.get(AudienceHypothesis, concept.hypothesis_id)
        if target:  # the audience this concept is aimed at goes first
            hyps = [target.label] + [h for h in hyps if h != target.label]
    # Tested findings first, then what viewers say in comments, then untested patterns in past reels.
    lines = (
        playbook.for_brief(session, creator.id)
        + themes.for_brief(session, creator.id)
        + patterns.for_brief(session, creator)
    )
    # A brief on a concept that has already won stretches the winner; anything else explores.
    winner = winner_for(session, concept) if concept.status is ConceptStatus.WON else None
    mode = Mode.STRETCH if winner else Mode.EXPLORE
    out, call = logged_call(
        session,
        model,
        "brief",
        {"concept_id": str(concept.id)},
        "write_brief",
        creator_id=creator.id,
        concept=concept.idea,
        goal=creator.goal.value,
        mode=mode.value,
        fmt=fmt.value,
        hypotheses=hyps,
        playbook=lines,
        winner=winner,
    )
    hooks = list(out.get("hooks", []))
    if winner and winner.get("hook"):
        # A stretch round always carries the winning hook unchanged, as the control.
        hooks = [winner["hook"]] + [h for h in hooks if h.strip().lower() != winner["hook"].strip().lower()]
    brief = Brief(concept_id=concept.id, format=fmt, mode=mode, hooks=hooks, model_call_id=call.id)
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
    session: Session,
    test: Test,
    model: ModelClient,
    n: int | None = None,
    seed: int | None = None,
    caption: str | None = None,
    text_style: str | None = None,
    vary: dict[str, list[str]] | None = None,
) -> list[Variant]:
    """Pick balanced combinations, draft copy, and store a recipe per variant (rendering is a separate job).

    With a caption given, every variant carries it and no copy is drafted, so the opening words
    are the only thing that differs. A text style given here is used and remembered.

    vary adds the look as a factor ({"style": [...]} or {"font": [...]}), for a test that answers
    a creator's question about it. Every combination is built, so each look sits on every opening."""
    brief = session.get(Brief, test.brief_id)
    concept = session.get(Concept, test.concept_id)
    clips = _ready_clips(session, brief)

    if brief.format == BriefFormat.LIGHT:
        light = clips.get(SlotKind.LIGHT_CLIP, [])
        if not light:
            raise BuildError("Upload the clip first.")
        hooks = brief.hooks or []
        if len(hooks) < (1 if vary else 2):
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

    for name, levels in (vary or {}).items():
        if name not in LOOKS or len(levels) < 2 or any(lv not in LOOKS[name] for lv in levels):
            raise BuildError("A look test needs at least two looks we can draw.")
        factors[name] = list(levels)

    grid = 1
    for levels in factors.values():
        grid *= len(levels)
    # Fewer variants each get more reach, which small accounts need; the light format starts at six.
    default = LIGHT_DEFAULT_VARIANTS if brief.format == BriefFormat.LIGHT else MAX_VARIANTS
    target = grid if vary else (n or min(default, grid))
    if not n and target < MIN_VARIANTS and grid >= MIN_VARIANTS:
        target = MIN_VARIANTS
    target = min(target, grid)
    combos = pick_combinations(factors, target, seed=seed)

    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == concept.creator_id).scalar_subquery()
    past = [
        p.caption
        for p in session.scalars(
            select(Post)
            .where(Post.ig_account_id.in_(acct_ids), Post.variant_id.is_(None))
            .order_by(Post.published_at.desc())
            .limit(20)
        )
        if p.caption
    ]
    creator = session.get(Creator, concept.creator_id)
    if text_style in TEXT_STYLE_NAMES:
        creator.onboarding = {**(creator.onboarding or {}), "text_style": text_style}  # remembered for next time
    style = (creator.onboarding or {}).get("text_style", "classic")
    font = (creator.onboarding or {}).get("font", "plain")
    if font not in LOOKS["font"]:
        font = "plain"
    if caption:
        copy = [{"hook_text": "", "caption": caption} for _ in combos]
    else:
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
            recipe = Recipe(
                format="light",
                light_clip_id=combo["clip"],
                hook_text=hook,
                caption=text["caption"],
                text_style=combo.get("style", style),
                font=combo.get("font", font),
            )
        else:
            recipe = Recipe(
                format="full",
                opener_clip_id=combo["opener"],
                core_clip_id=core.id,
                ending_clip_id=combo["ending"],
                cutaway_clip_ids=cutaways,
                hook_text=hook,
                caption=text["caption"],
                text_style=combo.get("style", style),
                font=combo.get("font", font),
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
    inputs = [storage.source(session.get(Clip, cid).storage_path) for cid in ids]
    test = session.get(Test, variant.test_id)
    creator_id = session.get(Concept, test.concept_id).creator_id
    # The key changes with the text, so a re-render is never served from a stale cache.
    stamp = hashlib.sha256(f"{recipe.hook_text}|{recipe.text_style}|{recipe.font}".encode()).hexdigest()[:8]
    key = f"renders/{creator_id}/{variant.test_id}/{variant.id}-{stamp}.mp4"
    previous = variant.render_path
    with tempfile.TemporaryDirectory(prefix="ctp-render-") as tmp:
        out = Path(tmp) / "out.mp4"
        render.render(inputs, out, hook_text=recipe.hook_text, text_style=recipe.text_style, font=recipe.font)
        storage.put_file(key, out)
    variant.render_path = key
    if previous and previous != key:
        storage.delete(previous)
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


TEXT_STYLE_NAMES = ("classic", "label", "shade")
FONT_NAMES = ("plain", "bold", "serif", "typewriter", "handwritten")
LOOKS = {"style": TEXT_STYLE_NAMES, "font": FONT_NAMES}


def set_text_style(session: Session, test: Test, style: str) -> list[Variant]:
    """Change the on-screen text style for the whole test, so style is never what differs
    between variants. Returns the variants that need rendering again."""
    if style not in TEXT_STYLE_NAMES:
        raise BuildError("Unknown text style.")
    if test.status != TestStatus.BUILDING:
        raise BuildError("The style can only change before the test is scheduled.")
    variants = list(session.scalars(select(Variant).where(Variant.test_id == test.id)))
    if len({Recipe.model_validate(v.recipe).text_style for v in variants}) > 1:
        raise BuildError("This test compares text styles, so each version keeps its own.")
    changed = []
    for v in variants:
        recipe = Recipe.model_validate(v.recipe)
        if recipe.text_style != style:
            recipe.text_style = style
            v.recipe = recipe.model_dump(mode="json")
            v.render_path = None
            changed.append(v)
    concept = session.get(Concept, test.concept_id)
    creator = session.get(Creator, concept.creator_id)
    creator.onboarding = {**(creator.onboarding or {}), "text_style": style}  # remembered for next time
    session.flush()
    return changed


def approve_all(session: Session, test: Test) -> int:
    n = 0
    for v in session.scalars(select(Variant).where(Variant.test_id == test.id, Variant.approved_at.is_(None))):
        if v.render_path:  # only what the creator has been able to watch
            v.approved_at = datetime.now(UTC)
            n += 1
    session.flush()
    return n
