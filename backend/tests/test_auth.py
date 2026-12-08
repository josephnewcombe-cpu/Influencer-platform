"""Sign-in, sessions, reviewer access and Meta's callbacks."""

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import auth
from app.config import Settings, get_settings
from app.db import get_session
from app.integrations import mailer
from app.integrations.storage import get_storage
from app.main import create_app
from app.models import Alert, Creator, IgAccount, LoginToken


@pytest.fixture
def client(session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as c:
        yield c


@pytest.fixture
def settings():
    s = get_settings()
    before = s.model_dump()
    yield s
    for k, v in before.items():
        setattr(s, k, v)


def sign_in(client, email: str) -> dict:
    r = client.post("/api/auth/email/start", json={"email": email})
    assert r.status_code == 200
    token = r.json()["dev_link"].split("token=")[1]
    r = client.post("/api/auth/email/verify", json={"token": token})
    assert r.status_code == 200, r.text
    return {"token": token, **r.json()}


def test_email_link_signs_in_once(client, session):
    assert client.get("/api/me").status_code == 401
    out = sign_in(client, "Sam@Example.com")
    assert out["new"] is True
    assert mailer.outbox[-1][0] == "sam@example.com"
    me = client.get("/api/me").json()
    assert me["email"] == "sam@example.com" and me["reviewer"] is False
    cookie = client.cookies.get("ctp_session")
    assert cookie and "sam@example.com" not in cookie

    # The link is single use, and only its hash is stored.
    assert client.post("/api/auth/email/verify", json={"token": out["token"]}).status_code == 400
    assert session.scalar(select(LoginToken.token_hash)) != out["token"]

    # Signing in again finds the same creator.
    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401
    assert sign_in(client, "sam@example.com")["new"] is False
    assert client.get("/api/me").json()["id"] == me["id"]

    assert client.patch("/api/me", json={"display_name": "Sam", "goal": "sell"}).json()["goal"] == "sell"

    # Sign-up asks once whether they are 18 or over, and the answer sticks.
    assert client.get("/api/me").json()["adult_confirmed"] is False
    client.patch("/api/me", json={"adult": True})
    client.patch("/api/me", json={"adult": False})
    assert client.get("/api/me").json()["adult_confirmed"] is True


def test_http_client_never_logs_request_addresses():
    """Instagram calls carry the access token (and token exchanges the Meta app secret) in the
    address, which the HTTP client logs at INFO. The worker logs at INFO, so those lines must be off."""
    import logging

    import app  # noqa: F401  (sets the levels)

    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpcore").isEnabledFor(logging.INFO)


def test_expired_and_tampered(client, session):
    token = client.post("/api/auth/email/start", json={"email": "a@example.com"}).json()["dev_link"].split("=")[1]
    session.scalar(select(LoginToken)).expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert client.post("/api/auth/email/verify", json={"token": token}).status_code == 400

    sign_in(client, "b@example.com")
    good = client.cookies.get("ctp_session")
    body, sig = good.split(".")
    forged = base64.urlsafe_b64encode(json.dumps({"c": "x", "exp": 9999999999}).encode()).decode().rstrip("=")
    client.cookies.set("ctp_session", f"{forged}.{sig}")
    assert client.get("/api/me").status_code == 401
    # A token signed for one purpose is not accepted for another.
    assert auth.unsign("oauth", good) is None and auth.unsign("session", good) is not None


def test_rate_limit_is_silent(client, session):
    for _ in range(auth.LOGIN_LINKS_PER_HOUR + 2):
        assert client.post("/api/auth/email/start", json={"email": "c@example.com"}).json()["sent"] is True
    assert len(list(session.scalars(select(LoginToken)))) == auth.LOGIN_LINKS_PER_HOUR


def test_invite_only(client, session, settings):
    settings.signup = "invite"
    settings.reviewer_emails = "boss@example.com"
    r = client.post("/api/auth/email/start", json={"email": "stranger@example.com"})
    assert r.json() == {"sent": True}  # same answer, but no link exists
    assert session.scalar(select(LoginToken)) is None

    # An uninvited Instagram account cannot start an account either.
    url = client.get("/api/auth/meta/login").json()["url"]
    r = client.get(client.get(url, follow_redirects=False).headers["location"], follow_redirects=False)
    assert r.headers["location"] == "/?signin=uninvited"
    assert session.scalar(select(Creator)) is None

    sign_in(client, "boss@example.com")
    assert client.get("/api/me").json()["reviewer"] is True
    assert client.post("/api/review/invites", json={"email": "Pilot@Example.com"}).status_code == 201
    assert [c["email"] for c in client.get("/api/review/creators").json()] == ["boss@example.com", "pilot@example.com"]
    client.post("/api/auth/logout")

    assert sign_in(client, "pilot@example.com")["new"] is False
    assert client.get("/api/review/creators").status_code == 403


def test_instagram_login_is_sign_in(client, session):
    url = client.get("/api/auth/meta/login").json()["url"]
    r = client.get(url, follow_redirects=False)
    callback = r.headers["location"]
    r = client.get(callback, follow_redirects=False)
    assert r.headers["location"] == "/?connect=ok"
    me = client.get("/api/me").json()
    assert me["instagram"]["username"] == "tester" and me["email"] is None

    # The callback cannot be replayed: the browser's half of the handshake is gone.
    assert client.get(callback, follow_redirects=False).headers["location"] == "/?connect=expired"

    # Coming back later with the same Instagram account signs into the same creator.
    client.post("/api/auth/logout")
    url = client.get("/api/auth/meta/login").json()["url"]
    client.get(client.get(url, follow_redirects=False).headers["location"], follow_redirects=False)
    assert client.get("/api/me").json()["id"] == me["id"]


def test_callback_needs_this_browser(client, session):
    url = client.get("/api/auth/meta/login").json()["url"]
    callback = client.get(url, follow_redirects=False).headers["location"]
    client.cookies.clear()
    assert client.get(callback, follow_redirects=False).headers["location"] == "/?connect=expired"
    assert session.scalar(select(IgAccount)) is None


def test_cross_site_write_refused(client):
    r = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.post("/api/auth/logout", headers={"Origin": "http://testserver"}).status_code == 204


def signed_request(payload: dict, secret: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=")
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).rstrip(b"=")
    return f"{sig.decode()}.{body.decode()}"


def connect(client, session) -> IgAccount:
    url = client.get("/api/auth/meta/login").json()["url"]
    client.get(client.get(url, follow_redirects=False).headers["location"], follow_redirects=False)
    return session.scalar(select(IgAccount))


def test_meta_deauthorise(client, session, settings):
    settings.meta_app_secret = "app-secret"
    acct = connect(client, session)
    req = signed_request({"algorithm": "HMAC-SHA256", "user_id": acct.meta_user_id}, "app-secret")
    assert client.post("/auth/meta/deauthorize", data={"signed_request": req}).status_code == 200
    session.refresh(acct)
    assert acct.disconnected_at is not None and acct.token_ciphertext is None
    assert session.scalar(select(Alert)).kind == "instagram_disconnected"
    assert client.get("/api/me").json()["instagram"] is None


def test_meta_data_deletion(client, session, settings):
    settings.meta_app_secret = "app-secret"
    acct = connect(client, session)
    creator_id, user_id = acct.creator_id, acct.meta_user_id
    storage = get_storage()
    clip = storage.path_for(f"clips/{creator_id}/slot/take.mp4")
    clip.write_bytes(b"video")

    bad = signed_request({"algorithm": "HMAC-SHA256", "user_id": user_id}, "wrong-secret")
    assert client.post("/auth/meta/data-deletion", data={"signed_request": bad}).status_code == 400
    assert session.get(Creator, creator_id) is not None

    good = signed_request({"algorithm": "HMAC-SHA256", "user_id": user_id}, "app-secret")
    r = client.post("/auth/meta/data-deletion", data={"signed_request": good})
    assert r.status_code == 200
    out = r.json()
    assert out["url"].endswith(f"/deletion?code={out['confirmation_code']}")
    assert session.scalar(select(Creator)) is None and session.scalar(select(IgAccount)) is None
    assert not clip.exists()
    assert client.get("/api/auth/deletion-status", params={"code": out["confirmation_code"]}).json()["status"] == (
        "completed"
    )
    assert client.get("/api/me").status_code == 401  # the old session points at nobody


def test_delete_me_removes_media_and_session(client, session):
    sign_in(client, "gone@example.com")
    cid = client.get("/api/me").json()["id"]
    f = get_storage().path_for(f"renders/{cid}/t/v.mp4")
    f.write_bytes(b"x")
    assert client.delete("/api/me").status_code == 204
    assert not f.exists() and client.get("/api/me").status_code == 401
    assert session.scalar(select(LoginToken)) is None


def test_production_refuses_dev_defaults():
    s = Settings(env="prod", _env_file=None)
    assert len(s.production_problems()) >= 4
    ok = Settings(
        env="prod",
        session_secret="x" * 40,
        token_encryption_key="k",
        public_base_url="https://app.example",
        mail_mode="smtp",
        storage="gcs",
        gcs_bucket="b",
        _env_file=None,
    )
    assert ok.production_problems() == []


def test_smtp_delivery(monkeypatch, settings):
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent["tls"] = True

        def login(self, user, password):
            sent["login"] = (user, password)

        def send_message(self, msg):
            sent["msg"] = msg

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    settings.mail_mode, settings.smtp_host, settings.smtp_user, settings.smtp_password = "smtp", "smtp.test", "u", "p"
    settings.mail_from = "Creator testing <hello@example.com>"
    mailer.send_login_link("sam@example.com", "https://app.example/signin?token=abc")
    assert sent["server"] == ("smtp.test", 587) and sent["tls"] and sent["login"] == ("u", "p")
    assert sent["msg"]["To"] == "sam@example.com"
    assert "https://app.example/signin?token=abc" in sent["msg"].get_body(("plain",)).get_content()


def _google_start(client, settings):
    settings.google_client_id = "cid.apps.googleusercontent.com"
    settings.google_client_secret = "shh"
    assert client.get("/api/auth/options").json()["google"] is True
    url = client.get("/api/auth/google/login").json()["url"]
    assert url.startswith("https://accounts.google.com/") and "redirect_uri=" in url
    return url.split("state=")[1].split("&")[0]


def test_google_sign_in(client, settings, monkeypatch):
    from urllib.parse import unquote

    settings.signup = "open"
    state = unquote(_google_start(client, settings))
    monkeypatch.setattr(auth, "google_exchange", lambda code: {"email": "Gee@Example.com", "email_verified": True})
    r = client.get(f"/auth/google/callback?state={state}&code=abc", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/?signin=ok"
    assert client.get("/api/me").json()["email"] == "gee@example.com"


def test_google_sign_in_refuses_bad_state_and_uninvited(client, settings, monkeypatch):
    from urllib.parse import unquote

    settings.signup = "invite"
    state = unquote(_google_start(client, settings))
    monkeypatch.setattr(auth, "google_exchange", lambda code: {"email": "who@example.com", "email_verified": True})
    r = client.get("/auth/google/callback?state=forged.x&code=abc", follow_redirects=False)
    assert r.headers["location"] == "/?signin=expired"
    state = unquote(_google_start(client, settings))  # the refusal cleared this browser's cookie
    r = client.get(f"/auth/google/callback?state={state}&code=abc", follow_redirects=False)
    assert r.headers["location"] == "/?signin=uninvited_google"
    assert client.get("/api/me").status_code == 401

    monkeypatch.setattr(auth, "google_exchange", lambda code: {"email": "who@example.com", "email_verified": False})
    settings.signup = "open"
    state = unquote(_google_start(client, settings))
    r = client.get(f"/auth/google/callback?state={state}&code=abc", follow_redirects=False)
    assert r.headers["location"] == "/?signin=failed"


def test_google_off_without_client_id(client, settings):
    settings.google_client_id = ""
    assert client.get("/api/auth/options").json()["google"] is False
    assert client.get("/api/auth/google/login").status_code == 404
