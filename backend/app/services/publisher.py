"""Publisher: turns approved variants into trial reels on a randomised schedule.

Policy from the API findings:
- Trial eligibility cannot be checked in advance. Warn below 200 followers, and catch the
  two known trial errors at publish time.
- Never fall back to an ordinary reel automatically: it would go to followers and spoil the
  test. Pause the test and ask the creator to post as ordinary reels or wait.
- Plan for 50 posts a day and read the live quota before each publish.
- Containers expire after 24 hours, so each one is created just before it is published.
"""

from __future__ import annotations

import time as _time
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.domain.recipe import Recipe
from app.domain.schedule import plan_schedule
from app.integrations.crypto import TokenCipher
from app.integrations.instagram import (
    InstagramClient,
    InstagramError,
    RateLimited,
    TokenExpired,
    TrialCapReached,
    TrialFollowerRequirement,
)
from app.integrations.storage import MediaStorage
from app.models import (
    Concept,
    IgAccount,
    Post,
    PublishAttempt,
    PublishStatus,
    Test,
    TestStatus,
    TrialEligibility,
    Variant,
)
from app.services.accounts import raise_alert, token_for

MAX_ATTEMPTS = 3
MAX_POLLS = 30


class ScheduleError(Exception):
    pass


def account_for_test(session: Session, test: Test) -> IgAccount:
    concept = session.get(Concept, test.concept_id)
    acct = session.scalar(
        select(IgAccount).where(IgAccount.creator_id == concept.creator_id, IgAccount.disconnected_at.is_(None))
    )
    if acct is None:
        raise ScheduleError("Connect an Instagram account first.")
    return acct


def schedule_test(
    session: Session, test: Test, start: date, publish_time: time, per_day: int = 2, seed: int | None = None
) -> list[PublishAttempt]:
    variants = list(session.scalars(select(Variant).where(Variant.test_id == test.id)))
    if not variants:
        raise ScheduleError("No variants to schedule.")
    unapproved = [v for v in variants if v.approved_at is None]
    if unapproved:
        raise ScheduleError(f"{len(unapproved)} variant(s) still need approval. Nothing publishes without it.")
    if any(not v.render_path for v in variants):
        raise ScheduleError("Every variant must be rendered before scheduling.")
    keys = [Recipe.model_validate(v.recipe).meaning_key() for v in variants if v.kind.value == "test"]
    if len(keys) != len(set(keys)):
        raise ScheduleError(
            "Two test variants differ only in caption or cosmetics; they would not count as separate tests."
        )

    acct = account_for_test(session, test)
    settings = get_settings()
    if acct.followers_count is not None and acct.followers_count < settings.trial_min_followers:
        concept = session.get(Concept, test.concept_id)
        raise_alert(
            session,
            concept.creator_id,
            "trial_followers_low",
            f"Trial reels need at least {settings.trial_min_followers} followers; you have "
            f"{acct.followers_count}. Instagram will probably refuse these as trials.",
            test_id=test.id,
        )

    plan = plan_schedule([str(v.id) for v in variants], start, publish_time, acct.timezone, per_day=per_day, seed=seed)
    by_id = {str(v.id): v for v in variants}
    attempts = []
    for vid, when in plan:
        a = PublishAttempt(variant_id=by_id[vid].id, scheduled_for=when, as_trial=True)
        session.add(a)
        attempts.append(a)
    test.status = TestStatus.SCHEDULED
    session.flush()
    return attempts


def due_attempts(session: Session, now: datetime) -> list[PublishAttempt]:
    return list(
        session.scalars(
            select(PublishAttempt)
            .join(Variant)
            .join(Test)
            .where(
                PublishAttempt.status == PublishStatus.SCHEDULED,
                PublishAttempt.scheduled_for <= now,
                Test.status.in_([TestStatus.SCHEDULED, TestStatus.LIVE]),
            )
            .order_by(PublishAttempt.scheduled_for)
        )
    )


def _pause(
    session: Session, test: Test, attempt: PublishAttempt, creator_id, kind: str, message: str, exc: InstagramError
) -> None:
    attempt.status = PublishStatus.BLOCKED
    attempt.error_code = exc.code
    attempt.error = str(exc)
    test.status = TestStatus.PAUSED
    test.paused_reason = kind
    raise_alert(session, creator_id, kind, message, test_id=test.id, attempt_id=attempt.id)


def execute_attempt(
    session: Session,
    attempt: PublishAttempt,
    ig: InstagramClient,
    cipher: TokenCipher,
    storage: MediaStorage,
    now: datetime | None = None,
    sleep: Callable[[float], None] = _time.sleep,
) -> Post | None:
    now = now or datetime.now(UTC)
    variant = session.get(Variant, attempt.variant_id)
    test = session.get(Test, variant.test_id)
    concept = session.get(Concept, test.concept_id)
    if test.status not in (TestStatus.SCHEDULED, TestStatus.LIVE) or attempt.status != PublishStatus.SCHEDULED:
        return None  # paused or handled since the due list was read
    acct = account_for_test(session, test)
    recipe = Recipe.model_validate(variant.recipe)
    attempt.attempts += 1

    try:
        token = token_for(session, acct, ig, cipher, now)
        quota = ig.publishing_quota(token, acct.ig_user_id)
        planned = get_settings().planned_daily_post_limit
        if quota.remaining < 1 or quota.used >= planned:
            attempt.scheduled_for = now + timedelta(hours=1)
            attempt.attempts -= 1
            return None
        container = ig.create_reel_container(
            token,
            acct.ig_user_id,
            video_url=storage.public_url(variant.render_path, ttl_s=2 * 3600),
            caption=recipe.caption,
            trial=attempt.as_trial,
        )
        attempt.container_id = container
        attempt.status = PublishStatus.CONTAINER_CREATED
        for _ in range(MAX_POLLS):
            st = ig.container_status(token, container)
            if st.status_code == "FINISHED":
                break
            if st.status_code in ("ERROR", "EXPIRED"):
                raise InstagramError(f"container {st.status_code}: {st.message}")
            sleep(5)
        else:
            raise InstagramError("container did not finish processing in time")
        media_id = ig.publish(token, acct.ig_user_id, container)
    except TrialFollowerRequirement as exc:
        acct.trial_eligible = TrialEligibility.NO
        _pause(
            session,
            test,
            attempt,
            concept.creator_id,
            "trial_refused_followers",
            "Instagram refused this as a trial reel because the account is below the follower "
            "requirement. The test is paused. You can post the variants as ordinary reels "
            "(they will reach your followers, so the results are less clean) or wait.",
            exc,
        )
        return None
    except TrialCapReached as exc:
        _pause(
            session,
            test,
            attempt,
            concept.creator_id,
            "trial_cap_reached",
            "Instagram's limit on trial reels has been reached for now. The test is paused; "
            "it can resume when the limit resets, or you can post as ordinary reels.",
            exc,
        )
        return None
    except TokenExpired as exc:
        _pause(
            session,
            test,
            attempt,
            concept.creator_id,
            "token_expired",
            "Your Instagram connection has expired. Reconnect to resume this test.",
            exc,
        )
        return None
    except RateLimited as exc:
        attempt.status = PublishStatus.SCHEDULED
        attempt.error_code, attempt.error = exc.code, str(exc)
        attempt.scheduled_for = now + timedelta(minutes=30)
        return None
    except InstagramError as exc:
        attempt.error_code, attempt.error = exc.code, str(exc)
        if attempt.attempts >= MAX_ATTEMPTS:
            attempt.status = PublishStatus.FAILED
            raise_alert(
                session,
                concept.creator_id,
                "publish_failed",
                f"A variant failed to publish after {attempt.attempts} tries: {exc}",
                test_id=test.id,
                attempt_id=attempt.id,
            )
        else:
            attempt.status = PublishStatus.SCHEDULED
            attempt.scheduled_for = now + timedelta(minutes=15 * attempt.attempts)
        return None

    post = Post(
        ig_account_id=acct.id,
        variant_id=variant.id,
        ig_media_id=media_id,
        caption=recipe.caption,
        published_at=now,
        is_trial=attempt.as_trial,
    )
    session.add(post)
    session.flush()
    attempt.post_id = post.id
    attempt.status = PublishStatus.PUBLISHED
    attempt.error_code = attempt.error = None
    if attempt.as_trial:
        acct.trial_eligible = TrialEligibility.YES
    if test.status == TestStatus.SCHEDULED:
        test.status = TestStatus.LIVE
    session.flush()
    return post


def resume_test(session: Session, test: Test, as_ordinary_reels: bool, now: datetime | None = None) -> int:
    """Creator's choice after a pause: wait and retry as trials, or post the rest as ordinary reels."""
    now = now or datetime.now(UTC)
    if test.status != TestStatus.PAUSED:
        raise ScheduleError("Test is not paused.")
    pending = list(
        session.scalars(
            select(PublishAttempt)
            .join(Variant)
            .where(
                Variant.test_id == test.id, PublishAttempt.status.in_([PublishStatus.BLOCKED, PublishStatus.SCHEDULED])
            )
            .order_by(PublishAttempt.scheduled_for)
        )
    )
    for i, a in enumerate(pending):
        a.status = PublishStatus.SCHEDULED
        a.as_trial = not as_ordinary_reels
        a.attempts = 0
        if a.scheduled_for < now:
            a.scheduled_for = now + timedelta(minutes=5 + 90 * i)
    has_post = session.scalar(select(Post.id).join(Variant).where(Variant.test_id == test.id).limit(1))
    test.status = TestStatus.LIVE if has_post else TestStatus.SCHEDULED
    test.paused_reason = None
    session.flush()
    return len(pending)
