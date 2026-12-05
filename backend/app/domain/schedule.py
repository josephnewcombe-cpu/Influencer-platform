"""Publishing schedule for a test.

Variants publish at similar times of day across several days, in random order, so that
timing does not masquerade as a creative effect. Containers are created just before each
slot (they expire after 24 hours), so this module only plans times.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def plan_schedule(
    variant_ids: Sequence[str],
    start: date,
    publish_time: time,
    tz: str,
    per_day: int = 2,
    spacing_minutes: int = 90,
    jitter_minutes: int = 10,
    seed: int | None = None,
) -> list[tuple[str, datetime]]:
    """Return (variant_id, aware UTC datetime) pairs in publish order."""
    if per_day < 1:
        raise ValueError("per_day must be at least 1")
    rng = random.Random(seed)
    order = list(variant_ids)
    rng.shuffle(order)
    zone = ZoneInfo(tz)
    utc = ZoneInfo("UTC")

    out = []
    for i, vid in enumerate(order):
        day = start + timedelta(days=i // per_day)
        slot_in_day = i % per_day
        local = datetime.combine(day, publish_time, tzinfo=zone) + timedelta(
            minutes=slot_in_day * spacing_minutes + rng.randint(-jitter_minutes, jitter_minutes)
        )
        out.append((vid, local.astimezone(utc)))
    return out
