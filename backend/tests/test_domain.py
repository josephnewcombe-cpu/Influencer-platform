import uuid
from datetime import date, time

import pytest

from app.domain import verdict as v
from app.domain.combinations import level_balance, pick_combinations
from app.domain.recipe import Recipe
from app.domain.schedule import plan_schedule
from app.domain.tags import too_similar, validate_tags
from app.models import Confidence, LeadMetric, VerdictCall

# --- combinations ---


def test_picker_balances_levels_and_is_distinct():
    factors = {"opener": ["o1", "o2", "o3"], "ending": ["e1", "e2"], "hook": ["h1", "h2"]}
    combos = pick_combinations(factors, 12, seed=1)
    assert len({tuple(c.values()) for c in combos}) == 12
    bal = level_balance(combos)
    assert set(bal["opener"].values()) == {4}
    assert set(bal["ending"].values()) == {6}
    assert set(bal["hook"].values()) == {6}


def test_picker_six_from_three_by_two_by_two_keeps_every_level_at_least_twice():
    combos = pick_combinations({"opener": ["a", "b", "c"], "ending": ["x", "y"], "hook": ["p", "q"]}, 6, seed=3)
    for counts in level_balance(combos).values():
        assert min(counts.values()) >= 2


def test_picker_refuses_more_than_grid():
    with pytest.raises(ValueError):
        pick_combinations({"a": ["1", "2"], "b": ["x"]}, 3)


# --- recipe ---


def test_meaning_key_ignores_caption_and_cosmetics():
    clip = uuid.uuid4()
    a = Recipe(format="light", light_clip_id=clip, hook_text="Watch this", caption="one")
    b = Recipe(format="light", light_clip_id=clip, hook_text="watch this ", caption="two", cosmetic={"mirror": True})
    c = Recipe(format="light", light_clip_id=clip, hook_text="Something else")
    assert a.meaning_key() == b.meaning_key()
    assert a.meaning_key() != c.meaning_key()


def test_full_recipe_requires_opener_core_ending():
    with pytest.raises(ValueError):
        Recipe(format="full", opener_clip_id=uuid.uuid4())


# --- tags ---


def test_tag_validation_and_similarity():
    base = {
        "hook_type": "question",
        "hook_text": "Why?",
        "opening_visual": "face",
        "topic": "sleep",
        "audience_cue": "new mums",
        "feeling": "tired",
        "format": "talking_to_camera",
        "pace_cuts": 3,
        "length_s": 12,
        "sound": "voice",
        "call_to_action": "follow",
        "summary": "a mum talks about broken sleep",
        "intent": "make tired parents feel seen",
        "objective": "grow",
        "text_background": "white_box",
        "text_font": "plain",
        "text_position": "top",
    }
    assert validate_tags(base)["pace_cuts"] == 3
    with pytest.raises(ValueError):
        validate_tags({**base, "text_font": "comic"})
    with pytest.raises(ValueError):
        validate_tags({**base, "hook_type": "shout"})
    assert too_similar(base, {**base, "topic": "different"})  # topic is not a difference key
    assert not too_similar(base, {**base, "hook_type": "claim"})


# --- schedule ---


def test_schedule_matched_times_across_days():
    ids = [f"v{i}" for i in range(6)]
    plan = plan_schedule(ids, date(2026, 12, 7), time(18, 0), "Europe/London", per_day=2, jitter_minutes=0, seed=4)
    assert sorted(i for i, _ in plan) == sorted(ids)
    days = [t.date() for _, t in plan]
    assert len(set(days)) == 3
    assert {t.hour for _, t in plan[::2]} == {18}  # London is UTC in December
    assert [i for i, _ in plan] != ids  # shuffled


# --- verdict engine ---


HISTORY = [0.010, 0.012, 0.011, 0.009, 0.010, 0.013, 0.011, 0.010, 0.012, 0.011] * 2


def _results(values, reach=1000, elements=None):
    return [
        v.VariantResult(f"v{i}", (elements or (lambda i: {"hook": f"h{i}"}))(i), reach, val)
        for i, val in enumerate(values)
    ]


def test_lead_value_rates():
    assert v.lead_value(LeadMetric.SHARES_PER_REACH, reach=1000, shares=25) == 0.025
    assert v.lead_value(LeadMetric.WATCH_SHARE, reach=None, avg_watch_time_ms=6000, duration_s=12) == 0.5
    assert v.lead_value(LeadMetric.SAVES_PER_REACH, reach=0, saves=3) is None


def test_clear_winner():
    base = v.build_baseline(HISTORY)
    res = v.decide(_results([0.010, 0.011, 0.012, 0.010, 0.030, 0.011], reach=4000), base)
    assert res.call is VerdictCall.WINNER
    assert res.winner_variant_id == "v4"
    assert res.confidence in (Confidence.MEDIUM, Confidence.HIGH)


def test_not_enough_reach_says_so():
    base = v.build_baseline([0.01] * 6)
    res = v.decide(_results([0.01, 0.05, 0.02], reach=100), base)
    assert res.call is VerdictCall.KEEP_TESTING
    assert res.confidence is Confidence.LOW
    assert "Not enough data" in res.reason


def test_flat_round_one_keeps_testing_round_two_pivots():
    hist = [0.010, 0.012, 0.011, 0.009, 0.010, 0.013, 0.011, 0.010, 0.012, 0.011]
    base = v.build_baseline(hist)
    flat = _results([0.0105, 0.011, 0.0108, 0.0112, 0.0109, 0.0111])
    assert v.decide(flat, base, round_number=1).call is VerdictCall.KEEP_TESTING
    res = v.decide(flat, base, round_number=2)
    assert res.call is VerdictCall.PIVOT
    assert res.confidence is Confidence.MEDIUM


def test_element_effect_can_win_without_single_standout():
    # Openers a/b/c x endings x/y; opener "a" lifts every variant it appears in.
    combos = [("a", "x"), ("a", "y"), ("b", "x"), ("b", "y"), ("c", "x"), ("c", "y")]
    vals = [0.020, 0.021, 0.010, 0.011, 0.010, 0.0105]
    results = [
        v.VariantResult(f"v{i}", {"opener": o, "ending": e}, 6000, val)
        for i, ((o, e), val) in enumerate(zip(combos, vals, strict=True))
    ]
    base = v.build_baseline(HISTORY, [[0.010, 0.012], [0.011, 0.0105]])
    res = v.decide(results, base)
    assert res.call is VerdictCall.WINNER
    top = res.winning_elements[0]
    assert (top.element_type, top.level) == ("opener", "a")


def test_reroll_spread_widens_normal_luck():
    assert v.reroll_spread([[1.0, 1.0]]) == 0
    assert v.reroll_spread([[1.0, 3.0], [2.0, 2.0]]) == pytest.approx(1.0)
    assert v.reroll_spread([[1.0]]) is None


def test_fatigue_flags_sustained_decline_only():
    assert v.fatigue([0.03, 0.031, 0.029, 0.02, 0.019, 0.018], spread=0.004)
    assert not v.fatigue([0.03, 0.031, 0.029, 0.02, 0.03, 0.018], spread=0.004)


def test_boost_candidates_ranked_and_capped():
    base = v.build_baseline([0.010, 0.011, 0.012, 0.010, 0.009, 0.011])
    posts = [
        ("p1", 0.030, 900),
        ("p2", 0.020, 900),
        ("p3", 0.050, 100),
        ("p4", 0.011, 900),
        ("p5", 0.025, 900),
        ("p6", 0.022, 900),
    ]
    out = v.boost_candidates(posts, base)
    assert [p["post_id"] for p in out] == ["p1", "p5", "p6"]


def test_low_reach_fluke_is_not_a_winner():
    # 6 shares from 300 people looks like double the usual 1%, but counting noise alone explains it.
    base = v.build_baseline(HISTORY)
    res = v.decide(_results([0.010, 0.010, 0.0133, 0.010, 0.020, 0.0067], reach=300), base)
    assert res.call is VerdictCall.KEEP_TESTING
    # The same rates at ten times the reach are a real difference.
    assert v.decide(_results([0.010, 0.010, 0.0133, 0.010, 0.020, 0.0067], reach=6000), base).call is VerdictCall.WINNER


def test_margin_grows_with_variants_and_thin_history():
    t = v.Thresholds()
    assert t.margin(12) > t.margin(6) > t.margin(1)
    assert t.margin(6, n_history=8) > t.margin(6, n_history=50) > t.margin(6)
    assert v.Thresholds.from_overrides({"min_reach": 150}).min_reach == 150
    assert v.Thresholds(win_margin=1.0).margin(6) == 1.0


def test_sampling_noise():
    assert v.sampling_noise(0.01, 300) == pytest.approx(0.00574, abs=1e-4)
    assert v.sampling_noise(0.01, 3000) < v.sampling_noise(0.01, 300)


def test_rules_rarely_crown_a_winner_when_nothing_differs():
    from app.domain.backtest import simulate_false_winner_rate as sim

    assert sim(n_variants=6, reach=800, trials=300, seed=1)["winner_rate"] < 0.2
    assert sim(n_variants=6, reach=3000, trials=150, seed=1, lift=3.0)["correct_winner_rate"] > 0.8


def test_replay_scores_each_post_against_only_what_came_before():
    from datetime import UTC, datetime, timedelta

    from app.domain.backtest import Point, replay_history, sweep

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    values = [0.010, 0.011, 0.009, 0.012, 0.010, 0.011, 0.010, 0.040, 0.011, 0.010]
    points = [Point(f"p{i}", t0 + timedelta(days=i), val, 3000) for i, val in enumerate(values)]
    replay = replay_history(points)
    assert [r["read"] for r in replay[:5]] == [False] * 5  # not enough history yet
    assert [r["post_id"] for r in replay if r["stand_out"]] == ["p7"]
    rows = sweep(points, min_reaches=(300, 5000), rates=(0.05,))
    assert rows[0]["stand_outs"] == 1 and rows[1]["read"] == 0
