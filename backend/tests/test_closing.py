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


def test_week_names_one_thing_and_a_goal(session, fake_ig, cipher, tmp_path):
    from app.api.routes import my_week
    from app.domain.render import ProbeResult, clip_notes

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    week = my_week(creator, session)
    assert week["one_thing"]["title"] == "Line up your next idea"
    assert week["goal"]["target"] > week["goal"]["now"] and week["goal"]["chosen"] is False

    creator.follower_goal = 5000
    collector.run_collector(session, fake_ig, cipher, now=when + timedelta(hours=73))
    autopilot.read_finished_tests(session, MODEL)
    week = my_week(creator, session)
    assert week["one_thing"]["title"] == "Post your winner" and week["one_thing"]["to"] == f"/tests/{test.id}"
    assert (week["goal"]["target"], week["goal"]["chosen"]) == (5000, True)

    # With no winner called, the creator can still post the version they pick from a finished test.
    session.scalar(select(Verdict)).call = VerdictCall.KEEP_TESTING
    with pytest.raises(publisher.ScheduleError):
        publisher.post_winner(session, test)
    pick = posts[0].variant_id
    assert publisher.post_winner(session, test, variant_id=pick).variant_id == pick

    quiet = ProbeResult(duration_s=2, width=540, height=960, fps=30, has_audio=False, raw={})
    assert len(clip_notes(quiet)) == 3


def test_numbers_add_up_for_the_period(session, fake_ig, cipher, tmp_path):
    from app.services import numbers

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    later = when + timedelta(hours=73)
    collector.run_collector(session, fake_ig, cipher, now=later)
    autopilot.read_finished_tests(session, MODEL)

    out = numbers.summary(session, creator, days=7, now=later)
    assert out["days"] == 7 and out["now"]["reels"] == len(posts) == out["trial"]["reels"]
    assert out["now"]["reach"] == out["trial"]["reach"] > 0
    assert out["tests"]["run"] == 1 and out["tests"]["winners"] == 1 and out["tests"]["lift"] > 1
    assert out["best"][0]["value"] == max(r["value"] for r in out["reels"])
    assert "test" in {m["kind"] for m in out["followers"]["markers"]}
    assert numbers.summary(session, creator, days=5, now=later)["days"] == 30  # only the offered periods

    # Who follows and who engages comes from Instagram as group counts, read when the account is ingested.
    from app.models import IgAccount
    from app.services import accounts

    acct = session.scalar(select(IgAccount).where(IgAccount.creator_id == creator.id))
    accounts.record_followers(session, acct, fake_ig, accounts.token_for(session, acct, fake_ig, cipher, later), later)
    who = numbers.summary(session, creator, days=7, now=later)["community"]
    assert who["followers"]["gender"][0]["label"] == "F" and 0.6 < who["followers"]["gender"][0]["share"] < 0.7
    assert [a["label"] for a in who["followers"]["age"]][:2] == ["13-17", "18-24"] and who["engaged"]["city"] == []


def test_more_wording_options_lean_on_what_the_creator_chose(session, fake_ig, cipher, tmp_path):
    from app.api.routes import OptionsIn, _voice, more_options
    from app.models import Variant

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    creator.onboarding = {**(creator.onboarding or {}), "voice": "dry, no exclamation marks"}
    voice = _voice(session, creator, "hook")
    assert voice["note"] == "dry, no exclamation marks" and win_hook in voice["chosen"]

    v = session.scalar(select(Variant).where(Variant.test_id == test.id))
    before = dict(v.recipe)
    out = more_options(v.id, OptionsIn(kind="hook", nudge="shorter"), creator, session)
    assert len(out["options"]) == 4 and len(set(out["options"])) == 4
    assert v.recipe == before  # suggesting changes nothing until the creator saves


def test_timing_groups_reels_by_when_they_went_out():
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from app.services import numbers

    class NoTags:
        def scalar(self, *_):
            return None

    def reel(day, hour, value):
        when = datetime(2026, 11, day, hour, tzinfo=UTC)
        return {
            "value": value,
            "post": SimpleNamespace(id=(day, hour), variant_id=None, is_trial=False, published_at=when),
        }

    # Two weeks with one reel each do worse than two weeks with two; evenings beat mornings.
    rows = [
        reel(2, 8, 0.004),
        reel(9, 8, 0.006),
        reel(16, 19, 0.012),
        reel(18, 19, 0.010),
        reel(23, 19, 0.014),
        reel(25, 8, 0.008),
    ]
    out = numbers._timing(NoTags(), rows, "Europe/London")
    parts = {g["label"]: g for g in out["daypart"]}
    assert parts["Evening"]["reels"] == 3 and parts["Evening"]["value"] > parts["Morning"]["value"]
    assert [g["label"] for g in out["often"]] == ["1 reel a week", "2 reels a week"] and out["often_link"] > 0
    assert out["enough"] is False and numbers._daypart(2) == "Night"


def test_a_reel_the_creator_schedules_posts_once_at_its_time(session, fake_ig, cipher, tmp_path):
    from datetime import UTC, datetime

    from app.models import PlannedPost
    from app.services import planner

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    now = datetime.now(UTC)
    planned = PlannedPost(creator_id=creator.id, storage_path="clips/x/planned/a.mp4", caption="Hello", status="ready")
    session.add(planned)
    session.flush()

    with pytest.raises(planner.PlanError, match="passed"):
        planner.schedule(session, planned, now - timedelta(hours=2), now)
    planner.schedule(session, planned, now + timedelta(hours=3), now)
    assert planner.due(session, now) == []

    later = now + timedelta(hours=3, minutes=1)
    assert planner.due(session, later) == [planned]
    store = LocalStorage(str(tmp_path))
    post = planner.publish(session, planned, fake_ig, cipher, store, now=later, sleep=lambda s: None)
    assert planned.status == "published" and (post.is_trial, post.variant_id, post.caption) == (False, None, "Hello")
    assert planner.due(session, later) == []  # it never posts twice


def test_the_same_footage_is_recognised_after_a_re_export_and_a_repeat_is_flagged(session, fake_ig, cipher, tmp_path):
    import subprocess
    from datetime import UTC, datetime

    from app.domain.fingerprint import same_video, video_fingerprint
    from app.models import PlannedPost, Post
    from app.services import planner, similar
    from tests.conftest import make_clip

    first = make_clip(tmp_path / "first.mp4", seconds=6)
    again = tmp_path / "again.mp4"  # the same reel, exported smaller and more compressed
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(first), "-vf", "scale=540:960", "-crf", "34", str(again)], check=True
    )
    other = tmp_path / "other.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "mandelbrot=size=720x1280:rate=30", "-t", "6", str(other)],
        check=True,
    )
    fp = video_fingerprint(str(first), 6)
    assert len(fp) == 6 and same_video(fp, video_fingerprint(str(again), 6))
    assert not same_video(fp, video_fingerprint(str(other), 6))

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    now = datetime.now(UTC)
    old = session.scalars(select(Post)).first()
    old.fingerprint, old.caption, old.duration_s, old.published_at = fp, "Three things I wish I knew sooner", 6.0, now

    def matches(caption, duration, prints):
        return [(m["level"], m["why"]) for m in similar.find(session, creator.id, caption, duration, prints, now=now)]

    assert matches("Brand new words", 6.0, video_fingerprint(str(again), 6))[0] == ("same", ["video", "length"])
    assert matches("three things I wish I knew sooner!", 6.0, None)[0] == ("same", ["caption", "length"])
    assert matches("Three things I wish I knew sooner", 14.0, None)[0] == ("close", ["caption"])
    assert matches("Something else entirely today", 6.0, video_fingerprint(str(other), 6)) == []

    # Two copies of one reel on the schedule is the same mistake.
    a = PlannedPost(creator_id=creator.id, storage_path="a.mp4", caption="x", status="ready", fingerprint=fp)
    b = PlannedPost(creator_id=creator.id, storage_path="b.mp4", caption="y", status="ready")
    session.add_all([a, b])
    session.flush()
    planner.schedule(session, a, now + timedelta(hours=2), now)
    other_fp = video_fingerprint(str(other), 6)
    found = similar.find(session, creator.id, "y", 6.0, other_fp and fp, planned_id=b.id, now=now)
    assert found[0]["scheduled"] is True and found[0]["level"] == "same"


def test_the_creative_audit_keeps_only_points_backed_by_several_reels(session, fake_ig, cipher, tmp_path):
    from app.integrations.model_client import ModelResult
    from app.models import IgAccount, TagSet
    from app.services import creative

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    acct = session.scalars(select(IgAccount).where(IgAccount.creator_id == creator.id)).first()
    topics = ["meal prep"] * 5 + ["travel", "crypto", "meal prep"]
    for i, topic in enumerate(topics):
        post = Post(
            ig_account_id=acct.id, ig_media_id=f"own{i}", caption=f"Reel {i} about {topic}",
            published_at=when - timedelta(days=i + 1), is_trial=False,
        )  # fmt: skip
        session.add(post)
        session.flush()
        tags = {"topic": topic, "format": "talking_to_camera" if i % 2 else "voiceover", "objective": "grow"}
        session.add(TagSet(post_id=post.id, vocabulary_version=2, tags=tags, source="caption"))
    session.flush()

    out = creative.review(session, creator, MODEL)
    assert out["reels_read"] == 8 and out["about"] == "Reels about meal prep"
    assert [(i["area"], i["reels"]) for i in out["issues"]] == [("message", 2)]
    assert out["issues"][0]["examples"][0]["caption"].endswith("travel")
    assert {m["what"]: m["share"] for m in out["mix"]} == {"format": 0.5}
    assert creator.creative_audit == out

    class Loose:
        provider, model = "fake", "fake-1"

        def creative_audit(self, **_):
            # The first rests on reels nobody watched, the second on a single reel.
            issues = [
                {
                    "area": "look",
                    "finding": "Openings vary.",
                    "reel_indexes": [0, 1, 2],
                    "fix": "Pick one.",
                },  # unwatched
                {"area": "tone", "finding": "One reel is angry.", "reel_indexes": [3], "fix": "Soften it."},
                {"area": "viewer", "finding": "Two speak to parents.", "reel_indexes": [1, 4], "fix": "Choose one."},
            ]
            return ModelResult({"about": "x", "steady": [], "issues": issues}, "fake", "fake-1", 0.0)

    assert [i["area"] for i in creative.review(session, creator, Loose())["issues"]] == ["viewer"]


def test_setup_progress_moves_through_its_steps_and_emails_once_when_ready(session, fake_ig, cipher, tmp_path):
    from datetime import UTC, datetime

    from app.models import IgAccount
    from app.services import setup

    creator, concept, test, posts, when, win_hook = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    acct = session.scalars(select(IgAccount).where(IgAccount.creator_id == creator.id)).first()
    now = datetime.now(UTC)
    assert setup.status(session, acct, now) == {"status": "none"}  # connected before this existed

    setup.begin(acct, now)
    states = lambda at=now: [s["state"] for s in setup.status(session, acct, at)["steps"]]  # noqa: E731
    assert states() == ["now", "todo", "todo", "todo"]
    setup.mark(acct, now, ingested_at=True)
    setup.watching(acct, 9)
    setup.watching(acct, 3)
    out = setup.status(session, acct, now)
    assert states() == ["done", "now", "now", "todo"] and out["steps"][1]["detail"] == "6 of 9 watched"
    assert out["status"] == "working" and setup.status(session, acct, now + timedelta(minutes=45))["status"] == "slow"

    setup.mark(acct, now, failed_at=True)
    assert setup.status(session, acct, now)["status"] == "failed"

    mailer.notices.clear()
    creator.email = creator.email or "maya@example.com"
    setup.watching(acct, 0)
    setup.mark(acct, now, comments_at=True)
    assert setup.finish(session, acct, now) is True and setup.finish(session, acct, now) is False
    assert setup.status(session, acct, now)["status"] == "ready" and states() == ["done"] * 4
    assert len(mailer.notices) == 1 and "reels are read" in mailer.notices[0][1].lower()
    setup.begin(acct, now)  # signing in again later does not restart it
    assert setup.status(session, acct, now)["status"] == "ready"


def test_reels_kept_off_the_grid_are_read_as_trials_and_views_stand_in_for_missing_reach(session, fake_ig, cipher):
    from datetime import UTC, datetime

    from app.integrations.instagram.client import InsightValues, MediaItem
    from app.models import Creator, IgAccount, MetricSnapshot
    from app.services import accounts

    creator = Creator(email="trials@example.com")
    session.add(creator)
    session.flush()
    acct = IgAccount(
        creator_id=creator.id, ig_user_id="ig-trials", username="t", token_ciphertext=cipher.encrypt("tok")
    )
    session.add(acct)
    session.flush()
    now = datetime.now(UTC)
    items = [
        MediaItem("m-trial", "A trial", now - timedelta(days=2), shared_to_feed=False),
        MediaItem("m-main", "A main reel", now - timedelta(days=3), shared_to_feed=True),
        MediaItem("m-unknown", "No word from Instagram", now - timedelta(days=4)),
    ]

    class Ig:
        def __getattr__(self, name):
            return getattr(fake_ig, name)

        def list_reels(self, token, ig_user_id, limit=50):
            return items

        def insights(self, token, media_id):
            return InsightValues(views=4000, reach=0, shares=40, saves=8)

        def comments(self, *a, **k):
            return []

    assert accounts.ingest_back_catalogue(session, acct, Ig(), cipher, None, now) == 3
    by = {p.ig_media_id: p for p in session.scalars(select(Post).where(Post.ig_account_id == acct.id))}
    assert [by[m].is_trial for m in ("m-trial", "m-main", "m-unknown")] == [True, False, False]
    snap = session.scalars(select(MetricSnapshot).where(MetricSnapshot.post_id == by["m-trial"].id)).one()
    assert (snap.reach, snap.non_follower_only) == (4000, True)

    items[0] = MediaItem("m-trial", "A trial", now - timedelta(days=2), shared_to_feed=True)  # she shared it
    accounts.ingest_back_catalogue(session, acct, Ig(), cipher, None, now)
    assert by["m-trial"].is_trial and by["m-trial"].graduated_at == now


def test_trial_history_says_which_trials_travelled_and_which_are_still_unshared(session, cipher):
    from datetime import UTC, datetime

    from app.models import Creator, IgAccount, MetricSnapshot, SnapshotAge, TagSet
    from app.services import trials

    creator = Creator(email="history@example.com")
    session.add(creator)
    session.flush()
    acct = IgAccount(creator_id=creator.id, ig_user_id="ig-history", username="h")
    session.add(acct)
    session.flush()
    now = datetime.now(UTC)
    views = [900, 1000, 1100, 1000, 950, 5000, 4200, 1050, 4600, 980]
    for i, v in enumerate(views):
        post = Post(ig_account_id=acct.id, ig_media_id=f"t{i}", caption=f"Trial {i}", is_trial=True)
        post.published_at = now - timedelta(days=i + 1)
        post.graduated_at = now if i == 6 else None
        session.add(post)
        session.flush()
        session.add(MetricSnapshot(post_id=post.id, age=SnapshotAge.BACKFILL, taken_at=now, views=v, reach=v, shares=3))
        tags = {"hook_type": "question" if v > 4000 else "claim", "format": "voiceover"}
        session.add(TagSet(post_id=post.id, vocabulary_version=2, tags=tags, source="video"))
    session.flush()

    out = trials.summary(session, creator)
    assert (out["trials"], out["usual_views"], out["strong"]) == (10, 1025, 3)
    assert [b["caption"] for b in out["best"]] == ["Trial 5", "Trial 8", "Trial 6"]
    assert [t["caption"] for t in out["to_share"]] == ["Trial 5", "Trial 8"]  # trial 6 is already shared
    top = out["patterns"][0]
    assert (top["label"], top["name"], top["outcome"], top["trials"]) == ("question", "hook", "works", 3)
    assert trials.summary(session, Creator(id=creator.id, email="x")) is not None


def test_next_reels_rest_on_evidence_and_never_repeat_an_opening(session, fake_ig, cipher, tmp_path):
    from datetime import UTC, datetime

    from app.integrations.model_client import ModelResult
    from app.models import CommentTheme, IgAccount, MetricSnapshot, SnapshotAge, TagSet
    from app.services import nextup

    creator, *_ = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    acct = session.scalars(select(IgAccount).where(IgAccount.creator_id == creator.id)).first()
    when = datetime(2026, 11, 1, tzinfo=UTC)
    hooks = ["I thought I was bad at coping"] + [f"Sleep tip {i}" for i in range(7)]
    views = [90000, 900, 1000, 1100, 1200, 1300, 1400, 1500]
    for i, (hook, v) in enumerate(zip(hooks, views, strict=True)):
        # The first two share a clip (same length) but not the words on it.
        post = Post(
            ig_account_id=acct.id, ig_media_id=f"nx{i}", caption=hook, duration_s=7.43 if i < 2 else 10.0 + i,
            published_at=when - timedelta(days=i), is_trial=True,
        )  # fmt: skip
        session.add(post)
        session.flush()
        session.add(MetricSnapshot(post_id=post.id, age=SnapshotAge.D7, taken_at=when, views=v, shares=1, saves=1))
        session.add(TagSet(post_id=post.id, vocabulary_version=2, tags={"hook_text": hook, "topic": "sleep"}))
    session.add(
        CommentTheme(
            creator_id=creator.id,
            kind="question",
            label="How to get diagnosed",
            comment_count=3,
            post_ids=[str(post.id)],
            examples=["How do I get diagnosed?"],
        )  # fmt: skip
    )
    session.flush()

    evidence, _, used = nextup.gather(session, creator)
    kinds = [e["kind"] for e in evidence]
    assert kinds[0] == "same_clip" and "90,000" in evidence[0]["line"] and "900 with" in evidence[0]["line"]
    assert "winner" in kinds and "comments" in kinds and "I thought I was bad at coping" in used
    assert [r["views"] for r in evidence[0]["reels"]] == [90000, 900]  # both versions of the clip, to compare
    asked = next(e for e in evidence if e["kind"] == "comments")
    assert asked["comments"] == ["How do I get diagnosed?"] and asked["reels"][0]["line"] == "Sleep tip 6"

    out = nextup.suggest(session, creator, MODEL)
    assert len(out["ideas"]) == 3 and all(i["why"] for i in out["ideas"])
    assert all(i["reels"] or i["comments"] for i in out["ideas"])
    assert out["learned"] == [evidence[0]["line"]] and creator.next_reels == out

    class Lazy:
        provider, model = "fake", "fake-1"

        def next_reels(self, **_):
            ideas = [
                {"idea": "Repeat the hit", "first_line": "I thought I was bad at coping!", "based_on": 1},
                {"idea": "No evidence", "first_line": "Something new", "based_on": 99},
                {"idea": "Answer the question", "first_line": "Here is how I got diagnosed", "based_on": 0},
            ]
            return ModelResult(ideas, "fake", "fake-1", 0.0)

    assert [i["idea"] for i in nextup.suggest(session, creator, Lazy())["ideas"]] == ["Answer the question"]


def test_what_is_working_compares_subjects_and_caption_habits_for_any_creator(session, fake_ig, cipher, tmp_path):
    from datetime import UTC, datetime

    from app.models import IgAccount, MetricSnapshot, SnapshotAge, TagSet
    from app.services import nextup, working

    creator, *_ = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    acct = session.scalars(select(IgAccount).where(IgAccount.creator_id == creator.id)).first()
    when = datetime(2026, 11, 1, tzinfo=UTC)
    for i in range(12):
        strong = i < 5
        post = Post(
            ig_account_id=acct.id, ig_media_id=f"wk{i}", duration_s=20.0 + i, is_trial=False,
            caption=f"I burned dinner again, take {i}" if strong else f"Five tips for week {i} #mealprep",
            published_at=when - timedelta(days=i),
        )  # fmt: skip
        session.add(post)
        session.flush()
        views = 9000 + i if strong else 1000 + i
        session.add(MetricSnapshot(post_id=post.id, age=SnapshotAge.D7, taken_at=when, views=views, shares=9, saves=3))
        tags = {"topic": "kitchen disasters" if strong else "weekly meal plans", "hook_text": post.caption}
        session.add(TagSet(post_id=post.id, vocabulary_version=2, tags=tags))
    session.flush()

    out = working.review(session, creator, MODEL)
    top = out["subjects"][0]
    assert (top["label"], top["reels"], top["outcome"]) == ("Kitchen disasters", 5, "works")
    assert top["examples"][0]["views"] == 9004 and out["subjects"][-1]["outcome"] == "avoid"
    found = {c["finding"].split(" get ")[0]: c["outcome"] for c in out["captions"]}
    assert found["Captions that start with “I”, “my” or “we”"] == "works"
    assert found["Captions with hashtags"] == "avoid"
    assert creator.working == out
    # The strongest subject becomes something an idea can rest on, with its reels as proof.
    subject = next(e for e in nextup.gather(session, creator)[0] if e["kind"] == "subject")
    assert "kitchen disasters" in subject["line"] and len(subject["reels"]) == 3


def test_a_plan_keeps_the_chosen_opening_and_carries_the_creators_voice(session, fake_ig, cipher, tmp_path):
    from datetime import UTC, datetime

    from app.integrations.model_client import ModelResult
    from app.models import IgAccount, MetricSnapshot, SnapshotAge, TagSet
    from app.services import plans, working

    creator, *_ = run_round(session, fake_ig, cipher, tmp_path, winning_hook_index=1)
    acct = session.scalars(select(IgAccount).where(IgAccount.creator_id == creator.id)).first()
    when = datetime(2026, 11, 1, tzinfo=UTC)
    for i in range(10):
        caption = f"I burned dinner again and here is what I learned the hard way, part {i}."
        post = Post(ig_account_id=acct.id, ig_media_id=f"pl{i}", caption=caption, published_at=when, is_trial=False)
        session.add(post)
        session.flush()
        session.add(MetricSnapshot(post_id=post.id, age=SnapshotAge.D7, taken_at=when, views=1000 * (i + 1)))
        session.add(TagSet(post_id=post.id, vocabulary_version=2, tags={"topic": "dinner", "hook_text": caption}))
    session.flush()

    voice = working.review(session, creator, MODEL)["voice"]
    assert voice["sounds_like"] and voice["sharpen"][0]["what"] == "Start with what happened to you"

    concept = plans.make(session, creator, MODEL, idea="The night it all went wrong", first_line="I gave up at 6pm")
    plan = concept.plan
    assert plan["on_screen"][0] == "I gave up at 6pm" and plan["shots"][0]["seconds"] == 7
    assert plan["caption"] and plan["voice_used"] == ["Start with what happened to you"]
    assert "I gave up at 6pm" in concept.idea

    class Rewriter:
        provider, model = "fake", "fake-1"

        def content_plan(self, **_):
            out = {
                "on_screen": ["A different opening", "i gave up at 6pm", "Then this"],
                "shots": [{"shot": "Stir a pan", "seconds": 400, "say": ""}, {"shot": " ", "seconds": 2}],
                "caption": "Words.",
            }
            return ModelResult(out, "fake", "fake-1", 0.0)

    plan = plans.make(session, creator, Rewriter(), idea="Again", first_line="I gave up at 6pm").plan
    assert plan["on_screen"] == ["I gave up at 6pm", "A different opening", "Then this"]
    assert plan["shots"] == [{"shot": "Stir a pan", "seconds": 60, "say": ""}]
