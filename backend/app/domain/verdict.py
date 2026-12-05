"""Verdict engine: arithmetic on metrics, no AI.

Turns noisy metrics from small accounts into one of three calls (winner, keep testing,
pivot) with a stated confidence. Thresholds are starting defaults to be tuned on pilot data.

Notes from the API findings (Dec 2026):
- The API reports no follows per reel, so the growth goal leads on shares per reach.
- Trial reels have no follower/non-follower split; readings taken before the creator
  graduates a trial are treated as non-follower reach.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace

from app.models import Confidence, Goal, LeadMetric, VerdictCall

LEAD_METRIC_FOR_GOAL = {
    Goal.GROW: LeadMetric.SHARES_PER_REACH,
    Goal.SELL: LeadMetric.SAVES_PER_REACH,
    Goal.BRAND: LeadMetric.WATCH_SHARE,
}


@dataclass(frozen=True)
class Thresholds:
    min_reach: int = 300  # a variant below this reach is not read
    min_eligible_variants: int = 3
    # Chance that a test where nothing truly differs still produces a "winner". The margin a
    # variant must clear grows with the number of variants compared, so twelve variants do not
    # get twelve chances at a lucky win.
    false_winner_rate: float = 0.10
    medium_conf_rate: float = 0.05
    high_conf_rate: float = 0.01
    # Fixed margin in spreads; overrides false_winner_rate when set.
    win_margin: float | None = None
    boost_margin: float = 1.5
    pivot_after_round: int = 2
    min_history_for_baseline: int = 5
    fatigue_window: int = 3

    def margin(self, n_compared: int, rate: float | None = None, n_history: int | None = None) -> float:
        """Spreads a result must clear when n_compared results each get a chance to win.

        n_history is how many posts the spread was estimated from. A spread measured on few
        posts is itself uncertain, so the margin widens (a Student-t correction).
        """
        if self.win_margin is not None and rate is None:
            return self.win_margin
        rate = self.false_winner_rate if rate is None else rate
        per_item = (1 - rate) ** (1 / max(n_compared, 1))
        z = statistics.NormalDist().inv_cdf(per_item)
        if n_history is None:
            return z
        # The robust spread (MAD) carries about 37% of the information of a standard deviation.
        df = max(SPREAD_DF_FACTOR * (n_history - 1), 3.0)
        return z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)

    @classmethod
    def from_overrides(cls, overrides: dict | None) -> Thresholds:
        return replace(cls(), **(overrides or {}))


# Set by simulation (see app.domain.backtest.simulate_false_winner_rate).
SPREAD_DF_FACTOR = 0.5

DEFAULT_THRESHOLDS = Thresholds()


def lead_value(
    metric: LeadMetric,
    *,
    reach: int | None,
    shares: int | None = None,
    saves: int | None = None,
    avg_watch_time_ms: int | None = None,
    duration_s: float | None = None,
) -> float | None:
    """Compute a lead metric as a rate. Returns None when the inputs are missing."""
    if metric is LeadMetric.WATCH_SHARE:
        if not avg_watch_time_ms or not duration_s:
            return None
        return min(avg_watch_time_ms / 1000.0 / duration_s, 1.0)
    if not reach:
        return None
    if metric is LeadMetric.SHARES_PER_REACH:
        return None if shares is None else shares / reach
    if metric is LeadMetric.SAVES_PER_REACH:
        return None if saves is None else saves / reach
    raise ValueError(metric)


def sampling_noise(rate: float, reach: int) -> float:
    """Standard error of a per-reach rate from counting alone (binomial).

    At 1% shares and 300 reach this is about 0.6 percentage points, as large as the rate
    itself, which is why small accounts need a noise floor on top of their usual spread.
    """
    if reach <= 0:
        return float("inf")
    p = min(max(rate, 0.0), 1.0)
    return (p * (1 - p) / reach) ** 0.5


def robust_spread(values: Sequence[float]) -> float:
    """Median absolute deviation scaled to match a standard deviation for normal data."""
    if len(values) < 2:
        return 0.0
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values)
    if mad == 0:
        # Fall back to the standard deviation when over half the values are identical.
        return statistics.pstdev(values)
    return 1.4826 * mad


def reroll_spread(groups: Sequence[Sequence[float]]) -> float | None:
    """Pooled spread within groups of near-identical posts: how far luck alone moves a result."""
    sq, n, k = 0.0, 0, 0
    for g in groups:
        if len(g) >= 2:
            m = statistics.mean(g)
            sq += sum((v - m) ** 2 for v in g)
            n += len(g)
            k += 1
    if n - k < 1:
        return None
    return (sq / (n - k)) ** 0.5


@dataclass(frozen=True)
class VariantResult:
    variant_id: str
    elements: dict[str, str]
    reach: int
    value: float | None


@dataclass
class Baseline:
    median: float | None
    spread: float
    n_history: int
    spread_source: str  # "history", "rerolls", "history+rerolls" or "this_test"


@dataclass
class ElementEffect:
    element_type: str
    level: str
    n: int
    mean: float
    others_mean: float
    effect_in_spreads: float


@dataclass
class VerdictResult:
    call: VerdictCall
    confidence: Confidence
    reason: str
    next_step: str
    winner_variant_id: str | None = None
    winning_elements: list[ElementEffect] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)

    def to_evidence(self) -> dict:
        return {
            "reason": self.reason,
            "next_step": self.next_step,
            "winner_variant_id": self.winner_variant_id,
            "winning_elements": [asdict(e) for e in self.winning_elements],
            **self.evidence,
        }


def build_baseline(
    history: Sequence[float],
    reroll_groups: Sequence[Sequence[float]] = (),
    t: Thresholds = DEFAULT_THRESHOLDS,
) -> Baseline:
    hist = [v for v in history if v is not None]
    rr = reroll_spread(reroll_groups)
    if len(hist) >= t.min_history_for_baseline:
        hs = robust_spread(hist)
        if rr is not None:
            return Baseline(statistics.median(hist), max(hs, rr), len(hist), "history+rerolls")
        return Baseline(statistics.median(hist), hs, len(hist), "history")
    med = statistics.median(hist) if hist else None
    if rr is not None:
        return Baseline(med, rr, len(hist), "rerolls")
    return Baseline(med, 0.0, len(hist), "this_test")


def element_effects(
    results: Sequence[VariantResult], spread: float, noise_rate: float | None = None
) -> list[ElementEffect]:
    """Compare variants that share an element level against those that do not.

    noise_rate, when given, is the typical rate used to put a counting-noise floor under
    the comparison (for metrics that are counts per reach).
    """
    out: list[ElementEffect] = []
    types = sorted({k for r in results for k in r.elements})
    for et in types:
        levels = sorted({r.elements.get(et) for r in results if r.elements.get(et) is not None})
        if len(levels) < 2:
            continue
        for level in levels:
            with_ = [r.value for r in results if r.elements.get(et) == level]
            without = [r.value for r in results if r.elements.get(et) != level]
            if not with_ or not without:
                continue
            m, o = statistics.mean(with_), statistics.mean(without)
            denom = spread * (1 / len(with_) + 1 / len(without)) ** 0.5
            if noise_rate is not None:
                r_with = sum(r.reach for r in results if r.elements.get(et) == level)
                r_without = sum(r.reach for r in results if r.elements.get(et) != level)
                if r_with and r_without:
                    p = min(max(noise_rate, 0.0), 1.0)
                    denom = max(denom, (p * (1 - p) * (1 / r_with + 1 / r_without)) ** 0.5)
            eff = (m - o) / denom if denom > 0 else 0.0
            out.append(ElementEffect(et, level, len(with_), m, o, eff))
    out.sort(key=lambda e: e.effect_in_spreads, reverse=True)
    return out


def decide(
    results: Sequence[VariantResult],
    baseline: Baseline,
    round_number: int = 1,
    t: Thresholds = DEFAULT_THRESHOLDS,
    count_metric: bool = True,
) -> VerdictResult:
    """Apply the decision rules to one test's readings (72-hour snapshots by default).

    count_metric is True for rates that are counts per reach (shares, saves). Their margin
    is measured against the larger of the creator's normal spread and the counting noise at
    that variant's reach, so a low-reach fluke cannot be called a winner.
    """
    eligible = [r for r in results if r.value is not None and r.reach >= t.min_reach]
    low_reach = [r.variant_id for r in results if r.value is None or r.reach < t.min_reach]
    base_evidence = {
        "n_variants": len(results),
        "n_read": len(eligible),
        "below_min_reach": low_reach,
        "min_reach": t.min_reach,
        "baseline": asdict(baseline),
        "round_number": round_number,
    }

    if len(eligible) < t.min_eligible_variants:
        return VerdictResult(
            VerdictCall.KEEP_TESTING,
            Confidence.LOW,
            reason=(f"Not enough data: only {len(eligible)} of {len(results)} variants reached {t.min_reach} people."),
            next_step="Let the posts run longer, or run the same variants again before changing anything.",
            evidence=base_evidence,
        )

    values = [r.value for r in eligible]
    test_median = statistics.median(values)
    spread = baseline.spread
    if spread <= 0:
        spread = robust_spread(values)
        baseline = Baseline(baseline.median, spread, baseline.n_history, "this_test")
    if spread <= 0:
        spread = 1e-9  # every value identical

    # The test median is itself noisy; a value's distance from it varies a little more than the value.
    median_factor = (1 + 1.5708 / len(eligible)) ** 0.5

    def denom(r: VariantResult) -> float:
        base = max(spread, sampling_noise(test_median, r.reach)) if count_metric else spread
        return base * median_factor

    scored = sorted(((r, (r.value - test_median) / denom(r)) for r in eligible), key=lambda x: x[1], reverse=True)
    effects = element_effects(eligible, spread, test_median if count_metric else None)
    best, best_margin = scored[0]
    n_spread = baseline.n_history if baseline.spread_source != "this_test" else len(eligible)
    # A test can produce a winner two ways (a stand-out variant or a stand-out element), so
    # both share one allowance of false winners.
    n_family = len(eligible) + len(effects)
    win_margin = effect_margin = t.margin(n_family, n_history=n_spread)
    best_effects = [e for e in effects if e.effect_in_spreads > effect_margin]
    evidence = {
        **base_evidence,
        "baseline": asdict(baseline),
        "test_median": test_median,
        "spread": spread,
        "win_margin": win_margin,
        "effect_margin": effect_margin,
        "false_winner_rate": t.false_winner_rate,
        "variants": [
            {"variant_id": r.variant_id, "value": r.value, "reach": r.reach, "margin": m, "noise": denom(r)}
            for r, m in scored
        ],
        "element_effects": [asdict(e) for e in effects],
    }

    if best_margin > win_margin or best_effects:
        if best_margin > win_margin:
            conf = _confidence(best_margin, n_family, best.reach, baseline, t, n_spread)
        else:
            conf = _confidence(best_effects[0].effect_in_spreads, n_family, best.reach, baseline, t, n_spread)
        return VerdictResult(
            VerdictCall.WINNER,
            conf,
            reason=(
                f"A clear winner: the best variant beat the test median by {best_margin:.1f}x the normal spread."
                if best_margin > win_margin
                else "No single variant stood out, but one element beat the rest by more than normal spread."
            ),
            next_step="Stretch the winner: vary it one element at a time.",
            winner_variant_id=best.variant_id if best_margin > win_margin else None,
            winning_elements=best_effects,
            evidence=evidence,
        )

    beats_baseline = baseline.median is not None and any(r.value > baseline.median + denom(r) for r in eligible)
    if round_number >= t.pivot_after_round and not beats_baseline:
        conf = Confidence.MEDIUM if baseline.n_history >= 10 else Confidence.LOW
        return VerdictResult(
            VerdictCall.PIVOT,
            conf,
            reason=(
                f"After {round_number} rounds every variant sits inside normal spread and none "
                "beats your usual results. The concept is the problem, not the hook."
            ),
            next_step="Retire this concept and test a different idea or audience.",
            evidence=evidence,
        )

    return VerdictResult(
        VerdictCall.KEEP_TESTING,
        Confidence.LOW if round_number == 1 else Confidence.MEDIUM,
        reason="The differences between variants sit inside normal spread.",
        next_step=(
            "Keep the concept and change the openers more sharply next round."
            if round_number < t.pivot_after_round
            else "One variant beat your usual results; run a tighter round around it."
        ),
        evidence=evidence,
    )


def _confidence(
    margin: float, n_compared: int, reach: int, baseline: Baseline, t: Thresholds, n_spread: int
) -> Confidence:
    solid_baseline = baseline.spread_source != "this_test"
    if margin >= t.margin(n_compared, t.high_conf_rate, n_spread) and reach >= 3 * t.min_reach and solid_baseline:
        return Confidence.HIGH
    if margin >= t.margin(n_compared, t.medium_conf_rate, n_spread) and solid_baseline:
        return Confidence.MEDIUM
    return Confidence.LOW


def fatigue(series: Sequence[float], spread: float, t: Thresholds = DEFAULT_THRESHOLDS) -> bool:
    """True when a stretched formula's last posts all sit well below its early results."""
    w = t.fatigue_window
    if len(series) < 2 * w:
        return False
    early = statistics.mean(series[:w])
    return all(v < early - spread for v in series[-w:])


def boost_candidates(
    posts: Sequence[tuple[str, float, int]], baseline: Baseline, k: int = 3, t: Thresholds = DEFAULT_THRESHOLDS
) -> list[dict]:
    """Rank (post_id, lead value, reach) by distance above baseline; recommendation only."""
    if baseline.median is None or baseline.spread <= 0:
        return []
    ranked = [
        {"post_id": pid, "value": v, "reach": reach, "z": (v - baseline.median) / baseline.spread}
        for pid, v, reach in posts
        if v is not None and reach >= t.min_reach
    ]
    ranked = [r for r in ranked if r["z"] > t.boost_margin]
    ranked.sort(key=lambda r: r["z"], reverse=True)
    return ranked[:k]
