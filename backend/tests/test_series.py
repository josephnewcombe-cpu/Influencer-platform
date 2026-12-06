"""Series: ideas grouped by audience and goal, each series with its own learnings, and the
rules for renaming, moving, archiving, deleting and duplicating an idea."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.db import get_session
from app.domain.verdict import LEAD_METRIC_FOR_GOAL
from app.integrations.model_client import get_model_client
from app.main import create_app
from app.models import (
    BriefFormat,
    Concept,
    Creator,
    Goal,
    Series,
    SeriesStatus,
    Test,
    TestStatus,
)
from app.services import builder, playbook


@pytest.fixture
def client(session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as c:
        yield c


def _creator(client) -> dict:
    r = client.post("/api/creators", json={"display_name": "Maya", "goal": "sell"})
    return {"X-Creator-Id": r.json()["id"]}


def test_an_idea_saved_without_a_series_joins_the_current_one(session):
    creator = Creator(display_name="Sam", goal=Goal.SELL)
    session.add(creator)
    session.flush()
    a = Concept(creator_id=creator.id, idea="first")
    b = Concept(creator_id=creator.id, idea="second")
    session.add_all([a, b])
    session.flush()
    assert a.series_id == b.series_id
    series = session.get(Series, a.series_id)
    assert (series.name, series.goal, series.status) == ("My first series", Goal.SELL, SeriesStatus.ACTIVE)


def test_learnings_stay_in_their_series_until_two_series_agree(session):
    creator = Creator(display_name="Sam")
    session.add(creator)
    session.flush()
    one, two, three = (Series(creator_id=creator.id, name=n) for n in ("One", "Two", "Three"))
    session.add_all([one, two, three])
    session.flush()

    playbook.record(session, creator.id, one.id, "hook", "Nobody tells you this", "works", "Hook won", "t1", 2.0)
    assert playbook.for_brief(session, creator.id, one.id) == ["[works] Hook won"]
    assert playbook.for_brief(session, creator.id, two.id) == []

    playbook.record(session, creator.id, two.id, "hook", "nobody tells you  THIS", "works", "Hook won again", "t2", 1.0)
    shared = playbook.cross_series(session, creator.id)
    assert len(shared) == 1 and shared[0]["series_count"] == 2
    # A third series starts from the pattern the other two found.
    assert playbook.for_brief(session, creator.id, three.id)[0].startswith("[works, in 2 series]")
    # A series that found it itself doesn't hear it twice.
    assert len(playbook.for_brief(session, creator.id, one.id)) == 1


def test_the_series_goal_sets_the_measure_for_new_rounds(session):
    creator = Creator(display_name="Sam", goal=Goal.GROW)
    session.add(creator)
    session.flush()
    series = Series(creator_id=creator.id, name="Sales", goal=Goal.SELL)
    session.add(series)
    session.flush()
    concept = Concept(creator_id=creator.id, series_id=series.id, idea="my product")
    session.add(concept)
    session.flush()
    brief = builder.create_brief(session, concept, BriefFormat.LIGHT, get_model_client())
    test = builder.start_test(session, brief)
    assert test.lead_metric is LEAD_METRIC_FOR_GOAL[Goal.SELL]


def test_series_and_idea_management_through_the_api(client, session):
    me = _creator(client)

    # Finishing setup with one audience starts a series aimed at it.
    hyps = client.post("/api/me/hypotheses", headers=me, json={"labels": ["new runners over 40"]}).json()
    first = client.get("/api/series", headers=me).json()
    assert len(first) == 1 and first[0]["audience"] == "new runners over 40" and first[0]["goal"] == "sell"
    assert first[0]["name"] == "new runners over 40"

    # A second series with a new audience, then an idea in each.
    r = client.post("/api/series", headers=me, json={"name": "Mums", "goal": "grow", "audience": "mums of toddlers"})
    assert r.status_code == 201
    mums = r.json()
    assert mums["audience"] == "mums of toddlers" and mums["mode"] == "explore"
    idea = client.post("/api/concepts", headers=me, json={"idea": "hill   repeats", "series_id": first[0]["id"]}).json()
    assert idea["series_id"] == first[0]["id"]
    concept = session.get(Concept, uuid.UUID(idea["id"]))
    assert concept.hypothesis_id == uuid.UUID(hyps[0]["id"])  # aimed at the series' audience

    # Rename and move while nothing has been tested.
    r = client.patch(f"/api/concepts/{idea['id']}", headers=me, json={"idea": "Hill sprints", "series_id": mums["id"]})
    assert r.status_code == 200 and r.json()["idea"] == "Hill sprints" and r.json()["series_id"] == mums["id"]
    assert str(concept.hypothesis_id) == mums["hypothesis_id"]

    # Duplicate copies the shot list, not the clips or results.
    client.post(f"/api/concepts/{idea['id']}/briefs", headers=me, json={"format": "light"})
    copy = client.post(f"/api/concepts/{idea['id']}/duplicate", headers=me).json()
    assert copy["idea"] == "Hill sprints (copy)" and copy["stage"] == "to_film"

    # Once a round is scheduled, the idea can't move or be deleted, only archived.
    brief_id = client.get(f"/api/concepts/{idea['id']}", headers=me).json()["briefs"][0]["id"]
    session.add(
        Test(
            concept_id=concept.id,
            brief_id=uuid.UUID(brief_id),
            lead_metric=LEAD_METRIC_FOR_GOAL[Goal.GROW],
            status=TestStatus.SCHEDULED,
        )
    )
    session.flush()
    detail = client.get(f"/api/concepts/{idea['id']}", headers=me).json()
    assert detail["can_move"] is False and detail["can_delete"] is False and detail["series_name"] == "Mums"
    r = client.patch(f"/api/concepts/{idea['id']}", headers=me, json={"series_id": first[0]["id"]})
    assert r.status_code == 409 and "Duplicate it" in r.json()["detail"]
    assert client.delete(f"/api/concepts/{idea['id']}", headers=me).status_code == 409

    # Archive hides the idea from lists and the next step; restore brings it back.
    client.post(f"/api/concepts/{idea['id']}/archive", headers=me)
    listed = [c["id"] for c in client.get("/api/concepts", headers=me).json()]
    assert idea["id"] not in listed and copy["id"] in listed
    assert [c["id"] for c in client.get("/api/concepts?archived=true", headers=me).json()] == [idea["id"]]
    assert client.get(f"/api/series/{mums['id']}", headers=me).json()["archived_count"] == 1
    client.post(f"/api/concepts/{idea['id']}/restore", headers=me)
    assert idea["id"] in [c["id"] for c in client.get("/api/concepts", headers=me).json()]

    # An untested idea can be deleted.
    assert client.delete(f"/api/concepts/{copy['id']}", headers=me).status_code == 204
    assert client.get(f"/api/concepts/{copy['id']}", headers=me).status_code == 404

    # Edit a series: rename, goal, test every audience, pause.
    r = client.patch(
        f"/api/series/{mums['id']}",
        headers=me,
        json={"name": "Toddler mums", "goal": "brand", "hypothesis_id": None, "status": "paused"},
    )
    assert r.json()["name"] == "Toddler mums" and r.json()["goal"] == "brand"
    assert r.json()["audience"] is None and r.json()["status"] == "paused"


def test_start_again_wraps_up_series_and_reruns_setup(client, session):
    me = _creator(client)
    client.post("/api/me/hypotheses", headers=me, json={"labels": ["runners", "walkers"]})
    old = client.get("/api/series", headers=me).json()
    assert len(old) == 1 and old[0]["audience"] is None  # two audiences: find out who responds
    client.post("/api/concepts", headers=me, json={"idea": "rest days"})
    client.put("/api/me/onboarding", headers=me, json={"viewer": "runners", "feeling": "slow"})

    assert client.post("/api/me/start-again", headers=me).status_code == 204
    assert client.get("/api/me", headers=me).json()["onboarding"] == {}
    assert client.get("/api/series", headers=me).json() == []
    assert client.get("/api/concepts", headers=me).json() == []
    wrapped = client.get("/api/series?include_wrapped=true", headers=me).json()
    assert [s["status"] for s in wrapped] == ["wrapped"] and wrapped[0]["idea_count"] == 1

    # Setup again starts a fresh series; the old one keeps its ideas.
    client.post("/api/me/hypotheses", headers=me, json={"labels": ["trail runners"]})
    fresh = client.get("/api/series", headers=me).json()
    assert len(fresh) == 1 and fresh[0]["audience"] == "trail runners"
    r = client.post("/api/concepts", headers=me, json={"idea": "x2", "series_id": old[0]["id"]})
    assert r.status_code == 409 and "wrapped up" in r.json()["detail"]


def test_other_creators_series_are_out_of_reach(client):
    me, other = _creator(client), _creator(client)
    theirs = client.post("/api/series", headers=other, json={"name": "Theirs"}).json()
    assert client.get(f"/api/series/{theirs['id']}", headers=me).status_code == 404
    assert (
        client.post("/api/concepts", headers=me, json={"idea": "sneaky", "series_id": theirs["id"]}).status_code == 409
    )
