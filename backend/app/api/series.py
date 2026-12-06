"""HTTP API for series and for managing ideas: rename, move, archive, restore, delete, duplicate."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.routes import _owned, _row, current_creator
from app.db import get_session
from app.models import (
    AudienceHypothesis,
    Concept,
    Creator,
    Goal,
    Series,
    SeriesStatus,
    Test,
    TestStatus,
)
from app.services import coach, playbook
from app.services import series as svc

router = APIRouter()

# Stages that mean a round is out in the world or waiting on the creator to approve it.
TESTING = {"to_approve", "scheduled", "live", "paused", "checking"}
FINISHED = {"won", "retired"}


class SeriesIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    goal: Goal | None = None
    hypothesis_id: uuid.UUID | None = None
    audience: str | None = Field(default=None, max_length=500, description="A new audience to aim the series at")


class SeriesEditIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    goal: Goal | None = None
    hypothesis_id: uuid.UUID | None = None  # send null to test every audience
    status: SeriesStatus | None = None


class IdeaEditIn(BaseModel):
    idea: str | None = Field(default=None, max_length=500)
    series_id: uuid.UUID | None = None


class DuplicateIn(BaseModel):
    series_id: uuid.UUID | None = None


def _refuse(exc: svc.SeriesError):
    raise HTTPException(409, str(exc)) from exc


def _owned_series(session: Session, series_id: uuid.UUID, creator: Creator) -> Series:
    s = session.get(Series, series_id)
    if s is None or s.creator_id != creator.id:
        raise HTTPException(404, "Not found.")
    return s


def series_out(session: Session, s: Series) -> dict:
    audience = s.hypothesis_id and session.get(AudienceHypothesis, s.hypothesis_id)
    ideas = list(session.scalars(select(Concept).where(Concept.series_id == s.id, Concept.archived_at.is_(None))))
    live = session.scalar(
        select(func.count(func.distinct(Test.concept_id)))
        .join(Concept)
        .where(
            Concept.series_id == s.id,
            Concept.archived_at.is_(None),
            Test.status.in_([TestStatus.SCHEDULED, TestStatus.LIVE, TestStatus.PAUSED]),
        )
    )
    archived = session.scalar(
        select(func.count()).select_from(Concept).where(Concept.series_id == s.id, Concept.archived_at.is_not(None))
    )
    return {
        **_row(s, "id", "name", "goal", "mode", "status", "created_at"),
        "hypothesis_id": str(s.hypothesis_id) if s.hypothesis_id else None,
        "audience": audience.label if audience else None,
        "idea_count": len(ideas),
        "testing_count": live or 0,
        "won_count": sum(1 for c in ideas if c.status.value == "won"),
        "archived_count": archived or 0,
    }


def idea_out(session: Session, c: Concept) -> dict:
    return {
        **_row(c, "id", "idea", "status"),
        "series_id": str(c.series_id),
        "archived": c.archived_at is not None,
        **coach.concept_stage(session, c),
    }


# --- Series -----------------------------------------------------------------------------------


@router.get("/series")
def list_series(
    include_wrapped: bool = False,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    q = select(Series).where(Series.creator_id == creator.id).order_by(Series.created_at)
    if not include_wrapped:
        q = q.where(Series.status != SeriesStatus.WRAPPED)
    return [series_out(session, s) for s in session.scalars(q)]


@router.post("/series", status_code=201)
def create_series(body: SeriesIn, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    try:
        s = svc.create_series(session, creator, body.name, body.goal, body.hypothesis_id, body.audience)
    except svc.SeriesError as exc:
        _refuse(exc)
    session.commit()
    return series_out(session, s)


@router.get("/series/{series_id}")
def get_series(
    series_id: uuid.UUID,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    s = _owned_series(session, series_id, creator)
    ideas = session.scalars(select(Concept).where(Concept.series_id == s.id).order_by(Concept.created_at.desc()))
    learnings = [
        {
            **_row(p, "id", "element_type", "label", "outcome", "finding", "strength"),
            "tests": len(p.supporting_test_ids),
        }
        for p in playbook.for_series(session, s.id)
    ]
    own = {(p["element_type"], p["label"].lower(), p["outcome"]) for p in learnings}
    shared = [
        r
        for r in playbook.cross_series(session, creator.id)
        if (r["element_type"], r["label"].lower(), r["outcome"]) not in own
    ]
    return {
        **series_out(session, s),
        "ideas": [idea_out(session, c) for c in ideas],
        "learnings": learnings,
        "shared_learnings": shared,
    }


@router.patch("/series/{series_id}")
def edit_series(
    series_id: uuid.UUID,
    body: SeriesEditIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    s = _owned_series(session, series_id, creator)
    try:
        if body.name is not None:
            svc.rename_series(s, body.name)
        if body.goal is not None:
            s.goal = body.goal  # new rounds use it; rounds already set up keep their measure
        if "hypothesis_id" in body.model_fields_set:
            svc.set_audience(session, s, body.hypothesis_id)
        if body.status is not None:
            s.status = body.status
    except svc.SeriesError as exc:
        _refuse(exc)
    session.commit()
    return series_out(session, s)


@router.post("/me/start-again", status_code=204)
def start_again(creator: Creator = Depends(current_creator), session: Session = Depends(get_session)):
    """Wrap up every series and run setup again. Results and learnings are kept."""
    svc.start_again(session, creator)
    session.commit()
    return Response(status_code=204)


# --- Managing an idea ----------------------------------------------------------------------------


@router.patch("/concepts/{concept_id}")
def edit_idea(
    concept_id: uuid.UUID,
    body: IdeaEditIn,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    c = _owned(session, Concept, concept_id, creator)
    try:
        if body.idea is not None:
            svc.rename_idea(c, body.idea)
        if body.series_id is not None:
            svc.move_idea(session, c, _owned_series(session, body.series_id, creator))
    except svc.SeriesError as exc:
        _refuse(exc)
    session.commit()
    return idea_out(session, c)


@router.post("/concepts/{concept_id}/archive")
def archive_idea(
    concept_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    c = _owned(session, Concept, concept_id, creator)
    svc.archive_idea(c)
    session.commit()
    return idea_out(session, c)


@router.post("/concepts/{concept_id}/restore")
def restore_idea(
    concept_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    c = _owned(session, Concept, concept_id, creator)
    svc.restore_idea(c)
    session.commit()
    return idea_out(session, c)


@router.delete("/concepts/{concept_id}", status_code=204)
def delete_idea(
    concept_id: uuid.UUID, creator: Creator = Depends(current_creator), session: Session = Depends(get_session)
):
    c = _owned(session, Concept, concept_id, creator)
    try:
        svc.delete_idea(session, c)
    except svc.SeriesError as exc:
        _refuse(exc)
    session.commit()
    return Response(status_code=204)


@router.post("/concepts/{concept_id}/duplicate", status_code=201)
def duplicate_idea(
    concept_id: uuid.UUID,
    body: DuplicateIn | None = None,
    creator: Creator = Depends(current_creator),
    session: Session = Depends(get_session),
):
    c = _owned(session, Concept, concept_id, creator)
    target = _owned_series(session, body.series_id, creator) if body and body.series_id else None
    try:
        copy = svc.duplicate_idea(session, c, target)
    except svc.SeriesError as exc:
        _refuse(exc)
    session.commit()
    return idea_out(session, copy)
