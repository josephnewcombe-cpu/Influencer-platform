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
    return done


@app.periodic(cron="*/10 * * * *")
@app.task(queue="collect", queueing_lock="collect_due")
def collect_due(timestamp: int) -> int:
    from app.services.collector import run_collector

    ig, cipher, _, _ = _deps()
    with unit_of_work() as s:
        return run_collector(s, ig, cipher)


@app.task(queue="ingest")
def ingest_account(account_id: str) -> int:
    from app.models import IgAccount
    from app.services.accounts import ingest_back_catalogue

    ig, cipher, model, _ = _deps()
    with unit_of_work() as s:
        acct = s.get(IgAccount, uuid.UUID(account_id))
        new = ingest_back_catalogue(s, acct, ig, cipher, model)
        creator_id = str(acct.creator_id)
    detect_audiences.defer(creator_id=creator_id)
    return new


@app.task(queue="analyse")
def detect_audiences(creator_id: str) -> int:
    """Group recent comments by who is speaking and update the audience hypotheses."""
    from app.models import Creator
    from app.services.audience import detect_audiences as _detect

    _, _, model, _ = _deps()
    with unit_of_work() as s:
        creator = s.get(Creator, uuid.UUID(creator_id))
        return len(_detect(s, creator, model)) if creator else 0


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
