"""The playbook: a living record of what works. Each series keeps its own, and it writes the
next brief in that series. A finding that holds in two or more series is the creator's own
pattern, and is offered to every series as a starting point."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PlaybookEntry

ELEMENT_NAMES = {"hook": "Hook", "opener": "Opener", "ending": "Ending", "clip": "Take", "concept": "Concept"}

# How many series must agree before a finding counts as the creator's own pattern.
CROSS_SERIES_MIN = 2


def _key(label: str) -> str:
    return " ".join(label.lower().split())[:300]


def record(
    session: Session,
    creator_id,
    series_id,
    element_type: str,
    label: str,
    outcome: str,
    finding: str,
    test_id,
    strength: float,
) -> PlaybookEntry:
    """Add a finding to a series, or strengthen the existing entry when the same thing is found again."""
    key = _key(label)
    entry = session.scalar(
        select(PlaybookEntry).where(
            PlaybookEntry.creator_id == creator_id,
            PlaybookEntry.series_id == series_id,
            PlaybookEntry.element_type == element_type,
            PlaybookEntry.key == key,
            PlaybookEntry.outcome == outcome,
        )
    )
    if entry is None:
        entry = PlaybookEntry(
            creator_id=creator_id,
            series_id=series_id,
            element_type=element_type,
            key=key,
            label=label,
            outcome=outcome,
            finding=finding,
            supporting_test_ids=[],
            strength=0.0,
        )
        session.add(entry)
    tests = list(entry.supporting_test_ids or [])
    if str(test_id) not in tests:
        tests.append(str(test_id))
        # Repeat findings add up, with less weight each time.
        entry.strength = float(entry.strength or 0.0) + strength / len(tests)
    entry.supporting_test_ids = tests
    entry.finding = finding
    session.flush()
    return entry


def for_series(session: Session, series_id) -> list[PlaybookEntry]:
    """A series' own learnings, strongest first."""
    return list(
        session.scalars(
            select(PlaybookEntry).where(PlaybookEntry.series_id == series_id).order_by(PlaybookEntry.strength.desc())
        )
    )


def cross_series(session: Session, creator_id) -> list[dict]:
    """Findings that held in at least two of the creator's series, strongest first."""
    groups: dict[tuple, list[PlaybookEntry]] = {}
    for e in session.scalars(select(PlaybookEntry).where(PlaybookEntry.creator_id == creator_id)):
        groups.setdefault((e.element_type, e.key, e.outcome), []).append(e)
    out = []
    for (element_type, _, outcome), entries in groups.items():
        series = {e.series_id for e in entries}
        if len(series) < CROSS_SERIES_MIN:
            continue
        best = max(entries, key=lambda e: e.strength)
        out.append(
            {
                "element_type": element_type,
                "label": best.label,
                "outcome": outcome,
                "finding": best.finding,
                "series_count": len(series),
                "strength": sum(e.strength for e in entries),
            }
        )
    out.sort(key=lambda r: r["strength"], reverse=True)
    return out


def for_brief(session: Session, creator_id, series_id, limit: int = 10) -> list[str]:
    """Findings as short lines for the brief writer: the series' own first, then the creator's
    cross-series patterns that the series has not found for itself."""
    own = for_series(session, series_id)
    lines = [f"[{r.outcome}] {r.finding}" for r in own]
    have = {(r.element_type, r.key, r.outcome) for r in own}
    for r in cross_series(session, creator_id):
        if (r["element_type"], _key(r["label"]), r["outcome"]) not in have:
            lines.append(f"[{r['outcome']}, in {r['series_count']} series] {r['finding']}")
    return lines[:limit]
