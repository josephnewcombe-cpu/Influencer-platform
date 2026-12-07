"""Closing the loop: the model watches the video, tags meet results, comments become ideas."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.domain.tags import VOCABULARY_VERSION
from app.integrations.instagram import InsightValues, MediaItem
from app.integrations.instagram.graph import GraphInstagramClient
from app.integrations.model_client import FakeModelClient
from app.integrations.storage import LocalStorage
from app.models import BriefFormat, CommentTheme, Concept, Creator, Post, TagSet
from app.services import accounts, builder, patterns, tagging, themes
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
