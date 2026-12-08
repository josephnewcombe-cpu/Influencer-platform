"""Finishing a test without anyone pressing a button.

Once every version that went out has its 72-hour numbers, the verdict is worked out, released
to the creator, and they are told by email.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.model_client import ModelClient
from app.models import (
    Concept,
    MetricSnapshot,
    PublishAttempt,
    PublishStatus,
    SnapshotAge,
    Test,
    TestStatus,
    Variant,
    Verdict,
    VerdictCall,
)
from app.services import notify, verdicts

log = logging.getLogger(__name__)

SETTLED = (PublishStatus.PUBLISHED, PublishStatus.FAILED, PublishStatus.CANCELLED)
MIN_VERSIONS = 2

SUBJECT = {
    VerdictCall.WINNER: "You have a winner",
    VerdictCall.KEEP_TESTING: "Your test results are in",
    VerdictCall.PIVOT: "Your test results are in",
}


def ready_to_read(session: Session, test: Test) -> bool:
    """Every version has either gone out and been measured at 72 hours, or will never go out."""
    attempts = list(
        session.scalars(
            select(PublishAttempt)
            .join(Variant)
            .where(Variant.test_id == test.id, PublishAttempt.purpose == "test")
        )
    )
    if not attempts or any(a.status not in SETTLED for a in attempts):
        return False
    posted = [a.post_id for a in attempts if a.status is PublishStatus.PUBLISHED and a.post_id]
    if len(posted) < MIN_VERSIONS:
        return False
    measured = set(
        session.scalars(
            select(MetricSnapshot.post_id).where(
                MetricSnapshot.post_id.in_(posted), MetricSnapshot.age == SnapshotAge.H72
            )
        )
    )
    return measured == set(posted)


def tell_verdict(session: Session, verdict: Verdict) -> bool:
    test = session.get(Test, verdict.test_id)
    concept = session.get(Concept, test.concept_id)
    winner = (verdict.evidence or {}).get("winner", {}).get("hook")
    if verdict.call is VerdictCall.WINNER and winner:
        body = f"“{winner}” won your test on “{concept.idea}”. See the numbers and post it to your followers."
    else:
        body = f"The numbers are in for your test on “{concept.idea}”. See what they say and what to try next."
    path = f"/tests/{test.id}"
    return notify.tell(session, concept.creator_id, SUBJECT[verdict.call], body, "See your results", path)


def read_finished_tests(session: Session, model: ModelClient | None) -> int:
    done = 0
    for test in list(session.scalars(select(Test).where(Test.status == TestStatus.LIVE))):
        if not ready_to_read(session, test):
            continue
        try:
            with session.begin_nested():
                verdict = verdicts.compute_verdict(session, test, model)
                if get_settings().verdict_auto_release:
                    verdicts.release_verdict(session, verdict, "auto")
        except Exception:
            log.exception("could not read test %s", test.id)
            continue
        if verdict.released_at:
            tell_verdict(session, verdict)
        done += 1
    return done
