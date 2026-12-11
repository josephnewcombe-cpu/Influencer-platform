"""Instagram data keeps up with Instagram: the follower total, her own reels' numbers, the schedule."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.config import Settings
from app.integrations.instagram import InsightValues, InstagramError, MediaItem
from app.integrations.instagram.graph import GraphInstagramClient
from app.models import Creator, FollowerDay, MetricSnapshot, Post, SnapshotAge
from app.services import accounts, collector
from app.worker.http import due_once

NOW = datetime(2026, 12, 7, 19, 0, tzinfo=UTC)


def _connected(session, ig, cipher, followers=1500):
    creator = Creator(display_name="Sam")
    session.add(creator)
    session.flush()
    acct = accounts.connect_account(session, creator, "sam", ig, cipher)
    ig.accounts[acct.ig_user_id].followers_count = followers
    ig.accounts[acct.ig_user_id].media = []
    return acct


def test_graph_reads_the_follower_total_from_the_account_itself():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.url.params.get("fields")))
        if request.url.path.endswith("/1784"):
            return httpx.Response(200, json={"followers_count": 2312, "id": "1784"})
        return httpx.Response(404, json={"error": {"message": "unexpected"}})

    ig = GraphInstagramClient(Settings(), http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert ig.followers("tok", "1784") == 2312
    assert seen == [(seen[0][0], "followers_count")] and seen[0][0].endswith("/1784")


def test_follower_total_is_read_for_this_account_even_when_the_login_lists_another_first(session, fake_ig, cipher):
    acct = _connected(session, fake_ig, cipher, followers=1500)
    _, other = fake_ig.add_account("someone_else", followers=90)
    real_account = fake_ig.account
    # A login that reaches two Instagram accounts: account() names whichever comes first.
    fake_ig.account = lambda token: real_account(f"tok-{other.ig_user_id}")
    fake_ig.accounts[acct.ig_user_id].followers_count = 1712  # she has gained followers since connecting
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    assert acct.followers_count == 1712 and acct.followers_read_at == NOW
    day = session.scalar(select(FollowerDay).where(FollowerDay.ig_account_id == acct.id, FollowerDay.day == NOW.date()))
    assert day.followers == 1712


def test_the_hourly_read_updates_the_total_and_keeps_the_last_one_when_instagram_will_not_say(session, fake_ig, cipher):
    acct = _connected(session, fake_ig, cipher)
    fake_ig.accounts[acct.ig_user_id].followers_count = 1601
    assert accounts.refresh_follower_total(session, acct, fake_ig, cipher, NOW)
    assert acct.followers_count == 1601

    def refuse(token, ig_user_id):
        raise InstagramError("rate limited")

    fake_ig.followers = refuse
    later = NOW + timedelta(hours=1)
    assert not accounts.refresh_follower_total(session, acct, fake_ig, cipher, later)
    assert acct.followers_count == 1601 and acct.followers_read_at == NOW


def test_one_reel_instagram_will_not_read_does_not_stop_the_rest(session, fake_ig, cipher):
    acct = _connected(session, fake_ig, cipher)
    fake_ig.accounts[acct.ig_user_id].media = [
        MediaItem(f"x{i}", f"Reel {i}", NOW - timedelta(days=5 - i), shared_to_feed=True) for i in range(3)
    ]
    real = fake_ig.insights

    def insights(token, media_id):
        if media_id == "x1":
            raise InstagramError("(#10) Not enough viewers on the media to show insights")
        return real(token, media_id)

    fake_ig.insights = insights
    assert accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW) == 2
    posts = {p.ig_media_id for p in session.scalars(select(Post).where(Post.ig_account_id == acct.id))}
    assert posts == {"x0", "x2"}  # x1 is tried again next refresh


def test_her_own_reels_are_read_again_as_they_age(session, fake_ig, cipher):
    acct = _connected(session, fake_ig, cipher)
    fake_ig.accounts[acct.ig_user_id].media = [
        MediaItem("fresh", "Posted an hour ago", NOW - timedelta(hours=1), shared_to_feed=True),
        MediaItem("found-late", "Posted four days before we saw it", NOW - timedelta(days=4), shared_to_feed=True),
    ]
    fake_ig.insight_overrides["fresh"] = InsightValues(views=120, reach=100)
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)

    fake_ig.insight_overrides["fresh"] = InsightValues(views=5200, reach=4100)
    collector.run_collector(session, fake_ig, cipher, now=NOW + timedelta(hours=73))
    by = {p.ig_media_id: p for p in session.scalars(select(Post).where(Post.ig_account_id == acct.id))}
    ages = {
        m: {s.age: s.reach for s in session.scalars(select(MetricSnapshot).where(MetricSnapshot.post_id == p.id))}
        for m, p in by.items()
    }
    assert ages["fresh"][SnapshotAge.H72] == 4100 and ages["fresh"][SnapshotAge.BACKFILL] == 100
    # Already past 24 and 72 hours when first read, so no reading is labelled with those ages; it
    # reaches 7 days while we watch, so that one is read.
    assert set(ages["found-late"]) == {SnapshotAge.BACKFILL, SnapshotAge.D7}


def _names(at):
    return sorted((t.name.rsplit(".", 1)[-1], p) for t, p in due_once(at.timestamp()))


def test_account_and_follower_refreshes_survive_a_missed_tick():
    day = datetime(2026, 12, 8, 6, 14, tzinfo=UTC)  # a Tuesday, after the daily job's time
    assert ("refresh_accounts", "2026-12-08/1") not in _names(day)
    # The minute-15 tick went missing; the one at 06:17 still queues the refresh for this stretch.
    assert ("refresh_accounts", "2026-12-08/1") in _names(day.replace(minute=17))
    assert ("refresh_followers", "2026-12-08/6") not in _names(day.replace(minute=39))
    assert ("refresh_followers", "2026-12-08/6") in _names(day.replace(minute=52))
    assert all(len(p) <= 16 for _, p in _names(day.replace(hour=23, minute=59)))


# --- "API access blocked" ---

BLOCKED = {"error": {"message": "API access blocked.", "type": "OAuthException", "code": 200, "fbtrace_id": "Abc"}}


def test_graph_recognises_api_access_blocked_and_keeps_metas_code():
    from app.integrations.instagram import ApiAccessBlocked
    from app.integrations.instagram.graph import classify_error

    exc = classify_error(BLOCKED)
    assert isinstance(exc, ApiAccessBlocked)
    assert exc.meta == {"code": 200, "type": "OAuthException", "fbtrace_id": "Abc"}


def _blocked(fake_ig, calls):
    from app.integrations.instagram import ApiAccessBlocked

    def refuse(*a, **k):
        calls.append(1)
        raise ApiAccessBlocked("API access blocked.", raw=BLOCKED)

    for name in ("followers", "follower_gains", "audience", "list_reels", "insights", "comments"):
        setattr(fake_ig, name, refuse)


def test_a_blocked_account_is_paused_backed_off_and_the_creator_told(session, fake_ig, cipher):
    from app.integrations.instagram import AccountPaused, ApiAccessBlocked
    from app.models import Alert

    acct = _connected(session, fake_ig, cipher)
    calls: list = []
    _blocked(fake_ig, calls)
    with pytest.raises(ApiAccessBlocked) as caught:
        accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    until = accounts.note_blocked(session, acct, caught.value, NOW)
    assert len(calls) == 1  # the first refusal stops the run
    assert acct.blocked_at == NOW and until == NOW + timedelta(hours=1)
    assert acct.block["code"] == 200 and acct.block["strikes"] == 1

    # While it waits, nothing calls Meta.
    with pytest.raises(AccountPaused) as caught:
        accounts.token_for(session, acct, fake_ig, cipher, NOW + timedelta(minutes=30))
    assert accounts.note_blocked(session, acct, caught.value, NOW) == until  # our own wait is not a strike
    assert len(calls) == 1

    # Still refused after the wait: the next wait doubles, and the creator is told only once.
    later = NOW + timedelta(hours=1, minutes=5)
    with pytest.raises(ApiAccessBlocked) as caught:
        accounts.refresh_follower_total(session, acct, fake_ig, cipher, later)
    assert accounts.note_blocked(session, acct, caught.value, later) == later + timedelta(hours=2)
    alerts = session.scalars(
        select(Alert).where(Alert.creator_id == acct.creator_id, Alert.kind == "instagram_blocked")
    )
    assert len(alerts.all()) == 1

    # Access comes back: the block lifts and the alert is put away.
    fake_ig.followers = lambda token, ig_user_id: 1950
    after = later + timedelta(hours=3)
    assert accounts.refresh_follower_total(session, acct, fake_ig, cipher, after)
    assert accounts.clear_block(session, acct) and acct.blocked_at is None and acct.followers_count == 1950
    open_alerts = session.scalars(
        select(Alert).where(
            Alert.creator_id == acct.creator_id, Alert.kind == "instagram_blocked", Alert.resolved_at.is_(None)
        )
    )
    assert open_alerts.all() == []


def test_collector_skips_a_blocked_account_and_pauses_one_on_its_first_refusal(session, fake_ig, cipher):
    acct = _connected(session, fake_ig, cipher)
    fake_ig.accounts[acct.ig_user_id].media = [
        MediaItem(f"b{i}", f"Reel {i}", NOW - timedelta(hours=2), shared_to_feed=True) for i in range(3)
    ]
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    calls: list = []
    _blocked(fake_ig, calls)
    collector.run_collector(session, fake_ig, cipher, now=NOW + timedelta(hours=25))
    assert len(calls) == 1 and acct.blocked_at is not None  # one refusal, then the other reels wait
    assert collector.due_snapshots(session, NOW + timedelta(hours=26)) == []
