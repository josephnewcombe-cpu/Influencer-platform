"""The whole loop through the HTTP API on fake Instagram and a fake model."""

import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import get_session
from app.integrations.crypto import get_cipher
from app.integrations.instagram import MediaItem, get_instagram_client
from app.integrations.storage import get_storage
from app.main import create_app
from app.models import IgAccount, Post, Test
from app.services import accounts, collector, publisher
from tests.conftest import make_clip

ADMIN = {"X-Admin-Token": "test-admin"}


@pytest.fixture
def client(session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as c:
        yield c


def test_full_loop(client, session, tmp_path):
    r = client.post("/api/creators", json={"display_name": "Sam", "goal": "grow"})
    me = {"X-Creator-Id": r.json()["id"]}

    # Onboarding: viewer -> suggestions -> pick three hypotheses
    r = client.put("/api/me/onboarding", headers=me, json={"viewer": "mums of toddlers", "feeling": "alone at 3am"})
    labels = r.json()["suggestions"][:3]
    hyps = client.post("/api/me/hypotheses", headers=me, json={"labels": labels}).json()
    assert len(hyps) == 3

    # Connect Instagram through the (fake) Meta login and read the back catalogue
    url = client.get("/api/auth/meta/login", headers=me).json()["url"]
    r = client.get(url, follow_redirects=False)
    r = client.get(r.headers["location"], follow_redirects=False)
    assert r.headers["location"] == "/?connect=ok"
    acct = session.scalar(select(IgAccount))
    ig = get_instagram_client()
    for i in range(8):
        ig.accounts[acct.ig_user_id].media.append(
            MediaItem(f"old{i}{acct.ig_user_id}", f"Old reel {i}", acct.connected_at - timedelta(days=i + 1))
        )
    accounts.ingest_back_catalogue(session, acct, ig, get_cipher())
    audit = client.get("/api/me/audit", headers=me).json()
    assert audit["status"] == "ready" and audit["reels_read"] == 20
    assert client.get("/api/me", headers=me).json()["instagram"]["username"] == "tester"

    # Concept -> light brief -> two takes uploaded
    concept = client.post(
        "/api/concepts", headers=me, json={"idea": "the 3am wake-up", "hypothesis_id": hyps[0]["id"]}
    ).json()
    brief = client.post(f"/api/concepts/{concept['id']}/briefs", headers=me, json={"format": "light"}).json()
    slot = brief["slots"][0]
    assert slot["kind"] == "light_clip" and len(brief["hooks"]) == 3
    for i in range(2):
        up = client.post(f"/api/slots/{slot['id']}/clips", headers=me).json()
        data = make_clip(tmp_path / f"take{i}.mp4", 3 + i).read_bytes()
        assert client.put(up["upload_url"].split("8000", 1)[1], content=data).status_code == 204
        done = client.post(f"/api/clips/{up['clip_id']}/complete", headers=me).json()
        assert done["status"] == "ready", done

    # Build, render, approve, schedule
    test = client.post(f"/api/briefs/{brief['id']}/tests", headers=me).json()
    assert len(test["variants"]) == 6
    r = client.post(f"/api/tests/{test['id']}/schedule", headers=me, json={"start": "2026-12-07"})
    assert r.status_code == 400 and "approval" in r.json()["detail"]

    from app.models import Variant
    from app.services.builder import render_variant

    for v in test["variants"]:
        render_variant(session, session.get(Variant, uuid.UUID(v["id"])), get_storage())
        client.post(f"/api/variants/{v['id']}/approve", headers=me, json={})
    r = client.post(f"/api/tests/{test['id']}/schedule", headers=me, json={"start": "2026-12-07", "per_day": 3})
    assert r.status_code == 200, r.json()
    assert all(v["publish"]["status"] == "scheduled" for v in r.json()["variants"])

    # Worker side: publish everything, then collect 72-hour readings
    t = session.get(Test, uuid.UUID(test["id"]))
    far = max(v["publish"]["scheduled_for"] for v in r.json()["variants"])
    when = datetime.fromisoformat(far) + timedelta(minutes=1)
    for a in publisher.due_attempts(session, when):
        assert publisher.execute_attempt(session, a, ig, get_cipher(), get_storage(), now=when, sleep=lambda s: None)
    assert t.status.value == "live"
    collector.run_collector(session, ig, get_cipher(), now=when + timedelta(hours=73))
    assert session.scalar(select(Post).where(Post.variant_id.is_not(None), Post.is_trial.is_(True)))

    # Verdict: computed, held for review, invisible to the creator until released
    assert client.post(f"/api/review/tests/{test['id']}/verdict").status_code == 403
    verdict = client.post(f"/api/review/tests/{test['id']}/verdict", headers=ADMIN).json()
    assert verdict["call"] in ("winner", "keep_testing", "pivot")
    assert verdict["evidence"]["lead_metric"] == "shares_per_reach"
    assert client.get("/api/me/verdicts", headers=me).json() == []
    client.post(f"/api/review/verdicts/{verdict['id']}/release", headers=ADMIN, json={"reviewer": "joe"})
    assert len(client.get("/api/me/verdicts", headers=me).json()) == 1

    # Another creator cannot see this test
    other = {"X-Creator-Id": client.post("/api/creators", json={}).json()["id"]}
    assert client.get(f"/api/tests/{test['id']}", headers=other).status_code == 404

    # Data deletion
    assert client.delete("/api/me", headers=me).status_code == 204
    assert client.get("/api/me", headers=me).status_code == 401
    from app.models import Comment, MetricSnapshot, ModelCall

    cid = uuid.UUID(me["X-Creator-Id"])
    assert session.scalar(select(ModelCall).where(ModelCall.creator_id == cid)) is None
    assert session.scalar(select(Post)) is None
    assert session.scalar(select(MetricSnapshot)) is None
    assert session.scalar(select(Comment)) is None
