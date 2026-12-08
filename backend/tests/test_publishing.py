from datetime import UTC, date, datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.integrations.model_client import FakeModelClient
from app.integrations.storage import LocalStorage
from app.models import (
    Alert,
    BriefFormat,
    Clip,
    ClipStatus,
    Concept,
    Creator,
    MetricSnapshot,
    Post,
    PublishAttempt,
    PublishStatus,
    SnapshotAge,
    TestStatus,
    TrialEligibility,
)
from app.services import accounts, builder, collector, publisher

NOW = datetime(2026, 12, 7, 19, 0, tzinfo=UTC)


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(str(tmp_path))


def setup_test(session, ig, cipher, followers=1500, login="tester"):
    creator = Creator(display_name="Test creator")
    session.add(creator)
    session.flush()
    ig.add_account("tester")  # unrelated account so ids differ
    acct = accounts.connect_account(session, creator, login, ig, cipher)
    ig.accounts[acct.ig_user_id].followers_count = followers
    acct.followers_count = followers
    concept = Concept(creator_id=creator.id, idea="bedtime with a toddler")
    session.add(concept)
    session.flush()
    model = FakeModelClient()
    brief = builder.create_brief(session, concept, BriefFormat.LIGHT, model)
    session.refresh(brief)
    slot = brief.slots[0]
    for i in range(2):
        session.add(Clip(slot_id=slot.id, storage_path=f"clips/{i}.mp4", status=ClipStatus.READY))
    session.flush()
    test = builder.start_test(session, brief)
    variants = builder.build_variants(session, test, model, seed=1)
    return creator, acct, test, variants


def approve_all(session, variants):
    for v in variants:
        v.render_path = f"renders/{v.id}.mp4"
        builder.approve_variant(session, v)


def publish_all(session, ig, cipher, storage, now):
    out = []
    for a in publisher.due_attempts(session, now):
        out.append(publisher.execute_attempt(session, a, ig, cipher, storage, now=now, sleep=lambda s: None))
    return out


def test_light_brief_builds_distinct_variants(session, fake_ig, cipher):
    _, _, test, variants = setup_test(session, fake_ig, cipher)
    assert len(variants) == 6  # 2 clips x 3 hooks
    keys = {(v.recipe["light_clip_id"], v.recipe["hook_text"]) for v in variants}
    assert len(keys) == 6
    assert test.lead_metric.value == "shares_per_reach"  # grow goal; follows per reel isn't in the API


def test_nothing_schedules_without_approval(session, fake_ig, cipher):
    _, _, test, _ = setup_test(session, fake_ig, cipher)
    with pytest.raises(publisher.ScheduleError, match="approval"):
        publisher.schedule_test(session, test, date(2026, 12, 7), time(18))


def test_publishes_as_manual_trial_reels(session, fake_ig, cipher, storage):
    _, acct, test, variants = setup_test(session, fake_ig, cipher)
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    posts = [p for p in publish_all(session, fake_ig, cipher, storage, NOW) if p]
    assert len(posts) == 2  # two per day; only today's are due
    assert all(p.is_trial for p in posts)
    assert acct.trial_eligible is TrialEligibility.YES
    assert test.status is TestStatus.LIVE


def test_trial_refusal_pauses_and_alerts_without_falling_back(session, fake_ig, cipher, storage):
    creator, acct, test, variants = setup_test(session, fake_ig, cipher, followers=150)
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    # low follower warning at schedule time
    kinds = [a.kind for a in session.scalars(select(Alert).where(Alert.creator_id == creator.id))]
    assert "trial_followers_low" in kinds

    assert publish_all(session, fake_ig, cipher, storage, NOW) == [None, None]
    statuses = sorted(a.status.value for a in session.scalars(select(PublishAttempt)))
    assert statuses.count("blocked") == 1  # stops after the first refusal
    assert test.status is TestStatus.PAUSED
    assert acct.trial_eligible is TrialEligibility.NO
    assert session.scalar(select(Post).where(Post.variant_id.is_not(None))) is None  # no ordinary reel posted
    kinds = [a.kind for a in session.scalars(select(Alert).where(Alert.creator_id == creator.id))]
    assert "trial_refused_followers" in kinds
    # Paused tests are not picked up again.
    assert publisher.due_attempts(session, NOW + timedelta(days=10)) == []

    # Creator explicitly chooses ordinary reels.
    publisher.resume_test(session, test, as_ordinary_reels=True, now=NOW)
    posts = [p for p in publish_all(session, fake_ig, cipher, storage, NOW + timedelta(days=10)) if p]
    assert len(posts) == 6 and not any(p.is_trial for p in posts)


def test_trial_cap_pauses_test(session, fake_ig, cipher, storage):
    _, acct, test, variants = setup_test(session, fake_ig, cipher)
    fake_ig.accounts[acct.ig_user_id].trial_cap = 1
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    results = publish_all(session, fake_ig, cipher, storage, NOW)
    assert results[0] is not None and results[1] is None
    assert test.status is TestStatus.PAUSED and test.paused_reason == "trial_cap_reached"


def test_full_quota_defers_publish(session, fake_ig, cipher, storage):
    _, acct, test, variants = setup_test(session, fake_ig, cipher)
    fake_ig.accounts[acct.ig_user_id].published_24h = 50
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    assert publish_all(session, fake_ig, cipher, storage, NOW) == [None, None]
    attempts = session.scalars(select(PublishAttempt).where(PublishAttempt.status == PublishStatus.SCHEDULED)).all()
    assert all(a.scheduled_for >= NOW + timedelta(minutes=59) for a in attempts)


def test_expired_token_pauses(session, fake_ig, cipher, storage):
    _, acct, test, variants = setup_test(session, fake_ig, cipher)
    fake_ig.expired_tokens.add(cipher.decrypt(acct.token_ciphertext))
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    publish_all(session, fake_ig, cipher, storage, NOW)
    assert test.paused_reason == "token_expired"


def test_collector_snapshots_and_marks_audience(session, fake_ig, cipher, storage):
    _, _, test, variants = setup_test(session, fake_ig, cipher)
    approve_all(session, variants)
    publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    posts = [p for p in publish_all(session, fake_ig, cipher, storage, NOW) if p]
    assert collector.run_collector(session, fake_ig, cipher, now=NOW + timedelta(hours=23)) == 0
    assert collector.run_collector(session, fake_ig, cipher, now=NOW + timedelta(hours=25)) == 2
    posts[0].graduated_at = NOW + timedelta(hours=30)
    assert collector.run_collector(session, fake_ig, cipher, now=NOW + timedelta(hours=73)) == 2
    snaps = {(s.post_id, s.age): s for s in session.scalars(select(MetricSnapshot))}
    assert snaps[(posts[0].id, SnapshotAge.H24)].non_follower_only
    assert not snaps[(posts[0].id, SnapshotAge.H72)].non_follower_only  # graduated: mixed audience
    assert snaps[(posts[1].id, SnapshotAge.H72)].non_follower_only


def test_one_broken_account_does_not_stop_everyone_elses_results(session, fake_ig, cipher, storage):
    """One creator's expired token or disconnected account must not hold up anyone else."""
    _, broken, test_a, variants_a = setup_test(session, fake_ig, cipher, login="broken")
    _, gone, test_b, variants_b = setup_test(session, fake_ig, cipher, login="gone")
    _, fine, test_c, variants_c = setup_test(session, fake_ig, cipher, login="fine")
    for test, variants in ((test_a, variants_a), (test_b, variants_b), (test_c, variants_c)):
        approve_all(session, variants)
        publisher.schedule_test(session, test, NOW.date(), time(9), seed=2)
    posts = [p for p in publish_all(session, fake_ig, cipher, storage, NOW) if p]
    assert len(posts) == 6

    token = cipher.decrypt(broken.token_ciphertext)
    fake_ig.expired_tokens.add(token)
    accounts.deauthorise(session, gone)
    assert collector.run_collector(session, fake_ig, cipher, now=NOW + timedelta(hours=25)) == 2
    collected = set(session.scalars(select(Post.ig_account_id).join(MetricSnapshot)))
    assert collected == {fine.id}

    fake_ig.expired_tokens.discard(token)  # the creator reconnects: their reels catch up next run
    assert collector.run_collector(session, fake_ig, cipher, now=NOW + timedelta(hours=26)) == 2
    collected = set(session.scalars(select(Post.ig_account_id).join(MetricSnapshot)))
    assert collected == {fine.id, broken.id}


def test_token_encrypted_and_data_deletion_cascades(session, fake_ig, cipher):
    creator, acct, test, _ = setup_test(session, fake_ig, cipher)
    assert b"tok-" not in acct.token_ciphertext
    cid = creator.id
    accounts.disconnect_and_delete(session, creator)
    assert session.scalar(select(Concept).where(Concept.creator_id == cid)) is None
