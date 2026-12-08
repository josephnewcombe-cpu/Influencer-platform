"""Sign-in: who is making a request, and the routes that establish it.

A creator signs in by a single-use emailed link, with Google, or with Instagram (Meta login). Either way the
browser ends up holding a signed, HttpOnly session cookie. Reviewers are creators whose email is
on the CTP_REVIEWER_EMAILS list. Meta's two required callbacks (data deletion and deauthorise)
live here too, since they are authenticated by Meta's signature rather than a session.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, Form, Header, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.integrations import mailer
from app.integrations.crypto import get_cipher
from app.integrations.instagram import InstagramError, NoInstagramAccount, get_instagram_client
from app.integrations.storage import get_storage
from app.models import Creator, LoginToken
from app.services import accounts, setup
from app.worker import jobs

log = logging.getLogger(__name__)
router = APIRouter()

LOGIN_LINK_TTL = timedelta(minutes=15)
LOGIN_LINKS_PER_HOUR = 5
OAUTH_TTL_S = 600
OAUTH_COOKIE = "ctp_oauth"


# --- Signed values ----------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(purpose: str, body: str) -> str:
    key = get_settings().session_secret.encode()
    return _b64(hmac.new(key, f"{purpose}:{body}".encode(), hashlib.sha256).digest())


def sign(purpose: str, payload: dict, ttl_s: int) -> str:
    """A tamper-proof token that is only valid for one purpose and until it expires."""
    body = _b64(json.dumps({**payload, "exp": int(time.time()) + ttl_s}, separators=(",", ":")).encode())
    return f"{body}.{_mac(purpose, body)}"


def unsign(purpose: str, token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    body, _, sig = token.partition(".")
    if not hmac.compare_digest(_mac(purpose, body), sig):
        return None
    try:
        payload = json.loads(_unb64(body))
    except ValueError:
        return None
    return payload if payload.get("exp", 0) > time.time() else None


# --- Session cookie ---------------------------------------------------------------------


def _cookie_name() -> str:
    # The __Host- prefix makes browsers refuse the cookie unless it is Secure and host-only.
    return "__Host-ctp_session" if get_settings().is_prod else "ctp_session"


def start_session(response: Response, creator: Creator) -> None:
    s = get_settings()
    max_age = s.session_days * 86400
    response.set_cookie(
        _cookie_name(),
        sign("session", {"c": str(creator.id)}, max_age),
        max_age=max_age,
        httponly=True,
        secure=s.is_prod,
        samesite="lax",
        path="/",
    )


def end_session(response: Response) -> None:
    response.delete_cookie(_cookie_name(), path="/", httponly=True, secure=get_settings().is_prod, samesite="lax")


def _session_creator(request: Request, session: Session) -> Creator | None:
    payload = unsign("session", request.cookies.get(_cookie_name()))
    if payload is None:
        return None
    try:
        return session.get(Creator, uuid.UUID(payload["c"]))
    except (KeyError, ValueError):
        return None


def optional_creator(
    request: Request,
    x_creator_id: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> Creator | None:
    if x_creator_id and not get_settings().is_prod:
        # Development and tests only: act as a creator by id, without the sign-in round trip.
        try:
            return session.get(Creator, uuid.UUID(x_creator_id))
        except ValueError:
            return None
    return _session_creator(request, session)


def current_creator(creator: Creator | None = Depends(optional_creator)) -> Creator:
    if creator is None:
        raise HTTPException(401, "Sign in first.")
    return creator


def is_reviewer(creator: Creator | None) -> bool:
    return bool(creator and creator.email and creator.email.lower() in get_settings().reviewers)


def require_reviewer(
    x_admin_token: str | None = Header(default=None), creator: Creator | None = Depends(optional_creator)
) -> str:
    """Who is reviewing: a signed-in reviewer's email, or "admin-token" for scripted access."""
    expected = get_settings().admin_token
    if expected and x_admin_token and secrets.compare_digest(expected, x_admin_token):
        return "admin-token"
    if is_reviewer(creator):
        return creator.email
    raise HTTPException(403, "Reviewer access only.")


# --- Email link sign-in -----------------------------------------------------------------


class EmailIn(BaseModel):
    email: EmailStr


class TokenIn(BaseModel):
    token: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def may_join(session: Session, email: str) -> bool:
    s = get_settings()
    if s.signup == "open" or email in s.reviewers:
        return True
    return session.scalar(select(Creator.id).where(Creator.email == email)) is not None


@router.post("/auth/email/start")
def email_start(body: EmailIn, session: Session = Depends(get_session)):
    """Email a sign-in link. The answer is the same whether or not the address may join, so the
    form cannot be used to find out who is on the pilot."""
    s = get_settings()
    email = body.email.lower()
    now = datetime.now(UTC)
    out: dict = {"sent": True}
    recent = session.scalar(
        select(func.count())
        .select_from(LoginToken)
        .where(LoginToken.email == email, LoginToken.created_at > now - timedelta(hours=1))
    )
    if not may_join(session, email) or recent >= LOGIN_LINKS_PER_HOUR:
        return out
    token = secrets.token_urlsafe(32)
    session.add(LoginToken(email=email, token_hash=_hash(token), expires_at=now + LOGIN_LINK_TTL))
    link = f"{s.public_base_url.rstrip('/')}/signin?token={token}"
    try:
        mailer.send_login_link(email, link)
    except Exception as exc:
        session.rollback()
        log.exception("could not send sign-in email")
        raise HTTPException(502, "We couldn't send the email just now. Try again in a minute.") from exc
    session.commit()
    if s.mail_mode == "console" and not s.is_prod:
        out["dev_link"] = link  # no mail server in development: hand the link straight back
    return out


@router.post("/auth/email/verify")
def email_verify(body: TokenIn, response: Response, session: Session = Depends(get_session)):
    """Exchange the emailed token for a session. The web page posts it, so a mail scanner that
    merely opens the link does not use it up."""
    now = datetime.now(UTC)
    row = session.scalar(select(LoginToken).where(LoginToken.token_hash == _hash(body.token)).with_for_update())
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise HTTPException(400, "This sign-in link has expired or was already used. Ask for a new one.")
    row.used_at = now
    creator = session.scalar(select(Creator).where(Creator.email == row.email))
    new = creator is None
    if new:
        if not may_join(session, row.email):
            raise HTTPException(403, "This email is not on the pilot list.")
        creator = Creator(email=row.email)
        session.add(creator)
    session.commit()
    start_session(response, creator)
    return {"ok": True, "new": new}


@router.post("/auth/logout", status_code=204)
def logout():
    response = Response(status_code=204)
    end_session(response)
    return response


# --- Google sign-in ---------------------------------------------------------------------

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
GOOGLE_COOKIE = "ctp_google"


def _google_redirect_uri() -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/auth/google/callback"


def google_exchange(code: str) -> dict:
    """Swap the code for Google's ID token and return its claims. The token comes straight from
    Google over TLS in answer to our client secret, so, as Google's guide allows, its claims are
    read without checking the signature; the audience, issuer and expiry are still checked."""
    s = get_settings()
    r = httpx.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret,
            "redirect_uri": _google_redirect_uri(),
            "grant_type": "authorization_code",
        },
        timeout=15,
    )
    r.raise_for_status()
    id_token = r.json()["id_token"]
    claims = json.loads(_unb64(id_token.split(".")[1]))
    if claims.get("aud") != s.google_client_id or claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("ID token is not for this app")
    if claims.get("exp", 0) < time.time():
        raise ValueError("ID token expired")
    return claims


@router.get("/auth/google/login")
def google_login(response: Response):
    """Start Google sign-in. Like Meta login, the state is signed and tied to this browser."""
    s = get_settings()
    if not s.google_client_id:
        raise HTTPException(404, "Google sign-in is not set up.")
    nonce = secrets.token_urlsafe(16)
    state = sign("google", {"n": nonce}, OAUTH_TTL_S)
    response.set_cookie(
        GOOGLE_COOKIE, nonce, max_age=OAUTH_TTL_S, httponly=True, secure=s.is_prod, samesite="lax", path="/"
    )
    q = {
        "client_id": s.google_client_id,
        "redirect_uri": _google_redirect_uri(),
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "prompt": "select_account",
    }
    return {"url": f"{GOOGLE_AUTH_URL}?{urlencode(q)}"}


def _google_back(outcome: str) -> RedirectResponse:
    response = RedirectResponse(f"/?{outcome}")
    response.delete_cookie(GOOGLE_COOKIE, path="/")
    return response


@router.get("/auth/google/callback")
def google_callback(
    request: Request,
    state: str = "",
    code: str | None = None,
    error: str | None = None,
    session: Session = Depends(get_session),
):
    payload = unsign("google", state)
    nonce = request.cookies.get(GOOGLE_COOKIE)
    if payload is None or not nonce or not secrets.compare_digest(payload.get("n", ""), nonce):
        return _google_back("signin=expired")
    if error or not code:
        return _google_back("signin=cancelled")
    try:
        claims = google_exchange(code)
    except (httpx.HTTPError, KeyError, ValueError):
        log.exception("Google sign-in failed")
        return _google_back("signin=failed")
    email = str(claims.get("email", "")).lower()
    if not email or claims.get("email_verified") is not True:
        return _google_back("signin=failed")
    creator = session.scalar(select(Creator).where(Creator.email == email))
    if creator is None:
        if not may_join(session, email):
            return _google_back("signin=uninvited_google")
        creator = Creator(email=email)
        session.add(creator)
    session.commit()
    response = _google_back("signin=ok")
    start_session(response, creator)
    return response


# --- Instagram (Meta login) -------------------------------------------------------------


def instagram_sign_in_available() -> bool:
    """Signing in with Instagram needs the real Meta login. With the stand-in, everyone would be
    the same pretend account, which is fine on a laptop and not on the internet."""
    s = get_settings()
    return s.instagram_mode == "live" or not s.is_prod


@router.get("/auth/options")
def auth_options():
    """What the sign-in screen should offer."""
    s = get_settings()
    return {
        "instagram": instagram_sign_in_available(),
        "google": bool(s.google_client_id),
        "invite_only": s.signup != "open",
        # With Unified Login the creator shares their Instagram account directly: no Facebook Page.
        "page_needed": not s.meta_login_config_id,
    }


@router.get("/auth/meta/login")
def meta_login(response: Response, creator: Creator | None = Depends(optional_creator)):
    """Start Meta login. Signed in, it connects Instagram; signed out, it is also the sign-in.

    The state is signed and tied to this browser by a cookie, so a callback cannot be replayed
    into someone else's session and nothing is held in server memory.
    """
    if creator is None and not instagram_sign_in_available():
        raise HTTPException(404, "Sign in with your email first.")
    nonce = secrets.token_urlsafe(16)
    state = sign("oauth", {"c": str(creator.id) if creator else None, "n": nonce}, OAUTH_TTL_S)
    response.set_cookie(
        OAUTH_COOKIE, nonce, max_age=OAUTH_TTL_S, httponly=True, secure=get_settings().is_prod, samesite="lax", path="/"
    )
    return {"url": get_instagram_client().login_url(state)}


@router.get("/auth/meta/fake-dialog")
def fake_dialog(state: str):
    if get_settings().instagram_mode != "fake":
        raise HTTPException(404)
    # Stand-in for Meta's dialog. A signed-in creator gets a pretend account of their own;
    # signed out, everyone is the same "tester", which is what makes it a sign-in in dev.
    creator_id = (unsign("oauth", state) or {}).get("c")
    code = f"tester-{creator_id[:6]}" if creator_id else "tester"
    return RedirectResponse(f"/auth/meta/callback?state={state}&code={code}")


def _back(outcome: str) -> RedirectResponse:
    response = RedirectResponse(f"/?{outcome}")
    response.delete_cookie(OAUTH_COOKIE, path="/")
    return response


@router.get("/auth/meta/callback")
def meta_callback(
    request: Request,
    state: str = "",
    code: str | None = None,
    error: str | None = None,
    session: Session = Depends(get_session),
):
    payload = unsign("oauth", state)
    nonce = request.cookies.get(OAUTH_COOKIE)
    if payload is None or not nonce or not secrets.compare_digest(payload.get("n", ""), nonce):
        log.warning("Meta login came back without a matching browser cookie or state")
        return _back("connect=expired")
    if error or not code:
        return _back("connect=cancelled")
    ig, cipher = get_instagram_client(), get_cipher()
    try:
        if payload.get("c"):
            creator = session.get(Creator, uuid.UUID(payload["c"]))
            if creator is None:
                return _back("connect=expired")
            acct = accounts.connect_account(session, creator, code, ig, cipher)
        else:
            acct = accounts.sign_in_with_instagram(session, code, ig, cipher, get_settings().signup == "open")
            if acct is None:
                return _back("signin=uninvited")
            creator = session.get(Creator, acct.creator_id)
    except accounts.AccountUnavailable:
        session.rollback()
        return _back("connect=taken")
    except NoInstagramAccount as exc:
        session.rollback()
        pages = getattr(exc, "pages", None)
        log.warning("Meta login found no Instagram account (%s Facebook Pages shared)", pages)
        # No Page at all means none was ticked on Facebook's screen; a Page with no Instagram
        # account behind it means the two are not linked yet. The fix differs, so say which.
        return _back("connect=notshared" if pages is None else "connect=nopage" if pages == 0 else "connect=noaccount")
    except InstagramError:
        session.rollback()
        log.exception("Meta login failed")
        return _back("connect=failed")
    setup.begin(acct)
    session.commit()
    jobs.defer("ingest_account", account_id=str(acct.id))
    response = _back("connect=ok")
    start_session(response, creator)
    return response


# --- Meta's required callbacks ----------------------------------------------------------


def parse_signed_request(signed_request: str, app_secret: str) -> dict | None:
    """Verify and decode Meta's signed_request: base64url(signature).base64url(json payload),
    signed with HMAC-SHA256 using the app secret."""
    if not app_secret or "." not in signed_request:
        return None
    sig, _, body = signed_request.partition(".")
    try:
        expected = hmac.new(app_secret.encode(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(sig)):
            return None
        payload = json.loads(_unb64(body))
    except ValueError:
        return None
    if str(payload.get("algorithm", "")).upper() != "HMAC-SHA256":
        return None
    return payload


def _meta_user(signed_request: str) -> str:
    payload = parse_signed_request(signed_request, get_settings().meta_app_secret)
    if payload is None or not payload.get("user_id"):
        raise HTTPException(400, "Invalid signed request.")
    return str(payload["user_id"])


@router.post("/auth/meta/data-deletion")
def meta_data_deletion(signed_request: str = Form(...), session: Session = Depends(get_session)):
    """Meta calls this when someone asks, inside Instagram or Facebook, for their data to be
    deleted. Everything we hold for them goes, and Meta is given a page showing the outcome."""
    user_id = _meta_user(signed_request)
    creator_ids = {a.creator_id for a in accounts.accounts_for_meta_user(session, user_id)}
    for cid in creator_ids:
        accounts.disconnect_and_delete(session, session.get(Creator, cid), get_storage())
    session.commit()
    log.info("Meta data deletion: removed %d creator(s)", len(creator_ids))
    code = sign("deletion", {"d": datetime.now(UTC).date().isoformat()}, 365 * 86400)
    return {"url": f"{get_settings().public_base_url.rstrip('/')}/deletion?code={code}", "confirmation_code": code}


@router.get("/auth/deletion-status")
def deletion_status(code: str):
    payload = unsign("deletion", code)
    if payload is None:
        raise HTTPException(404, "Unknown confirmation code.")
    return {"status": "completed", "completed_on": payload["d"]}


@router.post("/auth/meta/deauthorize")
def meta_deauthorize(signed_request: str = Form(...), session: Session = Depends(get_session)):
    """Meta calls this when someone removes the app from their account."""
    user_id = _meta_user(signed_request)
    for acct in accounts.accounts_for_meta_user(session, user_id):
        accounts.deauthorise(session, acct)
    session.commit()
    return {"ok": True}
