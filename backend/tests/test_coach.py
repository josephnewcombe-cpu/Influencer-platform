"""The coach views: the next step, plain-language verdicts, pause choices and result dates."""

from datetime import UTC, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.integrations.model_client import FakeModelClient
from app.main import create_app
from app.models import BriefFormat, Concept, Confidence, Creator, LeadMetric, TestStatus, Verdict, VerdictCall
from app.services import builder, coach, publisher
from tests.test_publishing import NOW, approve_all, publish_all, setup_test


@pytest.fixture
def storage(tmp_path):
    from app.integrations.storage import LocalStorage

    return LocalStorage(str(tmp_path))


def test_next_step_follows_the_loop(session, fake_ig, cipher, storage):
    creator = Creator(display_name="New")
    session.add(creator)
    session.flush()
    assert coach.next_step(session, creator)["kind"] == "start"

    concept = Concept(creator_id=creator.id, idea="hill repeats")
    session.add(concept)
    session.flush()
    assert coach.next_step(session, creator)["kind"] == "brief"

    builder.create_brief(session, concept, BriefFormat.LIGHT, FakeModelClient())
    session.flush()
    step = coach.next_step(session, creator)
    assert step["kind"] == "film" and step["filled"] == 0 and step["total"] == 1

    # A built test waits for approval; a scheduled one says when the verdict lands.
    creator, acct, test, variants = setup_test(session, fake_ig, cipher)
    step = coach.next_step(session, creator)
    assert step["kind"] == "approve" and step["to_approve"] == len(variants)

    approve_all(session, variants)
    attempts = publisher.schedule_test(session, test, NOW.date(), time(18), seed=3)
    step = coach.next_step(session, creator)
    assert step["kind"] == "waiting"
    last = max(a.scheduled_for for a in attempts)
    assert datetime.fromisoformat(step["results_due"]) == last + timedelta(hours=96)
    assert len(step["timeline"]["posts"]) == len(variants)


def test_refused_trial_puts_the_honest_choice_first(session, fake_ig, cipher, storage):
    creator, acct, test, variants = setup_test(session, fake_ig, cipher, followers=150)
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    publish_all(session, fake_ig, cipher, storage, NOW)
    assert test.status is TestStatus.PAUSED

    step = coach.next_step(session, creator)
    assert step["kind"] == "paused"
    pause = step["pause"]
    assert "200 followers" in pause["body"] and "you have 150" in pause["body"]
    # Waiting can't fix a follower requirement, so it isn't offered.
    assert [c["kind"] for c in pause["choices"]] == ["ordinary"]


def test_trial_cap_offers_waiting_first(session, fake_ig, cipher, storage):
    creator, acct, test, variants = setup_test(session, fake_ig, cipher)
    fake_ig.accounts[acct.ig_user_id].trial_cap = 0
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    publish_all(session, fake_ig, cipher, storage, NOW)
    pause = coach.pause_view(session, test)
    assert pause["choices"][0] == {"kind": "wait", "label": "Try again later", "primary": True}


def _verdict(session, test, call, confidence, evidence):
    v = Verdict(
        test_id=test.id,
        call=call,
        confidence=confidence,
        evidence={"lead_metric": LeadMetric.SHARES_PER_REACH.value, **evidence},
        released_at=datetime.now(UTC),
    )
    session.add(v)
    test.status = TestStatus.READ
    session.flush()
    return v


def test_verdicts_name_the_idea_and_end_in_one_action(session, fake_ig, cipher):
    creator, acct, test, variants = setup_test(session, fake_ig, cipher)

    low = coach.verdict_view(
        session,
        _verdict(
            session, test, VerdictCall.KEEP_TESTING, Confidence.LOW, {"n_read": 1, "n_variants": 6, "min_reach": 300}
        ),
    )
    assert low["concept_idea"] == "bedtime with a toddler"
    assert low["headline"] == "Not enough viewers yet"
    assert "normal for smaller accounts" in low["body"] and "spread" not in low["body"]
    assert low["action"]["kind"] == "rerun"

    flat = coach.verdict_view(
        session,
        _verdict(
            session, test, VerdictCall.KEEP_TESTING, Confidence.LOW, {"test_median": 0.01, "n_read": 6, "n_variants": 6}
        ),
    )
    assert flat["headline"] == "No winner yet, and that's normal"
    assert "median" not in flat["body"] and flat["action"]["kind"] == "new_brief"

    win = coach.verdict_view(
        session,
        _verdict(
            session,
            test,
            VerdictCall.WINNER,
            Confidence.LOW,
            {"test_median": 0.01, "winner_variant_id": str(variants[0].id), "winning_elements": []},
        ),  # fmt: skip
    )
    assert win["headline"] == "You found a winner" and "early read" in win["body"]
    assert win["action"]["kind"] == "stretch"
    assert win["variants"][0]["winner"] and win["variants"][0]["hook"] == variants[0].recipe["hook_text"]

    pivot = coach.verdict_view(
        session, _verdict(session, test, VerdictCall.PIVOT, Confidence.MEDIUM, {"test_median": 0.01})
    )
    assert pivot["action"]["kind"] == "new_concept"


def test_hooks_can_be_edited_before_filming(session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        me = {"X-Creator-Id": client.post("/api/creators", json={"display_name": "Ana"}).json()["id"]}
        concept = client.post("/api/concepts", headers=me, json={"idea": "your first 5k"}).json()
        brief = client.post(f"/api/concepts/{concept['id']}/briefs", headers=me, json={"format": "light"}).json()
        assert brief["concept_idea"] == "your first 5k" and brief["can_build"] is False

        r = client.patch(
            f"/api/briefs/{brief['id']}", headers=me, json={"hooks": ["  My   own hook ", "my own hook", "Another"]}
        )
        assert r.status_code == 200 and r.json()["hooks"] == ["My own hook", "Another"]

        r = client.patch(f"/api/briefs/{brief['id']}", headers=me, json={"hooks": ["Same", "same"]})
        assert r.status_code == 400

        step = client.get("/api/me/next-step", headers=me).json()
        assert step["kind"] == "film" and step["brief_id"] == brief["id"]
