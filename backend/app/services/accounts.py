"""Connecting an Instagram account, token handling, back-catalogue ingest and data deletion."""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domain.tags import VOCABULARY_VERSION
from app.integrations.crypto import TokenCipher
from app.integrations.instagram import AccountPaused, ApiAccessBlocked, InstagramClient, TokenExpired
from app.integrations.model_client import ModelClient, logged_call
from app.models import (
    Alert,
    Comment,
    Creator,
    FollowerDay,
    IgAccount,
    LoginToken,
    MetricSnapshot,
    Post,
    SnapshotAge,
    TagSet,
)
from app.services import setup

log = logging.getLogger(__name__)

REFRESH_WINDOW = timedelta(days=7)
# After Meta blocks API access: wait an hour, then double the wait each time it still refuses.
BLOCK_BACKOFF_FIRST = timedelta(hours=1)
BLOCK_BACKOFF_MAX = timedelta(hours=24)
BLOCKED_KIND = "instagram_blocked"
AUDIT_REEL_CAP = 150  # far enough back to take in a creator's run of trial reels
INGEST_BUDGET_S = 540  # one run must end well inside the worker's request limit


class AccountUnavailable(Exception):
    pass


def _attach(
    session: Session, creator: Creator | None, token: str, expires: datetime, info, cipher: TokenCipher, allow_new: bool
) -> IgAccount | None:
    acct = session.scalar(select(IgAccount).where(IgAccount.ig_user_id == info.ig_user_id))
    if acct is None:
        if creator is None:
            if not allow_new:
                return None
            creator = Creator(display_name=info.username or None)
            session.add(creator)
            session.flush()
        acct = IgAccount(creator_id=creator.id, ig_user_id=info.ig_user_id)
        session.add(acct)
    elif creator is not None and acct.creator_id != creator.id:
        raise AccountUnavailable("This Instagram account is connected to another creator.")
    acct.username = info.username
    acct.meta_user_id = info.meta_user_id or acct.meta_user_id
    acct.followers_count = info.followers_count
    acct.followers_read_at = datetime.now(UTC)
    acct.token_ciphertext = cipher.encrypt(token)
    acct.token_expires_at = expires
    acct.disconnected_at = None
    session.flush()
    return acct


def connect_account(
    session: Session, creator: Creator, code: str, ig: InstagramClient, cipher: TokenCipher
) -> IgAccount:
    """A signed-in creator connects their Instagram account."""
    token, expires = ig.exchange_code(code)
    return _attach(session, creator, token, expires, ig.account(token), cipher, allow_new=True)


def sign_in_with_instagram(
    session: Session, code: str, ig: InstagramClient, cipher: TokenCipher, allow_new: bool
) -> IgAccount | None:
    """Instagram login as app sign-in: the account's owner is who is signing in.

    An account we have not seen starts a new creator when sign-up is open; otherwise None.
    """
    token, expires = ig.exchange_code(code)
    return _attach(session, None, token, expires, ig.account(token), cipher, allow_new=allow_new)


def accounts_for_meta_user(session: Session, user_id: str) -> list[IgAccount]:
    """Accounts a Meta callback refers to. Meta sends its app-scoped user id."""
    return list(
        session.scalars(
            select(IgAccount).where((IgAccount.meta_user_id == user_id) | (IgAccount.ig_user_id == user_id))
        )
    )


def deauthorise(session: Session, acct: IgAccount) -> None:
    """The person removed the app inside Instagram: stop using the token straight away."""
    acct.token_ciphertext = None
    acct.token_expires_at = None
    acct.disconnected_at = datetime.now(UTC)
    raise_alert(
        session,
        acct.creator_id,
        "instagram_disconnected",
        "Instagram was disconnected, so publishing and results are paused. Connect it again to carry on.",
        account_id=acct.id,
    )


def token_for(
    session: Session, acct: IgAccount, ig: InstagramClient, cipher: TokenCipher, now: datetime | None = None
) -> str:
    """Decrypt the token, refreshing it ahead of expiry. Raises TokenExpired if it is gone."""
    now = now or datetime.now(UTC)
    if acct.disconnected_at or not acct.token_ciphertext:
        raise TokenExpired("account disconnected")
    if acct.blocked_until and acct.blocked_until > now:
        raise AccountPaused(f"Instagram blocked API access; waiting until {acct.blocked_until.isoformat()}")
    token = cipher.decrypt(acct.token_ciphertext)
    if acct.token_expires_at and acct.token_expires_at - now < REFRESH_WINDOW:
        if acct.token_expires_at <= now:
            raise TokenExpired("token expired")
        token, expires = ig.refresh_token(token)
        acct.token_ciphertext = cipher.encrypt(token)
        acct.token_expires_at = expires
    return token


def note_blocked(session: Session, acct: IgAccount, exc: ApiAccessBlocked, now: datetime | None = None) -> datetime:
    """Meta refused a call with "API access blocked". Stop calling for this account, back off, and
    tell the creator once. Returns when the account may be tried again."""
    now = now or datetime.now(UTC)
    if isinstance(exc, AccountPaused):  # our own wait, not a fresh refusal from Meta
        return acct.blocked_until or now
    strikes = (acct.block or {}).get("strikes", 0) + 1
    wait = min(BLOCK_BACKOFF_FIRST * 2 ** (strikes - 1), BLOCK_BACKOFF_MAX)
    first = acct.blocked_at is None
    acct.blocked_at = acct.blocked_at or now
    acct.blocked_until = now + wait
    acct.block = {"message": str(exc), "strikes": strikes, "last_refused_at": now.isoformat(), **exc.meta}
    log.warning(
        "Instagram blocked API access for account %s (strike %d, next try %s): %s meta=%s",
        acct.id,
        strikes,
        acct.blocked_until.isoformat(),
        exc,
        exc.meta,
    )
    if first:
        raise_alert(
            session,
            acct.creator_id,
            BLOCKED_KIND,
            "Instagram has stopped letting the app read your account, so your numbers aren't updating "
            "and nothing will be posted for now. Nothing is lost: we keep checking, and everything "
            "catches up as soon as Instagram allows it again.",
            account_id=acct.id,
        )
    session.flush()
    return acct.blocked_until


def clear_block(session: Session, acct: IgAccount) -> bool:
    """A call went through again. True if the account had been blocked."""
    if acct.blocked_at is None:
        return False
    log.info("Instagram API access is back for account %s after %s", acct.id, acct.block)
    acct.blocked_at = acct.blocked_until = acct.block = None
    now = datetime.now(UTC)
    for alert in session.scalars(
        select(Alert).where(
            Alert.creator_id == acct.creator_id, Alert.kind == BLOCKED_KIND, Alert.resolved_at.is_(None)
        )
    ):
        alert.resolved_at = now
    session.flush()
    return True


def raise_alert(session: Session, creator_id, kind: str, message: str, **context) -> Alert:
    alert = Alert(creator_id=creator_id, kind=kind, message=message, context={k: str(v) for k, v in context.items()})
    session.add(alert)
    session.flush()
    return alert


def comment_hash(ig_comment_id: str) -> str:
    return hashlib.sha256(f"ig-comment:{ig_comment_id}".encode()).hexdigest()


def store_comments(session: Session, post: Post, rows) -> int:
    added = 0
    for cid, text, at in rows:
        h = comment_hash(cid)
        if session.scalar(select(Comment.id).where(Comment.ig_comment_hash == h)):
            continue
        session.add(Comment(post_id=post.id, ig_comment_hash=h, text=text, commented_at=at))
        added += 1
    return added


def snapshot_from_insights(post: Post, age: SnapshotAge, ins, now: datetime) -> MetricSnapshot:
    non_follower_only = post.is_trial and (post.graduated_at is None or post.graduated_at > now)
    return MetricSnapshot(
        post_id=post.id,
        age=age,
        taken_at=now,
        non_follower_only=non_follower_only,
        views=ins.views,
        # Instagram reports no reach for some accounts. Views then stands in, so rates still compare
        # one reel with another, a little lower than a true per-person rate would be.
        reach=ins.reach or ins.views,
        likes=ins.likes,
        comments=ins.comments,
        saves=ins.saves,
        shares=ins.shares,
        total_interactions=ins.total_interactions,
        avg_watch_time_ms=ins.avg_watch_time_ms,
        total_watch_time_ms=ins.total_watch_time_ms,
        skip_rate=ins.skip_rate,
        raw=ins.raw,
    )


def _follower_day(session: Session, acct: IgAccount, day) -> FollowerDay:
    r = session.scalar(select(FollowerDay).where(FollowerDay.ig_account_id == acct.id, FollowerDay.day == day))
    if r is None:
        r = FollowerDay(ig_account_id=acct.id, day=day)
        session.add(r)
        session.flush()
    return r


def record_follower_total(
    session: Session, acct: IgAccount, ig: InstagramClient, token: str, now: datetime | None = None
) -> bool:
    """Read the account's follower total now and keep it as today's figure. False if Instagram
    would not say, in which case the last total read stays and followers_read_at shows its age."""
    now = now or datetime.now(UTC)
    try:
        total = ig.followers(token, acct.ig_user_id)
    except ApiAccessBlocked:
        raise  # every other call would be refused too: the caller pauses the account
    except Exception as exc:
        log.warning("could not read the follower total for %s: %s", acct.id, exc)
        return False
    acct.followers_count = total
    acct.followers_read_at = now
    _follower_day(session, acct, now.date()).followers = total
    session.flush()
    return True


def refresh_follower_total(
    session: Session, acct: IgAccount, ig: InstagramClient, cipher: TokenCipher, now: datetime | None = None
) -> bool:
    """The hourly follower read: one call, nothing else."""
    return record_follower_total(session, acct, ig, token_for(session, acct, ig, cipher, now), now)


def refresh_followers(
    session: Session, acct: IgAccount, ig: InstagramClient, cipher: TokenCipher, now: datetime | None = None
) -> None:
    """The follower total, the daily new-follower counts and the audience breakdown."""
    record_followers(session, acct, ig, token_for(session, acct, ig, cipher, now), now)


def record_followers(
    session: Session, acct: IgAccount, ig: InstagramClient, token: str, now: datetime | None = None
) -> None:
    """Note today's follower total and refresh the daily new-follower counts Instagram reports."""
    now = now or datetime.now(UTC)

    def row(day) -> FollowerDay:
        return _follower_day(session, acct, day)

    record_follower_total(session, acct, ig, token, now)
    try:
        for day, gained in ig.follower_gains(token, acct.ig_user_id):
            row(day).gained = gained
    except ApiAccessBlocked:
        raise
    except Exception as exc:  # under 100 followers, or the insight is not available yet
        log.info("no daily follower counts for %s: %s", acct.id, exc)
    try:
        if found := ig.audience(token, acct.ig_user_id):
            acct.audience = {**found, "read_on": now.date().isoformat()}
    except ApiAccessBlocked:
        raise
    except Exception as exc:
        log.info("no audience breakdown for %s: %s", acct.id, exc)
    session.flush()


def _ingest_reel(
    session: Session,
    acct: IgAccount,
    ig: InstagramClient,
    token: str,
    item,
    model: ModelClient | None,
    resumed: bool,
    now: datetime,
) -> int:
    """One reel's post, first numbers, comments and caption tags. 1 if the post is new."""
    new = 0
    post = session.scalar(select(Post).where(Post.ig_media_id == item.ig_media_id))
    known = post is not None
    if post is None:
        post = Post(
            ig_account_id=acct.id,
            ig_media_id=item.ig_media_id,
            caption=item.caption,
            permalink=item.permalink,
            published_at=item.published_at,
        )
        session.add(post)
        session.flush()
        new += 1
    if item.thumbnail_url:
        post.thumbnail_url = item.thumbnail_url
    if post.variant_id is None and item.shared_to_feed is not None:
        # A reel we did not post ourselves: kept off the grid means it is (or was) a trial.
        if post.is_trial and item.shared_to_feed and post.graduated_at is None:
            post.graduated_at = now  # she has since shared it with everyone
        elif not known or not post.is_trial:
            post.is_trial = not item.shared_to_feed
    has_numbers = session.scalar(select(MetricSnapshot.id).where(MetricSnapshot.post_id == post.id))
    if not has_numbers:
        session.add(snapshot_from_insights(post, SnapshotAge.BACKFILL, ig.insights(token, item.ig_media_id), now))
    if not (resumed and known and has_numbers):
        store_comments(session, post, ig.comments(token, item.ig_media_id, acct.username))
    # Reels with a video link are tagged from the video itself, one at a time, by
    # app.services.tagging; here only what has no video to watch is tagged, from its caption.
    watchable = (item.media_url or "").startswith("http")
    if model is not None and not watchable and not session.scalar(select(TagSet.id).where(TagSet.post_id == post.id)):
        tags, call = logged_call(
            session,
            model,
            "tag",
            {"post_id": str(post.id)},
            "tag_video",
            creator_id=acct.creator_id,
            video_path=item.media_url or item.ig_media_id,
            caption=item.caption,
        )
        session.add(TagSet(post_id=post.id, vocabulary_version=VOCABULARY_VERSION, tags=tags, model_call_id=call.id))
    return new


def ingest_back_catalogue(
    session: Session,
    acct: IgAccount,
    ig: InstagramClient,
    cipher: TokenCipher,
    model: ModelClient | None = None,
    now: datetime | None = None,
    followers: bool = True,
) -> int:
    """Pull the last reels, their metrics, comments and tags. Returns the number of new posts.

    followers=False when the caller has already read (and committed) the follower numbers."""
    now = now or datetime.now(UTC)
    token = token_for(session, acct, ig, cipher, now)
    if followers:
        record_followers(session, acct, ig, token, now)
    new = 0
    started = time.monotonic()
    resumed = bool((acct.setup or {}).get("more"))  # carrying on a read that ran out of time
    setup.mark(acct, now, more=None)
    for item in ig.list_reels(token, acct.ig_user_id, limit=AUDIT_REEL_CAP):
        if time.monotonic() - started > INGEST_BUDGET_S:
            setup.mark(acct, now, more=True)  # the worker picks up where this run stopped
            break
        # One reel Instagram will not read (its insights or comments refused) must not undo the
        # whole refresh: it is logged, left as it was and tried again on the next refresh.
        try:
            with session.begin_nested():
                new += _ingest_reel(session, acct, ig, token, item, model, resumed, now)
        except (TokenExpired, ApiAccessBlocked):
            raise
        except Exception:
            log.exception("could not read reel %s for %s", item.ig_media_id, acct.id)
    session.flush()
    return new


def disconnect_and_delete(session: Session, creator: Creator, storage=None) -> None:
    """Meta requires a data-deletion route. Deleting the creator cascades to everything they own,
    and their clips and renders are removed from storage."""
    cid = creator.id
    session.flush()
    if creator.email:
        session.execute(delete(LoginToken).where(LoginToken.email == creator.email))
    # Posts first: they are reachable by two cascade paths (account and variant).
    acct_ids = select(IgAccount.id).where(IgAccount.creator_id == cid).scalar_subquery()
    session.execute(delete(Post).where(Post.ig_account_id.in_(acct_ids)))
    session.execute(delete(Creator).where(Creator.id == cid))
    session.expunge_all()
    if storage is not None:
        for prefix in (f"clips/{cid}/", f"renders/{cid}/"):
            storage.delete_prefix(prefix)
