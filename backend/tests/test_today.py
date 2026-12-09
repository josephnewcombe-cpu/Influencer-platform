"""Try this today: one clip we watched, new words, an overlay, a caption, and versions to test."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.integrations.model_client import FakeModelClient, ModelResult
from app.integrations.storage import LocalStorage
from app.models import CommentTheme, Creator, IgAccount, MetricSnapshot, Post, SnapshotAge, TagSet
from app.services import accounts, builder, remix, tagging, today
from app.services.accounts import token_for
from tests.test_loop import NOW, setup

WHEN = datetime(2026, 12, 1, tzinfo=UTC)


def _account(session, fake_ig, cipher):
    creator = Creator(display_name="Sam")
    session.add(creator)
    session.flush()
    acct = accounts.connect_account(session, creator, "sam", fake_ig, cipher)
    return creator, acct


def _reel(session, acct, i, views, *, watched, shows="", fmt="clip_with_text", sound="ambient", variant=False):
    post = Post(
        ig_account_id=acct.id, ig_media_id=f"td{i}", caption=f"Caption number {i} about bedtime",
        duration_s=8.0 + i, published_at=WHEN - timedelta(days=i), permalink=f"https://ig.example/p/td{i}",
        thumbnail_url=f"https://cdn.example/td{i}.jpg",
    )  # fmt: skip
    session.add(post)
    session.flush()
    session.add(MetricSnapshot(post_id=post.id, age=SnapshotAge.D7, taken_at=WHEN, views=views, shares=2, saves=3))
    tags = {"hook_text": f"Opening {i}", "topic": "bedtime", "opening_visual": shows, "summary": shows, "format": fmt}
    tags["sound"] = sound
    session.add(TagSet(post_id=post.id, vocabulary_version=2, source="video" if watched else "caption", tags=tags))
    session.flush()
    return post


def test_today_offers_only_footage_we_watched_and_shows_our_own_numbers(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    # The biggest reel used licensed music, so Instagram never gave us its video: it is never offered.
    music = _reel(session, acct, 0, 50000, watched=False, shows="", sound="music")
    best = _reel(session, acct, 1, 9000, watched=True, shows="Toddler pouring bath water on the floor")
    talk = _reel(session, acct, 2, 20000, watched=True, shows="Me talking to camera", fmt="talking_to_camera")
    for i in range(3, 9):
        _reel(session, acct, i, 1000 + i * 10, watched=True, shows=f"Kitchen moment {i}")
    session.add(
        CommentTheme(
            creator_id=creator.id,
            kind="question",
            label="How do you get them to sleep",
            comment_count=4,
            post_ids=[str(best.id)],
            examples=["What time is bedtime?"],
        )  # fmt: skip
    )
    session.flush()

    footage = today.clips(session, creator)
    ids = [c["post_id"] for c in footage]
    assert str(music.id) not in ids
    # Something happening beats someone talking, even with fewer views.
    assert ids[0] == str(best.id) and ids.index(str(talk.id)) > ids.index(str(best.id))

    out = today.pick(session, creator, FakeModelClient(), now=NOW)
    assert out["clip"]["post_id"] == str(best.id) and out["clip"]["thumbnail_url"].endswith("td1.jpg")
    assert out["versions"] == today.VERSIONS == len(out["openings"]) and out["style"] in today.STYLES
    assert "[" in out["caption"]  # a gap she fills, never an invented detail
    assert out["reasons"][0]["kind"] == "clip" and "9,000 views" in out["reasons"][0]["line"]
    assert any(r["comments"] == ["What time is bedtime?"] for r in out["reasons"])
    assert creator.today["day"] == NOW.date().isoformat() and "history" not in today.public(creator.today)
    assert not today.is_stale(creator.today, NOW) and today.is_stale(creator.today, NOW + timedelta(days=1))

    # The next day steers away from yesterday's clip.
    nxt = today.pick(session, creator, FakeModelClient(), now=NOW + timedelta(days=1))
    assert nxt["clip"]["post_id"] != str(best.id) and len(creator.today["history"]) == 2


def test_today_drops_openings_she_has_already_posted(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(8):
        _reel(session, acct, i, 1000 * (i + 1), watched=True, shows=f"Moment {i}")

    class Repeats:
        provider, model = "fake", "fake-1"

        def today_pick(self, **kw):
            out = {
                "clip": 99,  # out of range: falls back to the first offered
                "based_on": [0],
                "headline": "Try it",
                "why": "Because.",
                "openings": ["Opening 3", "A new line", "a new line!", "Another new one"],
                "style": "neon",
                "caption": "Fresh caption",
            }
            return ModelResult(out, "fake", "fake-1", 0.0)

    out = today.pick(session, creator, Repeats(), now=NOW)
    assert out["openings"] == ["A new line", "Another new one"]
    assert out["style"] == "classic" and out["clip"]["post_id"] == today.clips(session, creator)[0]["post_id"]


def test_starting_today_builds_one_version_per_opening_with_her_caption_and_look(
    session, fake_ig, cipher, tmp_path, monkeypatch
):
    from tests.conftest import make_clip

    creator, acct, _ = setup(session, fake_ig, cipher, tmp_path, n=6)
    accounts.ingest_back_catalogue(session, acct, fake_ig, cipher, now=NOW)
    reel = make_clip(tmp_path / "best.mp4", seconds=4)

    @contextmanager
    def fetched(source):
        yield str(reel)

    monkeypatch.setattr(tagging, "local_video", fetched)
    post = session.scalars(select(Post).where(Post.ig_account_id == acct.id)).first()
    storage = LocalStorage(str(tmp_path / "store"))
    token = token_for(session, acct, fake_ig, cipher, NOW)
    openings = ["One", "Two", "Three", "Four", "Five"]
    test, variants = remix.start(
        session, creator, post, fake_ig, token, storage, FakeModelClient(),
        hooks=openings, caption="My own caption, all filled in.", style="label", idea="Today: One",
    )  # fmt: skip
    assert sorted(v.recipe["hook_text"] for v in variants) == sorted(openings)
    assert {v.recipe["caption"] for v in variants} == {"My own caption, all filled in."}
    assert {v.recipe["text_style"] for v in variants} == {"label"} and creator.onboarding["text_style"] == "label"
    assert builder.render_variant(session, variants[0], storage)
    assert session.scalar(select(IgAccount)).creator_id == creator.id
