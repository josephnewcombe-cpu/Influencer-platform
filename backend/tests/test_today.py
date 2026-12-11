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

    # The next day steers away from yesterday's clip, once she has seen it.
    today.mark_seen(creator)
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
                "openings": [
                    {"line": "Opening 3", "based_on": [0]},  # she posted this one already
                    {"line": "A new line", "based_on": [0], "type": "question"},
                    {"line": "a new line!", "based_on": [0]},  # the same words again
                    {"line": "Rests on nothing", "based_on": [99]},  # no evidence: a guess, dropped
                    {"line": "Another new one", "based_on": [1], "why": "From your best reel"},
                ],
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


def test_footage_already_posted_three_times_is_never_offered_and_reused_footage_comes_last(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    # The mug clip went viral and was then posted again and again: same length every time.
    mug = [_reel(session, acct, i, 90000 - i, watched=True, shows="Mug on the counter") for i in range(3)]
    for p in mug:
        p.duration_s = 7.4
    twice = [_reel(session, acct, i, 20000, watched=True, shows="Garden swing") for i in (3, 4)]
    for p in twice:
        p.duration_s = 12.2
    fresh = _reel(session, acct, 5, 3000, watched=True, shows="Kitchen dance")
    for i in range(6, 9):
        _reel(session, acct, i, 1000 + i, watched=True, shows=f"Moment {i}")
    session.flush()

    footage = today.clips(session, creator)
    ids = [c["post_id"] for c in footage]
    assert not {str(p.id) for p in mug} & set(ids)
    swing = next(c for c in footage if c["shows"] == "Garden swing")
    assert swing["times_posted"] == 2 and ids[-1] == swing["post_id"]
    assert ids[0] == str(fresh.id)


def test_numbers_she_never_wrote_become_gaps():
    caption = "It took 20–45 minutes to settle. The bruise was 4cm. Four years of this. Since 2024, 3 times a week."
    out, replaced = today.guard_numbers(caption, ["We waited 20-45 minutes again", "back in 2024"])
    assert out == (
        "It took 20–45 minutes to settle. The bruise was [how many]cm. [how many] years of this. "
        "Since 2024, [how many] times a week."
    )
    assert replaced == ["4cm", "Four years", "3 times"]


def test_a_creator_without_enough_reels_costs_one_attempt_a_day(session, fake_ig, cipher):
    creator, _ = _account(session, fake_ig, cipher)
    assert today.claim_refresh(creator, NOW) is True
    assert today.claim_refresh(creator, NOW + timedelta(hours=3)) is False
    assert today.public(creator.today) is None
    assert today.claim_refresh(creator, NOW + timedelta(days=1)) is True


def test_openings_lean_on_the_kind_subject_and_comments_that_work_for_her(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    kinds = ["story_opener"] * 5 + ["claim"] * 4 + ["question"] * 4
    views = [1900, 2000, 1800, 2400, 1950] + [1400, 1300, 1450, 1350] + [1400, 1380, 1420, 1500]
    for i, (k, v) in enumerate(zip(kinds, views, strict=True)):
        post = _reel(session, acct, i, v, watched=True, shows=f"Moment {i}")
        ts = session.scalar(select(TagSet).where(TagSet.post_id == post.id))
        ts.tags = {**ts.tags, "hook_type": k}
    creator.working = {
        "subjects": [
            {
                "label": "Motherhood with undiagnosed ADHD",
                "lift": 2.9,
                "outcome": "works",
                "usual_views": 5800,
                "reels": 6,
            },
            {"label": "Sensory overload", "lift": 1.4, "outcome": "works", "usual_views": 2700, "reels": 4},
            {"label": "Recipes", "lift": 0.5, "outcome": "avoid", "usual_views": 900, "reels": 4},
        ]
    }
    session.add_all(
        [
            CommentTheme(
                creator_id=creator.id, kind="relate", label="Neurodivergent alongside my child", comment_count=14
            ),
            CommentTheme(creator_id=creator.id, kind="relate", label="Loud noises", comment_count=4),
        ]
    )
    session.flush()

    plan = today.opening_plan(session, creator)
    assert plan["lead_type"] == "story_opener"
    assert [r["type"] for r in plan["results"]][0] == "story_opener"
    assert [s["label"] for s in plan["subjects"]] == ["Motherhood with undiagnosed ADHD", "Sensory overload"]
    assert plan["top_theme"]["label"] == "Neurodivergent alongside my child"

    from app.integrations.gemini import opening_rules

    rules = opening_rules(plan, 5)
    assert "make 3 or 4 of the openings that kind" in rules and "Motherhood with undiagnosed ADHD" in rules
    assert "Neurodivergent alongside my child" in rules

    out = today.pick(session, creator, FakeModelClient(), now=NOW)
    hooks = next(r for r in out["reasons"] if r["kind"] == "hooks")
    assert hooks["line"].startswith("Your story openings get a usual 1,950 views")


def test_with_no_clear_winner_each_opening_is_a_different_kind(session, fake_ig, cipher):
    from app.integrations.gemini import opening_rules

    creator, _ = _account(session, fake_ig, cipher)
    plan = today.opening_plan(session, creator)
    assert plan["lead_type"] is None and plan["top_theme"] is None
    assert "each opening a different kind" in opening_rules(plan, 5)


def test_each_opening_carries_its_own_evidence_and_turned_down_lines_never_return(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(8):
        _reel(session, acct, i, 1000 * (i + 1), watched=True, shows=f"Moment {i}")
    out = today.pick(session, creator, FakeModelClient(), now=NOW)
    details = out["opening_details"]
    assert [d["line"] for d in details] == out["openings"]
    assert all(d["evidence"] for d in details)
    assert all("views" in e["line"] or e["comments"] or e["reels"] for d in details for e in d["evidence"])

    # She turns the first one down and says why.
    gone = out["openings"][0]
    new = today.replace_opening(
        session, creator, FakeModelClient(), line=gone, reason="I'd never say it like that", current=out["openings"]
    )
    assert new["line"] != gone and new["evidence"] and creator.today["openings"][0] == new["line"]
    assert creator.today_feedback[-1] == {
        "what": "opening",
        "line": gone,
        "reason": "I'd never say it like that",
        "day": creator.today_feedback[-1]["day"],
        "liked": False,
    }

    # Her reason reaches every later pick, and the line she turned down can't come back.
    seen = {}

    class Spy(FakeModelClient):
        def today_pick(self, **kw):
            seen.update(kw)
            r = super().today_pick(**kw)
            r.output["openings"][1]["line"] = gone
            return r

    again = today.pick(session, creator, Spy(), now=NOW + timedelta(days=1))
    assert {"what": "opening", "line": gone, "reason": "I'd never say it like that"} in seen["rejected"]
    assert gone not in again["openings"]


def test_feedback_becomes_standing_rules_in_the_prompt():
    from app.integrations.gemini import feedback_rules

    rules = feedback_rules([{"what": "opening", "line": "Be honest:", "reason": "too clickbaity"}])
    assert "standing rules" in rules and "'Be honest:', because: 'too clickbaity'" in rules
    assert feedback_rules([]) == ""


def test_openings_that_invent_details_or_promise_a_payoff_are_dropped_and_themes_show_once(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(8):
        _reel(session, acct, i, 1000 * (i + 1), watched=True, shows=f"Moment {i}")
    session.add(
        CommentTheme(
            creator_id=creator.id,
            kind="question",
            label="How do you stay calm",
            comment_count=9,
            post_ids=[],
            examples=["How are you so calm?"],
        )  # fmt: skip
    )
    session.flush()
    plan = today.opening_plan(session, creator)
    evidence = [
        {"kind": "comments", "key": "theme:how do you stay calm", "detail": "", "reels": [],
         "line": "Viewers ask: How do you stay calm (9 comments).", "comments": ["How are you so calm?"]},
    ]  # fmt: skip
    own = ["Caption number 1 about bedtime"]
    raws = [
        {"line": "My baby woke every 45 minutes", "based_on": [0]},  # a number she never wrote
        {"line": "I tried everything. Here is what happened", "based_on": [0]},  # a payoff the clip can't show
        {"line": "How do I stay calm? I don't, always", "based_on": [0], "uses": ["comments"], "type": "question"},
    ]
    out = today._openings(raws, evidence, plan, creator, set(), own)
    assert [o["line"] for o in out] == ["How do I stay calm? I don't, always"]
    themes = [e for e in out[0]["evidence"] if e["kind"] == "comments"]
    assert len(themes) == 1  # the same theme from the evidence and from "uses" is shown once


def test_theme_and_subject_labels_from_last_time_are_offered_back(session, fake_ig, cipher, monkeypatch):
    from app.services import themes

    creator, _ = _account(session, fake_ig, cipher)
    session.add(CommentTheme(creator_id=creator.id, kind="topic", label="Both of us neurodivergent", comment_count=14))
    session.flush()
    seen = {}
    monkeypatch.setattr(themes, "recent_comments", lambda *a: ([f"comment number {i}" for i in range(6)], ["p"] * 6))

    class Spy(FakeModelClient):
        def comment_themes(self, **kw):
            seen.update(kw)
            return super().comment_themes(**kw)

    themes.detect_themes(session, creator, Spy())
    assert seen["previous"] == ["Both of us neurodivergent"]


def test_near_repeats_of_her_own_lines_are_caught():
    used = {"I genuinely thought I was just really, really bad at coping"}
    assert today.near_repeat("I genuinely thought I was failing because my baby woke hourly", used)
    assert today.near_repeat("i genuinely thought i was just really bad at coping!", used)
    assert not today.near_repeat("The moment I stopped fighting bath time", used)


def test_why_never_claims_how_something_performed_and_the_winning_kind_leads():
    assert today.no_claims("This is your strongest quiet footage. It shows a calm walk.") == "It shows a calm walk."
    details = [
        {"line": "a", "type": "claim"},
        {"line": "b", "type": "story_opener"},
        {"line": "c", "type": "story_opener"},
    ]
    assert [d["line"] for d in today.lead_first(details, "story_opener")] == ["b", "c", "a"]
    assert today.lead_first(details, None) == details


def test_the_one_line_reason_uses_only_our_numbers():
    plan = {
        "lead_type": "story_opener",
        "results": [
            {"type": "story_opener", "usual_views": 1350, "reels": 6},
            {"type": "question", "usual_views": 1000, "reels": 5},
        ],
        "subjects": [{"label": "bath time", "lift": 1.8}],
    }
    clip = {"times_usual": 2.3}
    assert today.summary(plan, clip) == "Your story openings get about 35% more views than your other kinds of opening."
    # No clear winning kind: the clip's own lift, then a subject's, then a plain line with no numbers.
    plan["lead_type"] = None
    assert today.summary(plan, clip) == "This clip got about 2.3x your usual views, so it's worth new words."
    assert "1.8x" in today.summary(plan, {"times_usual": 1.0})
    plan["subjects"] = []
    assert not any(ch.isdigit() for ch in today.summary(plan, {"times_usual": 1.0}).replace(str(today.VERSIONS), ""))


def test_spans_ordinals_and_spelled_out_lengths_she_never_wrote_become_gaps():
    own = ["The first year was the hardest", "We tried for a month"]
    out, replaced = today.guard_numbers(
        "I spent a year blaming myself. The first year was hard. "
        "In the second year he woke if I moved four centimetres.",
        own,
    )
    assert "I spent [how long] blaming myself" in out
    assert "The first year was hard" in out  # she wrote it, so it stays
    assert "the [which] year" in out.lower() and "[how many] centimetres" in out
    assert replaced and "a month" not in " ".join(replaced)
    assert today.guard_numbers("We tried for a month and it worked", own)[1] == []


def test_a_rebuild_she_never_saw_does_not_count_against_its_clip(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(1, 9):
        _reel(session, acct, i, 1000 * (10 - i), watched=True, shows=f"Moment {i}")
    first = today.pick(session, creator, FakeModelClient(), now=NOW)
    # Rebuilt the same morning before she opened the app: same clip again, one history entry.
    again = today.pick(session, creator, FakeModelClient(), now=NOW)
    assert again["clip"]["post_id"] == first["clip"]["post_id"] and len(creator.today["history"]) == 1
    # Once she has seen it, the next pick steers away from it.
    assert today.mark_seen(creator) and not today.mark_seen(creator)
    nxt = today.pick(session, creator, FakeModelClient(), now=NOW)
    assert nxt["clip"]["post_id"] != first["clip"]["post_id"] and len(creator.today["history"]) == 2


def test_an_opening_whose_reason_was_all_claims_explains_itself_from_the_evidence():
    ev = [
        {
            "kind": "comments",
            "key": "t",
            "line": "Viewers ask: how do you stay calm (11 comments).",
            "reels": [],
            "comments": [],
        }
    ]
    raw = {"line": "Why do we blame ourselves?", "type": "question", "based_on": [0], "why": "This gets 3x more views."}
    out = today._opening(raw, ev, {"results": [], "lead_type": None}, Creator(), [])
    assert out["why"] == "Built on this from your account: Viewers ask: how do you stay calm (11 comments)."
