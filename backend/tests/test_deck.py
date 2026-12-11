"""The morning deck: keep or pass each suggestion, and every swipe teaches the next suggestions."""

from app.integrations.gemini import feedback_rules, taste_rules
from app.integrations.model_client import FakeModelClient
from app.services import deck, nextup, today
from tests.test_loop import NOW
from tests.test_today import _account, _reel


def _ready(session, fake_ig, cipher):
    creator, acct = _account(session, fake_ig, cipher)
    for i in range(1, 9):
        _reel(session, acct, i, 1000 * (10 - i), watched=True, shows=f"Moment {i}")
    today.pick(session, creator, FakeModelClient(), now=NOW)
    nextup.suggest(session, creator, FakeModelClient(), now=NOW)
    return creator


def test_the_deck_offers_todays_pick_first_then_the_ideas_and_each_swipe_takes_one_away(session, fake_ig, cipher):
    creator = _ready(session, fake_ig, cipher)
    v = deck.view(creator)
    assert v["cards"][0]["kind"] == "today" and all(c["kind"] == "idea" for c in v["cards"][1:])
    assert len({c["id"] for c in v["cards"]}) == len(v["cards"]) >= 2
    first, second = v["cards"][0], v["cards"][1]

    deck.swipe(creator, first["id"], liked=True, now=NOW)
    deck.swipe(creator, second["id"], liked=False, reason="Not how I talk", now=NOW)
    v = deck.view(creator)
    assert [c["id"] for c in v["kept"]] == [first["id"]] and v["passed"] == 1
    assert first["id"] not in [c["id"] for c in v["cards"]] and second["id"] not in [c["id"] for c in v["cards"]]

    # Swiping again replaces the earlier swipe; undo puts the card back.
    deck.swipe(creator, second["id"], liked=False, reason="Too clickbaity", now=NOW)
    assert sum(1 for f in creator.today_feedback if f.get("card") == second["id"]) == 1
    assert deck.undo(creator, second["id"]) and second["id"] in [c["id"] for c in deck.view(creator)["cards"]]
    assert deck.swipe(creator, "nothing-here", liked=True) is None


def test_what_she_keeps_and_passes_reaches_every_later_suggestion(session, fake_ig, cipher):
    creator = _ready(session, fake_ig, cipher)
    pick, idea = deck.view(creator)["cards"][:2]
    deck.swipe(creator, pick["id"], liked=True, now=NOW)
    deck.swipe(creator, idea["id"], liked=False, reason="Wrong subject", now=NOW)

    liked, rejected = today.likes_for_prompt(creator), today.feedback_for_prompt(creator)
    assert [x["line"] for x in liked] == [pick["title"]] and liked[0]["traits"]["opening"] == pick["line"]
    assert rejected == [{"what": "idea", "line": idea["line"], "reason": "Wrong subject"}]
    assert "Lean towards" in taste_rules(liked) and pick["title"] in taste_rules(liked)
    assert "Wrong subject" in feedback_rules(rejected)

    # A passed idea never comes back, and the next pick and ideas are told about both.
    seen = {}

    class Spy(FakeModelClient):
        def next_reels(self, **kw):
            seen["next"] = kw
            return super().next_reels(**kw)

        def today_pick(self, **kw):
            seen["pick"] = kw
            return super().today_pick(**kw)

    out = nextup.suggest(session, creator, Spy(), now=NOW)
    today.pick(session, creator, Spy(), now=NOW)
    assert idea["line"] in seen["next"]["already"] and seen["next"]["liked"] and seen["next"]["rejected"]
    assert seen["pick"]["liked"][0]["line"] == pick["title"]
    # The fake can only offer lines already shown or passed, so nothing new comes back.
    assert out is None and idea["id"] not in [c["id"] for c in deck.view(creator)["cards"]]


def test_fresh_ideas_are_claimed_once_a_day(session, fake_ig, cipher):
    creator = _ready(session, fake_ig, cipher)
    from datetime import timedelta

    assert not nextup.claim_fresh(creator, NOW)  # made today
    tomorrow = NOW + timedelta(days=1)
    assert nextup.claim_fresh(creator, tomorrow) and not nextup.claim_fresh(creator, tomorrow)
    assert creator.next_reels["ideas"]  # yesterday's stay on show until new ones land


def test_no_two_cards_show_the_same_picture():
    from app.models import Creator

    reel = {"thumbnail_url": "https://cdn.example/a.jpg"}
    other = {"thumbnail_url": "https://cdn.example/b.jpg"}
    ideas = [
        {"idea": "One", "first_line": "First", "reels": [reel]},
        {"idea": "Two", "first_line": "Second", "reels": [reel, other]},
        {"idea": "Three", "first_line": "Third", "reels": [reel]},
    ]
    shown = [c["thumbnail_url"] for c in deck.cards(Creator(next_reels={"ideas": ideas}))]
    assert shown == ["https://cdn.example/a.jpg", "https://cdn.example/b.jpg", None]
