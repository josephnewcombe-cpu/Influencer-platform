"""Back-test tools for tuning the verdict thresholds on real history.

replay_history walks a creator's posts in date order and scores each one against only what
came before it, as if it had just been posted. sweep runs the replay across a grid of
thresholds. simulate_false_winner_rate checks the rules against pure luck.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.domain import verdict as v
from app.models import VerdictCall


@dataclass(frozen=True)
class Point:
    post_id: str
    published_at: datetime
    value: float | None
    reach: int
    label: str = ""


def replay_history(
    points: Iterable[Point], t: v.Thresholds = v.DEFAULT_THRESHOLDS, count_metric: bool = True
) -> list[dict]:
    """Score each post against the posts before it. A stand-out clears the single-post margin."""
    ordered = sorted(points, key=lambda p: p.published_at)
    out, seen = [], []
    for p in ordered:
        row = {
            "post_id": p.post_id,
            "published_at": p.published_at.isoformat(),
            "label": p.label,
            "value": p.value,
            "reach": p.reach,
            "z": None,
            "read": False,
            "stand_out": False,
        }
        if p.value is not None and len(seen) >= t.min_history_for_baseline and p.reach >= t.min_reach:
            base = v.build_baseline(seen, t=t)
            denom = max(base.spread, v.sampling_noise(base.median, p.reach)) if count_metric else base.spread
            if denom > 0:
                row["z"] = (p.value - base.median) / denom
                row["read"] = True
                row["stand_out"] = row["z"] > t.margin(1, t.medium_conf_rate, len(seen))
        if p.value is not None:
            seen.append(p.value)
        out.append(row)
    return out


def sweep(
    points: Sequence[Point],
    min_reaches: Sequence[int] = (100, 200, 300, 500, 1000),
    rates: Sequence[float] = (0.20, 0.10, 0.05, 0.01),
    count_metric: bool = True,
) -> list[dict]:
    """How many posts are readable and how many stand out, per threshold setting.

    If the stand-out share is far above the rate asked for, the creator's results have heavier
    tails than the rules assume and the rate should be tightened.
    """
    rows = []
    for mr in min_reaches:
        for rate in rates:
            t = v.Thresholds(min_reach=mr, medium_conf_rate=rate)
            replay = replay_history(points, t, count_metric)
            read = [r for r in replay if r["read"]]
            flagged = [r for r in read if r["stand_out"]]
            rows.append(
                {
                    "min_reach": mr,
                    "target_rate": rate,
                    "posts": len(replay),
                    "read": len(read),
                    "stand_outs": len(flagged),
                    "stand_out_share": (len(flagged) / len(read)) if read else None,
                }
            )
    return rows


def simulate_false_winner_rate(
    n_variants: int = 6,
    reach: int = 1000,
    base_rate: float = 0.01,
    creator_sd: float = 0.002,
    n_history: int = 20,
    trials: int = 2000,
    t: v.Thresholds = v.DEFAULT_THRESHOLDS,
    seed: int = 0,
    lift: float = 1.0,
) -> dict:
    """Monte Carlo: tests where every variant shares one true rate (lift=1), or where one
    variant's true rate is multiplied by lift. Returns how often the rules call a winner."""
    rng = random.Random(seed)

    def draw(mult: float = 1.0) -> float:
        p = max(rng.gauss(base_rate, creator_sd), 0.0001) * mult
        return sum(rng.random() < p for _ in range(reach)) / reach

    winners = right = 0
    for _ in range(trials):
        history = [draw() for _ in range(n_history)]
        results = [
            v.VariantResult(f"v{i}", {"hook": f"h{i}"}, reach, draw(lift if i == 0 else 1.0)) for i in range(n_variants)
        ]
        res = v.decide(results, v.build_baseline(history, t=t), 1, t)
        if res.call is VerdictCall.WINNER:
            winners += 1
            right += res.winner_variant_id == "v0"
    return {
        "winner_rate": winners / trials,
        "correct_winner_rate": right / trials,
        "trials": trials,
        "median_history": statistics.median(history),
    }
