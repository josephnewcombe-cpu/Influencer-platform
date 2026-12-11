"""Questions a creator asks about her own reels: read, answered from past reels, settled by a test."""

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import get_session
from app.domain import render
from app.domain.recipe import Recipe
from app.integrations.model_client import FakeModelClient
from app.integrations.storage import LocalStorage
from app.main import create_app
from app.models import (
    Concept,
    Confidence,
    Creator,
    MetricSnapshot,
    PlaybookEntry,
    Post,
    Question,
    SnapshotAge,
    TagSet,
    Test,
    TestStatus,
    Variant,
    Verdict,
    VerdictCall,
)
from app.services import accounts, builder, questions, tagging, verdicts
from app.services.accounts import token_for
from tests.test_loop import NOW, setup

WHEN = datetime(2026, 12, 1, tzinfo=UTC)


def _account(session, fake_ig, cipher):
    creator = Creator(display_name="Sam")
    session.add(creator)
    session.flush()
    return creator, accounts.connect_account(session, creator, "sam", fake_ig, cipher)


def _reel(session, acct, i, *, shares, background="no_box", font="plain", watched=True, reach=2000, views=None):
    post = Post(
        ig_account_id=acct.id, ig_media_id=f"q{i}", caption=f"Reel {i}", duration_s=12.0,
        published_at=WHEN - timedelta(days=i), permalink=f"https://ig.example/p/q{i}",
        thumbnail_url=f"https://cdn.example/q{i}.jpg",
    )  # fmt: skip
    session.add(post)
    session.flush()
    session.add(
        MetricSnapshot(
            post_id=post.id, age=SnapshotAge.D7, taken_at=WHEN, views=views or reach, reach=reach, shares=shares
        )
    )
    tags = {"hook_text": f"Opening {i}", "summary": f"Moment {i}", "format": "clip_with_text"}
    tags |= {"text_background": background, "text_font": font, "text_position": "top"}
    session.add(TagSet(post_id=post.id, vocabulary_version=3, source="video" if watched else "caption", tags=tags))
    session.flush()
    return post


def test_a_background_question_is_answered_from_watched_reels_with_evidence(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(6):
        _reel(session, acct, i, shares=60 + i, background="white_box")  # about 30 per 1,000
    for i in range(6, 12):
        _reel(session, acct, i, shares=20 + i, background="no_box")  # about 13 per 1,000
    # Read from the caption alone: its look was never seen, so it never counts.
    for i in range(12, 16):
        _reel(session, acct, i, shares=500, background="white_box", watched=False)

    q = questions.ask(
        session, creator, "does text on a white background do better than text without a bg?", FakeModelClient()
    )
    assert q.reading["trait"] == "text_background" and q.reading["sides"] == ["white_box", "no_box"]
    out = questions.view(session, creator, q)
    a = out["answer"]
    assert a["confidence"] == "clear" and a["best"] == "white_box" and a["measure"] == "shares"
    assert [s["reels"] for s in a["sides"]] == [6, 6]
    assert a["sides"][0]["label"] == "White background" and len(a["sides"][0]["examples"]) == 3
    assert "clearly better" in a["line"] and a["caveat"] == questions.CAVEAT
    # The app can draw both looks, so a test can settle it: two openings, each in both looks.
    offer = out["offer"]
    assert offer["factor"] == "style" and [lk["value"] for lk in offer["looks"]] == ["label", "classic"]
    assert offer["versions"] == 4


def test_a_font_question_about_followers_says_what_it_measures_and_offers_every_font(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    fonts = ["plain", "bold", "serif"]
    for i in range(9):
        _reel(session, acct, i, shares=30 + (i % 3), font=fonts[i % 3])
    q = questions.ask(session, creator, "which font is best at converting followers", FakeModelClient())
    assert q.reading == {**q.reading, "trait": "text_font", "sides": [], "measure": "follows"}
    out = questions.view(session, creator, q)
    assert out["answer"]["note"] == questions.FOLLOWS_NOTE
    assert out["answer"]["confidence"] == "even" and out["answer"]["best"] is None
    assert {s["value"] for s in out["answer"]["sides"]} == set(fonts)  # fonts never seen are left out
    assert len(out["offer"]["looks"]) == 5 and out["offer"]["openings"] == 1 and out["offer"]["versions"] == 5


def test_too_few_reels_and_unreadable_questions_say_so_plainly(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(4):
        _reel(session, acct, i, shares=40, background="white_box")
    _reel(session, acct, 4, shares=10, background="dark_box")
    q = questions.ask(session, creator, "Does a white background help?", FakeModelClient())
    a = questions.view(session, creator, q)["answer"]
    # One look asked about on its own is compared with everything else.
    assert [s["label"] for s in a["sides"]] == ["White background", "Everything else"]
    assert a["confidence"] == "too_few" and "at least 3" in a["line"]

    odd = questions.ask(session, creator, "Should I wear red more often?", FakeModelClient())
    out = questions.view(session, creator, odd)
    assert odd.status == "unclear" and out["answer"] is None and "background behind the words" in out["unclear"]
    with pytest.raises(questions.QuestionError):
        questions.ask(session, creator, "red?", FakeModelClient())


def test_shares_too_rare_to_compare_falls_back_to_views(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(10):
        _reel(session, acct, i, shares=0, background="white_box" if i < 5 else "no_box", views=900 if i < 5 else 300)
    q = questions.ask(session, creator, "white background or no background for shares?", FakeModelClient())
    a = questions.answer(session, creator, q.reading)
    assert a["measure"] == "views" and "compares views instead" in a["note"] and a["best"] == "white_box"


def test_a_question_test_changes_only_the_look_and_its_verdict_answers_the_question(
    session, fake_ig, cipher, tmp_path, monkeypatch
):
    from tests.conftest import make_clip

    creator, acct, _ = setup(session, fake_ig, cipher, tmp_path, n=6)
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    reel = make_clip(tmp_path / "best.mp4", seconds=4)

    @contextmanager
    def fetched(source):
        yield str(reel)

    monkeypatch.setattr(tagging, "local_video", fetched)
    post = session.scalars(select(Post).where(Post.ig_account_id == acct.id)).first()
    storage = LocalStorage(str(tmp_path / "store"))
    token = token_for(session, acct, fake_ig, cipher, NOW)
    q = questions.ask(session, creator, "Is a dark box better than no background?", FakeModelClient())
    assert q.reading["sides"] == ["dark_box", "no_box"]

    test, variants = questions.start_test(session, creator, q, post, fake_ig, token, storage, FakeModelClient())
    recipes = [Recipe.model_validate(v.recipe) for v in variants]
    assert len(variants) == 4 and q.status == "testing" and q.test_id == test.id
    # Every opening appears in both looks, and nothing else differs.
    hooks = {r.hook_text for r in recipes}
    assert len(hooks) == 2 and all(
        {r.text_style for r in recipes if r.hook_text == h} == {"shade", "classic"} for h in hooks
    )
    assert len({r.caption for r in recipes}) == 1 and len({r.light_clip_id for r in recipes}) == 1
    assert len({r.meaning_key() for r in recipes}) == 4  # distinct tests, not copies
    assert recipes[0].elements()["style"] in ("shade", "classic")
    with pytest.raises(builder.BuildError):
        builder.set_text_style(session, test, "label")  # the look is what this test compares
    with pytest.raises(questions.QuestionError):
        questions.start_test(session, creator, q, post, fake_ig, token, storage, FakeModelClient())
    assert builder.render_variant(session, variants[0], storage)

    # The verdict comes back with the dark box ahead; releasing it answers the question.
    test.status = TestStatus.READ
    evidence = {
        "element_effects": [{"element_type": "style", "level": "shade", "effect_in_spreads": 3.1}],
        "winning_elements": [
            {"element_type": "style", "level": "shade", "label": "words on a dark box", "effect_in_spreads": 3.1}
        ],
    }
    v = Verdict(test_id=test.id, call=VerdictCall.WINNER, confidence=Confidence.MEDIUM, evidence=evidence)
    session.add(v)
    session.flush()
    verdicts.release_verdict(session, v, "reviewer")
    assert q.status == "settled" and q.result["outcome"] == "winner" and q.result["best_label"] == "Dark box"
    assert creator.onboarding["text_style"] == "shade"  # later tests and Try this today draw words this way
    entry = session.scalar(select(PlaybookEntry).where(PlaybookEntry.element_type == "style"))
    assert entry and "dark box" in entry.finding
    assert questions.view(session, creator, q)["result"]["line"].startswith("Dark box won")


def test_versions_the_app_made_carry_their_exact_look_into_the_tags(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    concept = Concept(creator_id=creator.id, idea="x")
    session.add(concept)
    session.flush()
    test = Test(concept_id=concept.id, lead_metric="shares_per_reach")
    session.add(test)
    session.flush()
    recipe = Recipe(format="light", light_clip_id=concept.id, hook_text="Hi", text_style="label", font="serif")
    variant = Variant(test_id=test.id, recipe=recipe.model_dump(mode="json"))
    session.add(variant)
    session.flush()
    mine = Post(ig_account_id=acct.id, ig_media_id="v1", variant_id=variant.id, published_at=WHEN)
    theirs = Post(ig_account_id=acct.id, ig_media_id="v2", published_at=WHEN)
    session.add_all([mine, theirs])
    session.flush()
    guessed = {"text_background": "dark_box", "text_font": "bold", "text_position": "bottom"}
    assert tagging.with_known_text(session, mine, guessed, watched=True) == {
        "text_background": "white_box", "text_font": "serif", "text_position": "top"
    }  # fmt: skip
    assert set(tagging.with_known_text(session, theirs, guessed, watched=False).values()) == {"no_text"}
    assert tagging.with_known_text(session, theirs, guessed, watched=True) == guessed


def test_each_font_renders_with_its_own_file():
    for name in render.FONTS:
        path, size = render.font_for(name)
        if render.FONTS[name]["file"]:
            assert path.endswith(render.FONTS[name]["file"]) and size == render.FONTS[name]["size"]
    cmd = render.build_command(["a.mp4"], "out.mp4", hook_text="Hello", font="typewriter")
    assert "CourierPrime-Bold.ttf" in " ".join(cmd) and "fontsize=60" in " ".join(cmd)
    # A recipe without words has no look to compare.
    assert "style" not in Recipe(format="light", light_clip_id=uuid.uuid4()).elements()


def test_asking_over_the_api(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(8):
        _reel(session, acct, i, shares=50 if i < 4 else 20, background="white_box" if i < 4 else "no_box")
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    me = {"X-Creator-Id": str(creator.id)}
    with TestClient(app) as client:
        r = client.post("/api/me/questions", headers=me, json={"text": "White background vs no background?"})
        assert r.status_code == 201, r.text
        qid = r.json()["id"]
        assert r.json()["answer"]["best"] == "white_box"
        listed = client.get("/api/me/questions", headers=me).json()
        assert listed["questions"][0]["id"] == qid and listed["examples"]
        assert client.get(f"/api/me/questions/{qid}", headers=me).json()["about"] == "background behind the words"
        assert client.delete(f"/api/me/questions/{qid}", headers=me).status_code == 204
        assert session.get(Question, qid) is None
