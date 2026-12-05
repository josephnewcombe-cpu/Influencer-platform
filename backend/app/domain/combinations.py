"""Choose which variant combinations to build from one shoot.

The picker selects n combinations (6 to 12 by default) from the full grid of element levels
so that every level of every element appears about equally often, and pairs of levels are
spread evenly too. That balance is what lets the verdict engine separate the effect of each
opener, ending or hook from the others.
"""

from __future__ import annotations

import itertools
import random
from collections import Counter
from collections.abc import Mapping, Sequence

MIN_VARIANTS = 6
MAX_VARIANTS = 12


def pick_combinations(
    factors: Mapping[str, Sequence[str]],
    n: int,
    seed: int | None = None,
) -> list[dict[str, str]]:
    if not factors:
        raise ValueError("need at least one factor")
    for name, levels in factors.items():
        if len(levels) == 0:
            raise ValueError(f"factor {name} has no levels")
        if len(set(levels)) != len(levels):
            raise ValueError(f"factor {name} has duplicate levels")

    names = list(factors)
    grid = [dict(zip(names, combo, strict=True)) for combo in itertools.product(*factors.values())]
    if n > len(grid):
        raise ValueError(f"asked for {n} variants but only {len(grid)} distinct combinations exist")

    rng = random.Random(seed)
    rng.shuffle(grid)

    level_counts: dict[str, Counter] = {f: Counter() for f in names}
    pair_counts: Counter = Counter()
    chosen: list[dict[str, str]] = []
    remaining = list(grid)

    def cost(combo: dict[str, str]) -> tuple[int, int]:
        single = sum(level_counts[f][combo[f]] for f in names)
        pairs = sum(pair_counts[(a, combo[a], b, combo[b])] for a, b in itertools.combinations(names, 2))
        return (single, pairs)

    for _ in range(n):
        best = min(remaining, key=cost)  # first minimum; grid was shuffled for tie-breaks
        remaining.remove(best)
        chosen.append(best)
        for f in names:
            level_counts[f][best[f]] += 1
        for a, b in itertools.combinations(names, 2):
            pair_counts[(a, best[a], b, best[b])] += 1

    return chosen


def level_balance(combos: Sequence[Mapping[str, str]]) -> dict[str, dict[str, int]]:
    """How many times each level appears. Useful for tests and for the approval screen."""
    out: dict[str, Counter] = {}
    for combo in combos:
        for f, level in combo.items():
            out.setdefault(f, Counter())[level] += 1
    return {f: dict(c) for f, c in out.items()}
