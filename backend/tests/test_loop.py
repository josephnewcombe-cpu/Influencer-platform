"""Closing the loop: the model watches the video, tags meet results, comments become ideas."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.domain.tags import VOCABULARY_VERSION
from app.integrations.instagram import InsightValues, MediaItem
from app.integrations.instagram.graph import GraphInstagramClient
from app.integrations.model_client import FakeModelClient
from app.integrations.storage import LocalStorage
from app.models import BriefFormat, CommentTheme, Concept, Creator, ModelCall, Post, TagSet
from app.services import accounts, audience, builder, patterns, tagging, themes
from app.services.accounts import token_for

NOW = datetime(2026, 12, 7, 19, 0, tzinfo=UTC)


class WatchingModel(FakeModelClient):
    """Tags like the fake, and remembers whether it was handed a real file."""

    def __init__(self):
        self.watched: list[bool] = []

    def tag_video(self, *, video_path, caption):
        from pathlib import Path

        self.watched.append(Path(video_path).is_file())
        out = super().tag_video(video_path="x", caption=caption)
        # Even reels open with a question, odd ones with a claim.
        n = int(caption.rsplit(" ", 1)[-1])
        out.output["hook_type"] = "question" if n % 2 == 0 else "claim"
        return out


def setup(session, ig, cipher, tmp_path, n=10):
    creator = Creator(display_name="Sam")
    session.add(creator)
    session.flush()
    acct = accounts.connect_account(session, creator, "sam", ig, cipher)
    video = tmp_path / "reel.mp4"
    video.write_bytes(b"not really a video")
    fake = ig.accounts[acct.ig_user_id]
    fake.media = [
        MediaItem(f"r{i}", f"Old reel {i}", NOW - timedelta(days=30 - i), media_url=f"https://cdn.example/r{i}.mp4")
        for i in range(n)
    ]
    for i in range(n):
        # Question hooks (even) get shared three times as often.
        rate = 0.03 if i % 2 == 0 else 0.01
        ig.insight_overrides[f"r{i}"] = InsightValues(views=6000, reach=5000, shares=round(5000 * rate), saves=10)
    return creator, acct, video


def test_reels_with_a_video_link_are_tagged_from_the_video(session, fake_ig, cipher, tmp_path, monkeypatch):
    creator, acct, video = setup(session, fake_ig, cipher, tmp_path)
    model = WatchingModel()
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, model, now=NOW)
    # Ingest leaves watchable reels for the tagging step instead of guessing from the caption.
    assert session.scalars(select(TagSet)).all() == []

    from contextlib import contextmanager

    @contextmanager
    def fetched(source):
        yield str(video) if source and "r3" not in source else None  # r3's link has expired

    monkeypatch.setattr(tagging, "local_video", fetched)
    storage = LocalStorage(str(tmp_path))
    sources = tagging.sources_for_account(
        session, acct, fake_ig, token_for(session, acct, fake_ig, cipher, NOW), storage
    )
    assert len(sources) == 10
    for post_id, source in sources.items():
        tagging.tag_post(session, session.get(Post, post_id), model, source)

    sets = session.scalars(select(TagSet)).all()
    assert len(sets) == 10 and all(t.vocabulary_version == VOCABULARY_VERSION for t in sets)
    assert sorted(t.source for t in sets).count("video") == 9
    assert model.watched.count(True) == 9
    assert all(t.tags["summary"] and t.tags["objective"] for t in sets)
    # Only the reel that fell back to its caption is still waiting for a proper look.
    again = tagging.sources_for_account(session, acct, fake_ig, token_for(session, acct, fake_ig, cipher, NOW), storage)
    assert len(again) == 1


def test_tags_joined_to_results_reach_the_audit_and_the_brief(session, fake_ig, cipher, tmp_path, monkeypatch):
    creator, acct, video = setup(session, fake_ig, cipher, tmp_path)
    model = WatchingModel()
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, model, now=NOW)
    for post in session.scalars(select(Post)).all():
        tagging.tag_post(session, post, model, str(video))

    found = patterns.find(session, creator)
    by_value = {(p["tag"], p["value"]): p for p in found}
    q = by_value[("hook_type", "question")]
    assert q["outcome"] == "works" and q["reels"] == 5 and q["lift"] > 1.25
    assert by_value[("hook_type", "claim")]["outcome"] == "avoid"

    seen = {}

    class Spy(FakeModelClient):
        def write_brief(self, **kw):
            seen.update(kw)
            return super().write_brief(**kw)

    concept = Concept(creator_id=creator.id, idea="the 3am wake-up")
    session.add(concept)
    session.flush()
    builder.create_brief(session, concept, BriefFormat.LIGHT, Spy())
    assert any("question" in line and "past reels" in line for line in seen["playbook"])


def test_too_few_reels_makes_no_pattern_claims(session, fake_ig, cipher, tmp_path):
    creator, acct, video = setup(session, fake_ig, cipher, tmp_path, n=4)
    model = WatchingModel()
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, model, now=NOW)
    for post in session.scalars(select(Post)).all():
        tagging.tag_post(session, post, model, str(video))
    assert patterns.find(session, creator) == []


def test_comment_themes_become_ideas_and_brief_lines(session, fake_ig, cipher, tmp_path):
    creator, acct, _ = setup(session, fake_ig, cipher, tmp_path, n=4)
    at = NOW - timedelta(days=2)
    fake_ig.comment_store["r0"] = [("c1", "How many days a week do you run?", at), ("c2", "love this so much!!", at)]
    fake_ig.comment_store["r1"] = [
        ("c3", "What shoes are those please?", at),
        ("c4", "More of this please, so helpful", at),
    ]
    fake_ig.comment_store["r2"] = [("c5", "Do you stretch before or after?", at), ("c6", "more of these please", at)]
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)

    found = themes.detect_themes(session, creator, FakeModelClient(), now=NOW)
    kinds = {t.kind: t for t in found}
    assert kinds["question"].comment_count == 3 and len(kinds["question"].post_ids) == 3
    assert kinds["question"].idea
    assert kinds["request"].comment_count == 2
    assert all("@" not in e for t in found for e in t.examples)
    assert any("Viewers keep asking" in line for line in themes.for_brief(session, creator.id))

    # A second run replaces the themes instead of piling them up.
    themes.detect_themes(session, creator, FakeModelClient(), now=NOW)
    assert len(session.scalars(select(CommentTheme)).all()) == 2


def test_graph_comments_follow_pages_take_replies_and_drop_the_creators_own():
    pages = [
        {
            "data": [
                {
                    "id": "1",
                    "text": "How long did it take?",
                    "timestamp": "2026-12-01T10:00:00+0000",
                    "username": "viewer_a",
                    "replies": {
                        "data": [
                            {
                                "id": "2",
                                "text": "About a month!",
                                "timestamp": "2026-12-01T11:00:00+0000",
                                "username": "Sam",
                            },
                            {
                                "id": "3",
                                "text": "Same question",
                                "timestamp": "2026-12-01T12:00:00+0000",
                                "username": "b",
                            },
                        ]
                    },
                }
            ],
            "paging": {"cursors": {"after": "p2"}, "next": "https://graph/next"},
        },
        {"data": [{"id": "4", "text": "Part two please", "timestamp": "2026-12-02T10:00:00+0000", "username": "c"}]},
    ]
    calls = []

    client = GraphInstagramClient.__new__(GraphInstagramClient)

    def fake_call(method, path, token, **params):
        calls.append(dict(params))
        return pages[len(calls) - 1]

    client._call = fake_call
    rows = client.comments("tok", "media1", exclude_username="sam")
    assert [r[0] for r in rows] == ["1", "3", "4"]
    assert all(len(r) == 3 for r in rows)  # id, text, time: no username leaves the client
    assert calls[1]["after"] == "p2"


# --- growth and the no-filming first test ---


def test_followers_are_recorded_and_growth_is_summarised(session, fake_ig, cipher, tmp_path):
    from datetime import timedelta as td

    from app.models import FollowerDay
    from app.services import growth

    creator, acct, _ = setup(session, fake_ig, cipher, tmp_path, n=10)
    fake_ig.accounts[acct.ig_user_id].followers_count = 1640
    # Space the reels three days apart; the well-shared (even) ones are followed by more new followers.
    gains = {}
    for i, m in enumerate(fake_ig.accounts[acct.ig_user_id].media):
        m.published_at = NOW - td(days=29 - 3 * i)
        day = m.published_at.date()
        gains[day] = 8 + i if i % 2 == 0 else 1
        gains[day + td(days=1)] = 2 if i % 2 == 0 else 0
    fake_ig.follower_gains = lambda token, ig_user_id, days=30: sorted(gains.items())
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)  # a second run adds no duplicate days

    today = session.scalar(select(FollowerDay).where(FollowerDay.day == NOW.date()))
    assert today.followers == 1640 and acct.followers_count == 1640
    assert len(session.scalars(select(FollowerDay)).all()) == 21

    out = growth.summary(session, creator, now=NOW)
    assert out["followers"] == 1640 and out["gained_7d"] == 19 and out["gained_30d"] == sum(gains.values())
    assert out["predictor"]["metric"] == "shares_per_reach" and out["predictor"]["matches_current"]


def test_rank_correlation():
    from app.services.growth import rank_correlation

    assert rank_correlation([1, 2, 3, 4], [10, 20, 30, 40]) == 1
    assert rank_correlation([1, 2, 3, 4], [4, 3, 2, 1]) == -1
    assert rank_correlation([1, 1, 1], [1, 2, 3]) is None


def test_remix_builds_a_test_from_a_past_reel_with_no_filming(session, fake_ig, cipher, tmp_path, monkeypatch):
    from contextlib import contextmanager

    from app.models import Clip, ClipStatus
    from app.services import remix
    from tests.conftest import make_clip

    creator, acct, _ = setup(session, fake_ig, cipher, tmp_path, n=6)
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    reel = make_clip(tmp_path / "best.mp4", seconds=4)

    @contextmanager
    def fetched(source):
        yield str(reel)

    monkeypatch.setattr(tagging, "local_video", fetched)
    best = remix.candidates(session, creator)
    assert len(best) == 3 and best[0]["value"] >= best[-1]["value"]

    post = session.get(Post, __import__("uuid").UUID(best[0]["post_id"]))
    storage = LocalStorage(str(tmp_path / "store"))
    token = token_for(session, acct, fake_ig, cipher, NOW)
    test, variants = remix.start(session, creator, post, fake_ig, token, storage, FakeModelClient())

    assert len(variants) == 5 and len({v.recipe["hook_text"] for v in variants}) == 5
    clip = session.scalar(select(Clip))
    assert clip.status is ClipStatus.READY and storage.size(clip.storage_path)
    assert reel.is_file()  # the download itself is left for its own clean-up
    assert session.scalar(select(Concept)).idea.startswith("New openings for")
    # The stored clip renders like any filmed one.
    out = builder.render_variant(session, variants[0], storage)
    assert storage.size(out)


def test_background_comment_reads_skip_the_model_until_new_comments_arrive(session, fake_ig, cipher, tmp_path):
    creator, acct, _ = setup(session, fake_ig, cipher, tmp_path, n=4)
    at = NOW - timedelta(days=2)
    fake_ig.comment_store["r0"] = [("c1", "How many days a week do you run?", at), ("c2", "more of this please", at)]
    fake_ig.comment_store["r1"] = [("c3", "What shoes are those please?", at), ("c4", "more of these please", at)]
    fake_ig.comment_store["r2"] = [("c5", "Do you stretch before or after?", at)]
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    model = FakeModelClient()

    def calls(purpose):
        return len(session.scalars(select(ModelCall).where(ModelCall.purpose == purpose)).all())

    audience.detect_audiences(session, creator, model, now=NOW, only_if_changed=True)
    themes.detect_themes(session, creator, model, now=NOW, only_if_changed=True)
    assert (calls("comment_groups"), calls("comment_themes")) == (1, 1)

    # Nothing new: the model is not asked again, and the themes already found stay.
    assert audience.detect_audiences(session, creator, model, now=NOW, only_if_changed=True) == []
    assert themes.detect_themes(session, creator, model, now=NOW, only_if_changed=True) == []
    assert (calls("comment_groups"), calls("comment_themes")) == (1, 1)
    assert len(session.scalars(select(CommentTheme)).all()) == 2

    # Asked for directly (the creator pressed refresh), it always runs.
    themes.detect_themes(session, creator, model, now=NOW)
    assert calls("comment_themes") == 2

    # A new comment arrives: both are read again.
    fake_ig.comment_store["r3"] = [("c6", "Where do you run in winter?", at)]
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    audience.detect_audiences(session, creator, model, now=NOW, only_if_changed=True)
    themes.detect_themes(session, creator, model, now=NOW, only_if_changed=True)
    assert (calls("comment_groups"), calls("comment_themes")) == (2, 3)


def test_patterns_fall_back_to_views_when_most_reels_have_no_shares(session, fake_ig, cipher, tmp_path):
    from app.models import MetricSnapshot

    creator, acct, video = setup(session, fake_ig, cipher, tmp_path)
    model = WatchingModel()
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, model, now=NOW)
    for post in session.scalars(select(Post)).all():
        tagging.tag_post(session, post, model, str(video))
    for snap in session.scalars(select(MetricSnapshot)).all():
        snap.shares = 0
        snap.saves = 0
    session.flush()

    found = patterns.find(session, creator)
    assert all("0.0x" not in p["finding"] for p in found)
    assert all("views" in p["finding"] for p in found)
