"""What the product learns from a test: audiences from comments, the playbook, stretch mode, fatigue."""

from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select

from app.integrations.gemini import ModelError, _normalise_brief
from app.integrations.instagram import InsightValues, MediaItem
from app.integrations.model_client import FakeModelClient
from app.integrations.storage import LocalStorage
from app.models import (
    Alert,
    AudienceHypothesis,
    BriefFormat,
    Clip,
    ClipStatus,
    Concept,
    ConceptStatus,
    Creator,
    HypothesisSource,
    HypothesisStatus,
    Mode,
    PlaybookEntry,
    VerdictCall,
)
from app.services import accounts, audience, builder, collector, publisher, verdicts

NOW = datetime(2026, 12, 7, 19, 0, tzinfo=UTC)
MODEL = FakeModelClient()


def ins(reach, rate):
    return InsightValues(views=int(reach * 1.2), reach=reach, shares=round(reach * rate), saves=10)


def run_round(session, ig, cipher, tmp_path, winning_hook_index=None, flat_rate=0.010):
    """Creator with 20 steady reels of history runs one light test. Returns (creator, concept, test, posts)."""
    creator = session.scalar(select(Creator))
    if creator is None:
        creator = Creator(display_name="Sam")
        session.add(creator)
        session.flush()
        acct = accounts.connect_account(session, creator, "sam", ig, cipher)
        fake = ig.accounts[acct.ig_user_id]
        fake.media = [MediaItem(f"old{i}", f"Old reel {i}", NOW - timedelta(days=40 - i)) for i in range(20)]
        for i in range(20):
            ig.insight_overrides[f"old{i}"] = ins(5000, 0.009 + 0.0005 * (i % 5))
        accounts.ingest_back_catalogue(session, acct, ig, cipher)
        hyp = AudienceHypothesis(
            creator_id=creator.id, label="mums of toddlers who feel alone at 3am", source=HypothesisSource.ONBOARDING
        )
        session.add(hyp)
        session.flush()
        concept = Concept(creator_id=creator.id, idea="the 3am wake-up", hypothesis_id=hyp.id)
        session.add(concept)
        session.flush()
    concept = session.scalar(select(Concept))
    brief = builder.create_brief(session, concept, BriefFormat.LIGHT, MODEL)
    session.refresh(brief)
    for i in range(2):
        session.add(Clip(slot_id=brief.slots[0].id, storage_path=f"clips/{brief.id}-{i}.mp4", status=ClipStatus.READY))
    session.flush()
    test = builder.start_test(session, brief)
    variants = builder.build_variants(session, test, MODEL, seed=1)
    for v in variants:
        v.render_path = f"renders/{v.id}.mp4"
        builder.approve_variant(session, v)
    start = NOW + timedelta(days=10 * test.round_number)
    publisher.schedule_test(session, test, start.date(), time(9), per_day=6, seed=2)
    storage = LocalStorage(str(tmp_path))
    when = start + timedelta(hours=12)
    posts = []
    for a in publisher.due_attempts(session, when):
        posts.append(publisher.execute_attempt(session, a, ig, cipher, storage, now=when, sleep=lambda s: None))
    win_hook = brief.hooks[winning_hook_index] if winning_hook_index is not None else None
    for post, v in zip(posts, sorted(variants, key=lambda v: [p.variant_id for p in posts].index(v.id)), strict=True):
        rate = 0.030 if v.recipe["hook_text"] == win_hook else flat_rate
        ig.insight_overrides[post.ig_media_id] = ins(5000, rate)
    return creator, concept, test, posts, when, win_hook


def test_winner_updates_playbook_hypothesis_and_next_brief(session, fake_ig, cipher, tmp_path):
    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    # Comments: parents on two posts, questions on two posts, noise elsewhere.
    fake_ig.comment_store[posts[0].ig_media_id] = [
        ("c1", "My toddler does exactly this every night", when),
        ("c2", "How do you get back to sleep after?", when),
    ]
    fake_ig.comment_store[posts[1].ig_media_id] = [
        ("c3", "this is my daughter at 3am, I feel so seen", when),
        ("c4", "What time do you put her down?", when),
        ("c5", "love this", when),
    ]
    collector.run_collector(session, fake_ig, cipher, now=when + timedelta(hours=73))

    verdict = verdicts.compute_verdict(session, test, MODEL)
    assert verdict.call is VerdictCall.WINNER
    top = verdict.evidence["winning_elements"][0]
    assert (top["element_type"], top["label"]) == ("hook", win_hook)
    assert concept.series.mode is Mode.EXPLORE  # nothing changes until a person releases the verdict

    verdicts.release_verdict(session, verdict, "joe")
    assert concept.series.mode is Mode.STRETCH and concept.status is ConceptStatus.WON
    entry = session.scalar(select(PlaybookEntry).where(PlaybookEntry.element_type == "hook"))
    assert entry.outcome == "works" and entry.label == win_hook and win_hook in entry.finding
    hyp = session.get(AudienceHypothesis, concept.hypothesis_id)
    assert hyp.support_score == 1

    # Audience detection: the onboarding hypothesis gains comment support; an unplanned audience appears.
    found = audience.detect_audiences(session, creator, MODEL, now=when + timedelta(days=4))
    assert hyp in found
    assert hyp.evidence["comments"]["posts"] == 2 and hyp.support_score == 2.0
    new = session.scalar(select(AudienceHypothesis).where(AudienceHypothesis.source == HypothesisSource.COMMENTS))
    assert new.label == "people asking how to do it" and new.status is HypothesisStatus.POSSIBLE
    # Running it again does not double count or duplicate.
    audience.detect_audiences(session, creator, MODEL, now=when + timedelta(days=5))
    assert hyp.support_score == 2.0
    assert len(session.scalars(select(AudienceHypothesis)).all()) == 2

    # The next brief on this concept stretches the winner.
    brief2 = builder.create_brief(session, concept, BriefFormat.LIGHT, MODEL)
    assert brief2.mode is Mode.STRETCH
    assert brief2.hooks[0] == win_hook
    session.refresh(brief2)
    assert win_hook in brief2.slots[0].instruction

    # Releasing twice changes nothing more.
    verdicts.release_verdict(session, verdict, "joe")
    assert len(session.scalars(select(PlaybookEntry)).all()) == 1


def test_two_flat_rounds_pivot_and_mark_the_concept_and_audience(session, fake_ig, cipher, tmp_path):
    for _ in range(2):
        creator, concept, test, posts, when, _ = run_round(session, fake_ig, cipher, tmp_path)
        collector.run_collector(session, fake_ig, cipher, now=when + timedelta(hours=73))
        verdict = verdicts.compute_verdict(session, test, MODEL)
        verdicts.release_verdict(session, verdict, "joe")
    assert test.round_number == 2 and verdict.call is VerdictCall.PIVOT
    assert concept.status is ConceptStatus.PIVOTED and concept.series.mode is Mode.EXPLORE
    entry = session.scalar(select(PlaybookEntry))
    assert (entry.element_type, entry.outcome) == ("concept", "avoid")
    assert session.get(AudienceHypothesis, concept.hypothesis_id).support_score == -1
    # A brief on a pivoted concept explores; it never stretches.
    assert builder.create_brief(session, concept, BriefFormat.LIGHT, MODEL).mode is Mode.EXPLORE


def test_fatigue_retires_the_formula_and_returns_to_explore(session, fake_ig, cipher, tmp_path):
    creator, concept, test, posts, when, _ = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=0)
    collector.run_collector(session, fake_ig, cipher, now=when + timedelta(hours=73))
    verdicts.release_verdict(session, verdicts.compute_verdict(session, test, MODEL), "joe")
    assert concept.series.mode is Mode.STRETCH

    # The stretch round falls well below where the formula started.
    creator, concept, test2, posts2, when2, _ = run_round(session, fake_ig, cipher, tmp_path, flat_rate=0.002)
    for p in posts:  # the first round's readings, in order, were strong
        fake_ig.insight_overrides[p.ig_media_id] = ins(5000, 0.030)
    collector.run_collector(session, fake_ig, cipher, now=when2 + timedelta(hours=73))
    v2 = verdicts.compute_verdict(session, test2, MODEL)
    assert v2.evidence.get("fatigue") is True
    verdicts.release_verdict(session, v2, "joe")
    assert concept.status is ConceptStatus.RETIRED and concept.series.mode is Mode.EXPLORE
    assert "formula_fatigue" in [a.kind for a in session.scalars(select(Alert))]
    assert session.scalar(select(PlaybookEntry).where(PlaybookEntry.outcome == "spent")) is not None


def test_gemini_brief_output_is_normalised():
    raw = {
        "slots": [
            {"kind": "opener", "position": 7, "instruction": " Open with a question "},
            {"kind": "opener", "position": 7, "instruction": "Open with a claim"},
            {"kind": "core", "position": 0, "instruction": "Explain it"},
            {"kind": "core", "position": 1, "instruction": "A second core is dropped"},
            {"kind": "ending", "position": 0, "instruction": "Ask for a follow"},
            {"kind": "banner", "position": 0, "instruction": "not a slot"},
        ],
        "hooks": ["One", "one", " Two  words "],
    }
    out = _normalise_brief(raw, "full")
    assert [(s["kind"], s["position"]) for s in out["slots"]] == [
        ("opener", 0), ("opener", 1), ("core", 0), ("ending", 0)
    ]  # fmt: skip
    assert out["hooks"] == ["One", "Two words"]
    try:
        _normalise_brief({"slots": [], "hooks": []}, "light")
    except ModelError:
        pass
    else:
        raise AssertionError("an empty brief must be refused")
