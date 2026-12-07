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
    assert client.get("/api/me", headers=me).json()["instagram"]["username"].startswith("tester-")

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


def _creator_with_brief(client, session):
    me = {"X-Creator-Id": client.post("/api/creators", json={"display_name": "Ana"}).json()["id"]}
    client.put("/api/me/onboarding", headers=me, json={"viewer": "new runners", "feeling": "too slow to join a club"})
    url = client.get("/api/auth/meta/login", headers=me).json()["url"]
    r = client.get(url, follow_redirects=False)
    client.get(r.headers["location"], follow_redirects=False)
    concept = client.post("/api/concepts", headers=me, json={"idea": "your first 5k"}).json()
    brief = client.post(f"/api/concepts/{concept['id']}/briefs", headers=me, json={"format": "light"}).json()
    return me, brief


def test_upload_resumes_after_a_dropped_connection(client, session, tmp_path):
    me, brief = _creator_with_brief(client, session)
    data = make_clip(tmp_path / "take.mp4", 3).read_bytes()
    total = len(data)
    up = client.post(f"/api/slots/{brief['slots'][0]['id']}/clips", headers=me).json()
    url = up["upload_url"].split("8000", 1)[1]
    cut = total // 3

    # Nothing sent yet.
    r = client.put(url, headers={"Content-Range": f"bytes */{total}"})
    assert r.status_code == 308 and "range" not in r.headers
    # First chunk arrives, then the connection drops.
    r = client.put(url, content=data[:cut], headers={"Content-Range": f"bytes 0-{cut - 1}/{total}"})
    assert r.status_code == 308 and r.headers["range"] == f"bytes=0-{cut - 1}"
    assert client.post(f"/api/clips/{up['clip_id']}/complete", headers=me).status_code == 400  # not finished
    # The phone asks where it got to, and a chunk sent from the wrong place is not written.
    assert client.put(url, headers={"Content-Range": f"bytes */{total}"}).headers["range"] == f"bytes=0-{cut - 1}"
    r = client.put(url, content=data[cut + 5 :], headers={"Content-Range": f"bytes {cut + 5}-{total - 1}/{total}"})
    assert r.status_code == 308 and r.headers["range"] == f"bytes=0-{cut - 1}"
    # Resume from the right place.
    r = client.put(url, content=data[cut:], headers={"Content-Range": f"bytes {cut}-{total - 1}/{total}"})
    assert r.status_code == 204
    assert get_storage().path_for(url.split("/upload/")[1].split("?")[0]).read_bytes() == data
    assert client.post(f"/api/clips/{up['clip_id']}/complete", headers=me).json()["status"] == "ready"


def test_text_style_edit_and_approve_all(client, session, tmp_path):
    from app.models import Variant
    from app.services.builder import render_variant

    me, brief = _creator_with_brief(client, session)
    up = client.post(f"/api/slots/{brief['slots'][0]['id']}/clips", headers=me).json()
    client.put(up["upload_url"].split("8000", 1)[1], content=make_clip(tmp_path / "t.mp4", 3).read_bytes())
    client.post(f"/api/clips/{up['clip_id']}/complete", headers=me)
    test = client.post(f"/api/briefs/{brief['id']}/tests", headers=me).json()
    assert test["text_style"] == "classic" and len(test["variants"]) == 3  # one take x three hooks

    def render_all():
        for v in client.get(f"/api/tests/{test['id']}", headers=me).json()["variants"]:
            if not v["render_path"]:
                render_variant(session, session.get(Variant, uuid.UUID(v["id"])), get_storage())

    # Approve-all only covers variants the creator could watch.
    assert not any(
        v["approved_at"] for v in client.post(f"/api/tests/{test['id']}/approve-all", headers=me).json()["variants"]
    )
    render_all()
    first = client.get(f"/api/tests/{test['id']}", headers=me).json()["variants"][0]

    # A style change applies to every variant, needs a new render, and is remembered.
    r = client.post(f"/api/tests/{test['id']}/text-style", headers=me, json={"style": "label"}).json()
    assert r["text_style"] == "label" and all(v["render_path"] is None for v in r["variants"])
    assert client.post(f"/api/tests/{test['id']}/text-style", headers=me, json={"style": "comic"}).status_code == 400
    assert client.get("/api/me", headers=me).json()["onboarding"]["text_style"] == "label"
    render_all()
    again = client.get(f"/api/tests/{test['id']}", headers=me).json()["variants"][0]
    assert again["render_path"] != first["render_path"]  # new file, so no stale preview

    # Editing a hook un-approves and re-renders that variant only.
    r = client.patch(f"/api/variants/{first['id']}", headers=me, json={"hook_text": "Nobody is too slow"}).json()
    edited = next(v for v in r["variants"] if v["id"] == first["id"])
    assert edited["recipe"]["hook_text"] == "Nobody is too slow" and edited["render_path"] is None
    assert client.patch(f"/api/variants/{first['id']}", headers=me, json={"hook_text": " "}).status_code == 400
    render_all()
    done = client.post(f"/api/tests/{test['id']}/approve-all", headers=me).json()
    assert all(v["approved_at"] for v in done["variants"])
    assert client.post(f"/api/tests/{test['id']}/schedule", headers=me, json={"start": "2026-12-07"}).status_code == 200
    assert client.patch(f"/api/variants/{first['id']}", headers=me, json={"caption": "x"}).status_code == 400

    assert client.get("/api/me/playbook", headers=me).json() == []
    assert client.get("/api/me/hypotheses", headers=me).json() == []
    assert client.post("/api/me/hypotheses/refresh", headers=me).json() == {"updated": 0, "themes": 0}
    assert client.get(f"/api/review/creators/{me['X-Creator-Id']}/backtest", headers=ADMIN).json()["posts"] == 0
