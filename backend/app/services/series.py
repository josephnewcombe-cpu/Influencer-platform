"""Series and the life of an idea inside one: create, rename, move, archive, delete, duplicate.

A series is one audience and one goal on the creator's account. Ideas belong to exactly one
series, and an idea's results stay with the series it was tested in, so an idea can only move
or be deleted before any of its rounds has been scheduled.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import (
    AudienceHypothesis,
    Brief,
    Concept,
    ConceptStatus,
    Creator,
    Goal,
    HypothesisSource,
    Mode,
    Series,
    SeriesStatus,
    Slot,
    Test,
    TestStatus,
)

NAME_MAX = 120


class SeriesError(Exception):
    """A change the creator asked for that the rules don't allow; the message says why."""


def _name(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= NAME_MAX else text[: NAME_MAX - 1].rstrip() + "…"


def next_default_name(session: Session, creator_id) -> str:
    count = session.scalar(select(func.count()).select_from(Series).where(Series.creator_id == creator_id))
    return "My first series" if not count else f"Series {count + 1}"


def create_series(
    session: Session,
    creator: Creator,
    name: str | None = None,
    goal: Goal | None = None,
    hypothesis_id=None,
    audience: str | None = None,
) -> Series:
    """A new series. ``audience`` adds a new audience hypothesis and aims the series at it;
    with neither that nor ``hypothesis_id`` the series tests every audience the creator holds."""
    if audience and audience.strip():
        h = AudienceHypothesis(creator_id=creator.id, label=audience.strip(), source=HypothesisSource.ONBOARDING)
        session.add(h)
        session.flush()
        hypothesis_id = h.id
    elif hypothesis_id is not None:
        h = session.get(AudienceHypothesis, hypothesis_id)
        if h is None or h.creator_id != creator.id:
            raise SeriesError("That audience isn't one of yours.")
    else:
        h = None
    series = Series(
        creator_id=creator.id,
        name=_name(name)
        if name and name.strip()
        else (_name(h.label) if h else next_default_name(session, creator.id)),
        goal=goal or creator.goal,
        hypothesis_id=hypothesis_id,
        mode=Mode.EXPLORE,
        status=SeriesStatus.ACTIVE,
    )
    session.add(series)
    session.flush()
    return series


def rename_series(series: Series, name: str) -> None:
    if not name.strip():
        raise SeriesError("Give the series a name.")
    series.name = _name(name)


def set_audience(session: Session, series: Series, hypothesis_id) -> None:
    if hypothesis_id is not None:
        h = session.get(AudienceHypothesis, hypothesis_id)
        if h is None or h.creator_id != series.creator_id:
            raise SeriesError("That audience isn't one of yours.")
    series.hypothesis_id = hypothesis_id


def active_series(session: Session, creator_id) -> list[Series]:
    return list(
        session.scalars(
            select(Series)
            .where(Series.creator_id == creator_id, Series.status != SeriesStatus.WRAPPED)
            .order_by(Series.created_at)
        )
    )


def start_again(session: Session, creator: Creator) -> int:
    """Wrap up every series and clear the onboarding answers, so setup runs from the top.
    Ideas, results and learnings are kept; nothing already scheduled is cancelled."""
    wrapped = 0
    for s in active_series(session, creator.id):
        s.status = SeriesStatus.WRAPPED
        wrapped += 1
    creator.onboarding = {}
    session.flush()
    return wrapped


# --- Ideas ---------------------------------------------------------------------------------------


def has_started(session: Session, concept: Concept) -> bool:
    """True once any round of the idea has been scheduled; from then on it has results."""
    return (
        session.scalar(
            select(Test.id).where(Test.concept_id == concept.id, Test.status != TestStatus.BUILDING).limit(1)
        )
        is not None
    )


def series_for_new_idea(session: Session, creator: Creator, series_id) -> Series:
    from app.models import default_series  # noqa: PLC0415

    if series_id is None:
        return default_series(session, creator.id)
    series = session.get(Series, series_id)
    if series is None or series.creator_id != creator.id:
        raise SeriesError("That series isn't one of yours.")
    if series.status is SeriesStatus.WRAPPED:
        raise SeriesError(f"'{series.name}' is wrapped up. Reopen it to add ideas.")
    return series


def rename_idea(concept: Concept, idea: str) -> None:
    if len(idea.strip()) < 2:
        raise SeriesError("Give the idea a name of at least two letters.")
    concept.idea = " ".join(idea.split())


def move_idea(session: Session, concept: Concept, series: Series) -> None:
    if series.id == concept.series_id:
        return
    if series.creator_id != concept.creator_id:
        raise SeriesError("That series isn't one of yours.")
    if series.status is SeriesStatus.WRAPPED:
        raise SeriesError(f"'{series.name}' is wrapped up. Reopen it to move ideas into it.")
    if has_started(session, concept):
        raise SeriesError(
            "This idea has already been tested, so its results belong to its series. "
            "Duplicate it into the other series instead."
        )
    old = concept.series
    # An idea aimed at its old series' audience takes the new series' audience.
    if concept.hypothesis_id is None or (old is not None and concept.hypothesis_id == old.hypothesis_id):
        concept.hypothesis_id = series.hypothesis_id
    concept.series = series
    session.flush()


def archive_idea(concept: Concept) -> None:
    concept.archived_at = concept.archived_at or datetime.now(UTC)


def restore_idea(concept: Concept) -> None:
    concept.archived_at = None


def delete_idea(session: Session, concept: Concept) -> None:
    if has_started(session, concept):
        raise SeriesError(
            "This idea has already been tested. Archive it instead, so its results stay in your learnings."
        )
    # The database cascades to the idea's briefs, slots, clips and unscheduled rounds.
    # Clip files stay in storage for now; the storage interface has no delete yet.
    session.execute(delete(Concept).where(Concept.id == concept.id))
    session.expunge(concept)


def duplicate_idea(session: Session, concept: Concept, series: Series | None = None) -> Concept:
    """A fresh draft of the same idea, with its latest shot list but none of its clips or results."""
    target = series or concept.series
    if target.status is SeriesStatus.WRAPPED:
        raise SeriesError(f"'{target.name}' is wrapped up. Reopen it to add ideas.")
    hypothesis_id = concept.hypothesis_id
    if target.id != concept.series_id and concept.hypothesis_id == concept.series.hypothesis_id:
        hypothesis_id = target.hypothesis_id
    copy = Concept(
        creator_id=concept.creator_id,
        series_id=target.id,
        idea=_copy_name(concept.idea),
        hypothesis_id=hypothesis_id,
        status=ConceptStatus.ACTIVE,
    )
    session.add(copy)
    session.flush()
    brief = session.scalar(select(Brief).where(Brief.concept_id == concept.id).order_by(Brief.created_at.desc()))
    if brief is not None:
        # A new idea explores; it hasn't won anything yet.
        new = Brief(concept_id=copy.id, format=brief.format, mode=Mode.EXPLORE, hooks=list(brief.hooks or []))
        session.add(new)
        session.flush()
        for s in brief.slots:
            session.add(Slot(brief_id=new.id, kind=s.kind, position=s.position, instruction=s.instruction))
        session.flush()
    return copy


def _copy_name(idea: str) -> str:
    return idea if idea.endswith(" (copy)") else f"{idea} (copy)"
