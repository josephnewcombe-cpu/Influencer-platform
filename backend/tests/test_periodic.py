"""Daily and weekly jobs on the hosted worker: queued on the first tick at or after their time."""

from datetime import UTC, datetime

from app.worker.http import due_once


def _names(at):
    # The several-times-a-day refreshes are covered in test_refresh.
    out = ((t.name.rsplit(".", 1)[-1], p) for t, p in due_once(at.timestamp()))
    return sorted(x for x in out if not x[0].startswith("refresh_"))


def test_daily_and_weekly_jobs_are_due_from_their_time_not_only_in_that_minute():
    monday = datetime(2026, 12, 7, 4, 59, tzinfo=UTC)
    assert _names(monday) == []
    assert _names(monday.replace(hour=5, minute=0)) == [("daily_today", "2026-12-07")]
    # A tick that lands late still counts.
    assert _names(monday.replace(hour=9, minute=13)) == [("daily_today", "2026-12-07"), ("weekly_ideas", "2026-W50")]
    # Later in the week the weekly job is still due for the same week, so a missed Monday catches up.
    assert ("weekly_ideas", "2026-W50") in _names(datetime(2026, 12, 9, 1, 0, tzinfo=UTC))
