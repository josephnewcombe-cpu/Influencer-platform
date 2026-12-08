"""Finishing the loop: the verdict arrives on its own, the creator is told, the winner reaches followers."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.integrations import mailer
from app.integrations.storage import LocalStorage
from app.models import Post, PublishAttempt, PublishStatus, TestStatus, Verdict, VerdictCall
from app.services import autopilot, collector, publisher
from tests.test_learning import MODEL, run_round


def test_verdict_is_read_released_and_emailed_without_anyone_asking(session, fake_ig, cipher, tmp_path):
    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    creator.email = "sam@example.com"
    mailer.notices.clear()

    # A day in, the numbers are not there yet, so nothing is called.
    collector.run_collector(session, fake_ig, cipher, now=when + timedelta(hours=25))
    assert autopilot.read_finished_tests(session, MODEL) == 0
    assert test.status is TestStatus.LIVE and mailer.notices == []

    collector.run_collector(session, fake_ig, cipher, now=when + timedelta(hours=73))
    assert autopilot.read_finished_tests(session, MODEL) == 1
    verdict = session.scalar(select(Verdict))
    assert verdict.call is VerdictCall.WINNER and verdict.released_at and verdict.reviewed_by == "auto"
    assert test.status is TestStatus.READ
    to, subject, link = mailer.notices[-1]
    assert (to, subject) == ("sam@example.com", "You have a winner") and link.endswith(f"/tests/{test.id}")

    # It is read once.
    assert autopilot.read_finished_tests(session, MODEL) == 0
    assert len(mailer.notices) == 1


def test_winner_posts_to_followers_as_an_ordinary_reel(session, fake_ig, cipher, tmp_path):
    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    later = when + timedelta(hours=73)
    collector.run_collector(session, fake_ig, cipher, now=later)

    with pytest.raises(publisher.ScheduleError, match="no winner"):
        publisher.post_winner(session, test, now=later)

    autopilot.read_finished_tests(session, MODEL)
    winner = publisher.winner_variant(session, test)
    assert winner.recipe["hook_text"] == win_hook

    attempt = publisher.post_winner(session, test, now=later)
    assert (attempt.as_trial, attempt.purpose) == (False, "winner")
    with pytest.raises(publisher.ScheduleError, match="already"):
        publisher.post_winner(session, test, now=later)

    storage = LocalStorage(str(tmp_path))
    due = publisher.due_attempts(session, later)
    assert due == [attempt]  # a finished test still lets its winner out
    post = publisher.execute_attempt(session, attempt, fake_ig, cipher, storage, now=later, sleep=lambda s: None)
    assert attempt.status is PublishStatus.PUBLISHED and test.status is TestStatus.READ
    # It counts as the creator's own post, so it never muddies the test's readings.
    assert post.variant_id is None and post.is_trial is False
    assert session.scalar(select(Post).where(Post.variant_id == winner.id)).is_trial is True
    assert len(session.scalars(select(PublishAttempt).where(PublishAttempt.purpose == "winner")).all()) == 1


def test_good_news_is_said_once_and_emailed_at_most_daily(session, fake_ig, cipher, tmp_path):
    from app.models import Alert, FollowerDay, IgAccount
    from app.services import moments

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    creator.email = "sam@example.com"
    mailer.notices.clear()
    acct = session.scalar(select(IgAccount))
    now = when + timedelta(hours=25)
    collector.run_collector(session, fake_ig, cipher, now=now)

    # Quiet fortnight, then a day with four times the usual new followers, and 1,500 passed.
    def day_row(d):
        row = session.scalar(select(FollowerDay).where(FollowerDay.ig_account_id == acct.id, FollowerDay.day == d))
        if row is None:
            row = FollowerDay(ig_account_id=acct.id, day=d)
            session.add(row)
        return row

    for old in session.scalars(select(FollowerDay)):
        old.followers, old.gained = None, None
    for i in range(14, 0, -1):
        row = day_row((now - timedelta(days=i)).date())
        row.followers, row.gained = 1480 + (14 - i), 30 if i == 1 else 3
    day_row(now.date()).followers = 1523
    session.flush()

    found = moments.scan(session, creator, now)
    titles = [a.context["title"] for a in found]
    assert "30 new followers in a day" in titles and "You passed 1,500 followers" in titles
    # The trial reels with the winning opening are well above usual a day in.
    assert titles.count("A trial reel is taking off") == 2
    # Four pieces of good news, one email.
    assert len(mailer.notices) == 1
    # Nothing is said twice.
    assert moments.scan(session, creator, now) == []
    assert len(session.scalars(select(Alert).where(Alert.kind == "win")).all()) == 4
