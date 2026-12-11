"""Background worker: a Postgres-backed queue (Procrastinate), so there is no Redis to run.

Run with:  procrastinate --app=app.worker.app.app worker
"""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime

import procrastinate

from app.config import get_settings
from app.db import session_factory

log = logging.getLogger(__name__)

TAG_BATCH = 6  # reels watched per run, to keep each run short


def _conninfo() -> str:
    return get_settings().database_url.replace("postgresql+psycopg://", "postgresql://")


app = procrastinate.App(connector=procrastinate.PsycopgConnector(conninfo=_conninfo()))


@contextmanager
def unit_of_work():
    with session_factory()() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def _deps():
    from app.integrations.crypto import get_cipher
    from app.integrations.instagram import get_instagram_client
    from app.integrations.model_client import get_model_client
    from app.integrations.storage import get_storage

    return get_instagram_client(), get_cipher(), get_model_client(), get_storage()


@app.periodic(cron="* * * * *")
@app.task(queue="publish", queueing_lock="publish_due")
def publish_due(timestamp: int) -> int:
    """Every minute: publish variants whose slot has come. One attempt per transaction."""
    from app.models import PublishAttempt
    from app.services.publisher import due_attempts, execute_attempt

    ig, cipher, _, storage = _deps()
    now = datetime.now(UTC)
    with unit_of_work() as s:
        ids = [a.id for a in due_attempts(s, now)]
    done = 0
    for attempt_id in ids:
        with unit_of_work() as s:
            if execute_attempt(s, s.get(PublishAttempt, attempt_id), ig, cipher, storage):
                done += 1
    # Reels the creator scheduled themselves.
    from app.models import PlannedPost
    from app.services import planner

    with unit_of_work() as s:
        planned_ids = [p.id for p in planner.due(s, now)]
    for planned_id in planned_ids:
        with unit_of_work() as s:
            if planner.publish(s, s.get(PlannedPost, planned_id), ig, cipher, storage):
                done += 1
    return done


@app.periodic(cron="*/10 * * * *")
@app.task(queue="collect", queueing_lock="collect_due")
def collect_due(timestamp: int) -> int:
    from app.services import moments
    from app.services.autopilot import read_finished_tests
    from app.services.collector import run_collector

    ig, cipher, model, _ = _deps()
    with unit_of_work() as s:
        n = run_collector(s, ig, cipher)
    with unit_of_work() as s:
        read_finished_tests(s, model)
    if n:  # fresh numbers: see whether any of them is good news
        try:
            with unit_of_work() as s:
                moments.scan_all(s)
        except Exception:
            log.exception("could not look for good news")
    return n


@app.task(queue="ingest")
def ingest_account(account_id: str) -> int:
    from app.models import IgAccount
    from app.services.accounts import ingest_back_catalogue

    ig, cipher, model, _ = _deps()
    from app.integrations.instagram import ApiAccessBlocked
    from app.services import setup
    from app.services.accounts import clear_block, note_blocked
    from app.services.accounts import refresh_followers as read_followers

    try:
        # Followers first, in their own transaction, so a reel that fails to read further on can
        # never undo them.
        with unit_of_work() as s:
            acct = s.get(IgAccount, uuid.UUID(account_id))
            read_followers(s, acct, ig, cipher)
            clear_block(s, acct)
        with unit_of_work() as s:
            acct = s.get(IgAccount, uuid.UUID(account_id))
            new = ingest_back_catalogue(s, acct, ig, cipher, model, followers=False)
            creator_id = str(acct.creator_id)
            if (acct.setup or {}).get("more"):
                setup.mark(acct, failed_at=None)
            else:
                setup.mark(acct, ingested_at=True, failed_at=None)
    except ApiAccessBlocked as exc:
        # Meta is refusing every call for this account: pause it rather than fail and retry.
        with unit_of_work() as s:
            acct = s.get(IgAccount, uuid.UUID(account_id))
            note_blocked(s, acct, exc)
            if not (acct.setup or {}).get("ready_at"):
                setup.mark(acct, failed_at=True)
        return 0
    except Exception:
        with unit_of_work() as s:  # say so on the creator's screen instead of leaving it spinning
            acct = s.get(IgAccount, uuid.UUID(account_id))
            if acct is not None and not (acct.setup or {}).get("ready_at"):
                setup.mark(acct, failed_at=True)
        raise
    try:
        from app.models import Creator
        from app.services import moments

        with unit_of_work() as s:
            moments.scan(s, s.get(Creator, uuid.UUID(creator_id)))
    except Exception:
        log.exception("could not look for good news for %s", creator_id)
    with unit_of_work() as s:
        unfinished = bool((s.get(IgAccount, uuid.UUID(account_id)).setup or {}).get("more"))
    if unfinished:
        ingest_account.defer(account_id=account_id)  # a long history is read over several runs
        return new
    detect_audiences.defer(creator_id=creator_id)
    tag_account.defer(account_id=account_id)
    return new


@app.periodic(cron="15 */6 * * *")
@app.task(queue="ingest", queueing_lock="refresh_accounts")
def refresh_accounts(timestamp: int) -> int:
    """Four times a day: pick up new reels and new comments on every connected account."""
    from sqlalchemy import select

    from app.models import IgAccount

    with unit_of_work() as s:
        ids = [
            str(i)
            for i in s.scalars(
                select(IgAccount.id).where(
                    IgAccount.disconnected_at.is_(None),
                    IgAccount.token_ciphertext.is_not(None),
                    IgAccount.blocked_at.is_(None),  # blocked ones are probed by refresh_followers
                )
            )
        ]
    for account_id in ids:
        ingest_account.defer(account_id=account_id)
    return len(ids)


@app.periodic(cron="40 * * * *")
@app.task(queue="collect", queueing_lock="refresh_followers")
def refresh_followers(timestamp: int) -> int:
    """Every hour: read each connected account's follower total, so the app shows what Instagram
    shows. One call per account; the fuller read (daily gains, audience) comes with refresh_accounts.

    It is also the one probe of an account Meta has blocked, once its back-off is over: if the call
    goes through, the block is lifted and a full refresh catches up on what was missed."""
    from sqlalchemy import or_, select

    from app.integrations.instagram import ApiAccessBlocked
    from app.models import IgAccount
    from app.services.accounts import clear_block, note_blocked, refresh_follower_total

    ig, cipher, _, _ = _deps()
    now = datetime.now(UTC)
    with unit_of_work() as s:
        ids = list(
            s.scalars(
                select(IgAccount.id).where(
                    IgAccount.disconnected_at.is_(None),
                    IgAccount.token_ciphertext.is_not(None),
                    or_(IgAccount.blocked_until.is_(None), IgAccount.blocked_until <= now),
                )
            )
        )
    done = 0
    for account_id in ids:
        try:
            with unit_of_work() as s:
                acct = s.get(IgAccount, account_id)
                ok = refresh_follower_total(s, acct, ig, cipher)
                done += ok
                back = ok and clear_block(s, acct)
            if back:
                ingest_account.defer(account_id=str(account_id))
        except ApiAccessBlocked as exc:
            with unit_of_work() as s:
                note_blocked(s, s.get(IgAccount, account_id), exc)
        except Exception:
            log.exception("could not refresh followers for %s", account_id)
    return done


@app.task(queue="analyse")
def tag_account(account_id: str) -> int:
    """Have the model watch each reel that has no video tags yet. One reel per transaction."""
    from app.models import Creator, IgAccount, Post
    from app.services import setup, tagging
    from app.services.accounts import token_for

    ig, cipher, model, storage = _deps()
    with unit_of_work() as s:
        acct = s.get(IgAccount, uuid.UUID(account_id))
        if acct is None or acct.disconnected_at is not None or acct.blocked_at is not None:
            return 0  # a blocked account is tagged once access is back and the refresh runs again
        sources = tagging.sources_for_account(s, acct, ig, token_for(s, acct, ig, cipher), storage)
        creator = s.get(Creator, acct.creator_id)
        creator_id, unread = str(acct.creator_id), creator.creative_audit is None
        unread = unread or not (acct.setup or {}).get("ready_at")
        setup.watching(acct, len(sources))
    done = 0
    for post_id, source in list(sources.items())[:TAG_BATCH]:
        try:
            with unit_of_work() as s:
                tagging.tag_post(s, s.get(Post, post_id), model, source)
            done += 1
        except Exception:
            log.exception("could not tag post %s", post_id)
    with unit_of_work() as s:
        # Reels that could not be watched are not tried again in this read, so count them as done.
        more = len(sources) > TAG_BATCH and done
        setup.watching(s.get(IgAccount, uuid.UUID(account_id)), len(sources) - done if more else 0)
    if len(sources) > TAG_BATCH and done:
        tag_account.defer(account_id=account_id)  # media links expire, so start the next batch afresh
    elif done or unread:
        creative_audit.defer(creator_id=creator_id)  # every reel is described, so read the page as a whole
    return done


@app.task(queue="analyse")
def creative_audit(creator_id: str) -> int:
    """Read the creator's recent reels together: does the page hang together?"""
    from app.models import Creator
    from app.services import creative

    _, _, model, _ = _deps()
    out = None
    try:
        with unit_of_work() as s:
            creator = s.get(Creator, uuid.UUID(creator_id))
            out = creative.review(s, creator, model) if creator else None
    finally:
        _setup_done(creator_id)
    next_reels.defer(creator_id=creator_id)
    return len(out["issues"]) if out else 0


@app.periodic(cron="30 5 * * 1")
@app.task(queue="analyse", queueing_lock="weekly_ideas")
def weekly_ideas(timestamp: int) -> int:
    """Monday morning: fresh ideas and a fresh read of what is working, for every connected creator.

    New reels already trigger this through the audit. The weekly run covers the creator who has not
    posted: results and comments on older reels keep moving, and last week's ideas go stale."""
    from sqlalchemy import select

    from app.models import IgAccount

    with unit_of_work() as s:
        ids = {
            str(i)
            for i in s.scalars(
                select(IgAccount.creator_id).where(
                    IgAccount.disconnected_at.is_(None), IgAccount.token_ciphertext.is_not(None)
                )
            )
        }
    for creator_id in ids:
        next_reels.defer(creator_id=creator_id)
    return len(ids)


def _connected_creators() -> set[str]:
    from sqlalchemy import select

    from app.models import IgAccount

    with unit_of_work() as s:
        return {
            str(i)
            for i in s.scalars(
                select(IgAccount.creator_id).where(
                    IgAccount.disconnected_at.is_(None), IgAccount.token_ciphertext.is_not(None)
                )
            )
        }


@app.periodic(cron="0 5 * * *")
@app.task(queue="analyse", queueing_lock="daily_today")
def daily_today(timestamp: int) -> int:
    """Every morning: a fresh "try this today" for every connected creator who has none for today."""
    from app.models import Creator
    from app.services import nextup, today

    due, ideas = [], []
    with unit_of_work() as s:
        for creator_id in _connected_creators():
            creator = s.get(Creator, uuid.UUID(creator_id))
            if creator and today.claim_refresh(creator):
                due.append(creator_id)
            if creator and nextup.claim_fresh(creator):
                ideas.append(creator_id)
    for creator_id in due:
        today_pick.defer(creator_id=creator_id)
    for creator_id in ideas:
        deck_ideas.defer(creator_id=creator_id)
    return len(due)


@app.task(queue="analyse")
def deck_ideas(creator_id: str) -> int:
    """Fresh ideas for the morning deck: the ideas step alone, without re-reading what is working."""
    from app.models import Creator
    from app.services import nextup

    _, _, model, _ = _deps()
    with unit_of_work() as s:
        creator = s.get(Creator, uuid.UUID(creator_id))
        out = nextup.suggest(s, creator, model) if creator else None
    return len(out["ideas"]) if out else 0


@app.task(queue="analyse")
def today_pick(creator_id: str) -> int:
    """Choose the one clip, words, overlay and caption to try today."""
    from app.models import Creator
    from app.services import today

    _, _, model, _ = _deps()
    with unit_of_work() as s:
        creator = s.get(Creator, uuid.UUID(creator_id))
        out = today.pick(s, creator, model) if creator else None
    return out["versions"] if out else 0


@app.task(queue="analyse")
def next_reels(creator_id: str) -> int:
    """Turn what the reels, trials and comments show into a few ideas to make next."""
    from app.models import Creator
    from app.services import nextup, working

    _, _, model, _ = _deps()
    with unit_of_work() as s:
        creator = s.get(Creator, uuid.UUID(creator_id))
        if creator:
            try:
                with s.begin_nested():
                    working.review(s, creator, model)
            except Exception:
                log.exception("could not work out what is working for %s", creator_id)
        out = nextup.suggest(s, creator, model) if creator else None
        from app.services import today

        first = creator is not None and today.public(creator.today) is None
    if first:
        today_pick.defer(creator_id=creator_id)  # the first one, as soon as there is evidence for it
    return len(out["ideas"]) if out else 0


def _setup_done(creator_id: str) -> None:
    """The first read is over, whether or not the last step had anything to say."""
    from sqlalchemy import select

    from app.models import IgAccount
    from app.services import setup

    with unit_of_work() as s:
        for acct in s.scalars(select(IgAccount).where(IgAccount.creator_id == uuid.UUID(creator_id))):
            setup.finish(s, acct)


@app.task(queue="analyse")
def detect_audiences(creator_id: str) -> int:
    """Group recent comments by who is speaking and update the audience hypotheses.

    This runs after every account refresh (four times a day) and every verdict, so the model is
    only asked again when the comments, hypotheses or ideas it would read have changed."""
    from app.models import Creator
    from app.services.audience import detect_audiences as _detect
    from app.services.themes import detect_themes

    _, _, model, _ = _deps()
    with unit_of_work() as s:
        creator = s.get(Creator, uuid.UUID(creator_id))
        n = len(_detect(s, creator, model, only_if_changed=True)) if creator else 0
    try:  # what viewers say, separately, so a failure here never loses the audience update
        with unit_of_work() as s:
            creator = s.get(Creator, uuid.UUID(creator_id))
            if creator:
                detect_themes(s, creator, model, only_if_changed=True)
    except Exception:
        log.exception("could not read comment themes for %s", creator_id)
    with unit_of_work() as s:
        from sqlalchemy import select

        from app.models import IgAccount
        from app.services import setup

        for acct in s.scalars(select(IgAccount).where(IgAccount.creator_id == uuid.UUID(creator_id))):
            if (acct.setup or {}).get("started_at"):
                setup.mark(acct, comments_at=True)
    return n


@app.task(queue="render")
def render_variant(variant_id: str) -> str:
    from app.models import Variant
    from app.services.builder import render_variant as _render

    _, _, _, storage = _deps()
    with unit_of_work() as s:
        return _render(s, s.get(Variant, uuid.UUID(variant_id)), storage)


@app.task(queue="verdict")
def compute_verdict(test_id: str) -> str:
    from app.models import Concept, Test
    from app.services.verdicts import compute_verdict as _compute

    _, _, model, _ = _deps()
    with unit_of_work() as s:
        test = s.get(Test, uuid.UUID(test_id))
        verdict_id = str(_compute(s, test, model).id)
        creator_id = str(s.get(Concept, test.concept_id).creator_id)
    detect_audiences.defer(creator_id=creator_id)
    return verdict_id
