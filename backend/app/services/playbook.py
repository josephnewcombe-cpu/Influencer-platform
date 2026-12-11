"""The playbook: a living record of what works for one creator. It writes the next brief."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PlaybookEntry

ELEMENT_NAMES = {
    "hook": "Hook",
    "opener": "Opener",
    "ending": "Ending",
    "clip": "Take",
    "concept": "Concept",
    "style": "Text style",
    "font": "Font",
}


def _key(label: str) -> str:
    return " ".join(label.lower().split())[:300]


def record(
    session: Session,
    creator_id,
    element_type: str,
    label: str,
    outcome: str,
    finding: str,
    test_id,
    strength: float,
) -> PlaybookEntry:
    """Add a finding, or strengthen the existing entry when the same thing is found again."""
    key = _key(label)
    entry = session.scalar(
        select(PlaybookEntry).where(
            PlaybookEntry.creator_id == creator_id,
            PlaybookEntry.element_type == element_type,
            PlaybookEntry.key == key,
            PlaybookEntry.outcome == outcome,
        )
    )
    if entry is None:
        entry = PlaybookEntry(
            creator_id=creator_id,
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


def for_brief(session: Session, creator_id, limit: int = 10) -> list[str]:
    """Findings as short lines for the brief writer, strongest first."""
    rows = session.scalars(
        select(PlaybookEntry).where(PlaybookEntry.creator_id == creator_id).order_by(PlaybookEntry.strength.desc())
    )
    return [f"[{r.outcome}] {r.finding}" for r in rows][:limit]
