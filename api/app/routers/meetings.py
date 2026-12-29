"""Meeting endpoint — the felt state of a viewer meeting an entity.

Each screen in the app is a meeting between a reader and a thing. The
screen should show the vitality of both sides and how they resonate,
so the viewer experiences the encounter as a shared organism, not a
broadcast.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.services import anonymous_meeting_trace_service, meeting_service, reaction_service
from app.services.localized_errors import caller_lang, localize

router = APIRouter()


class AnonymousMeetingTraceIn(BaseModel):
    visitor_key: str = Field(min_length=4, max_length=128)
    session_key: str = Field(min_length=4, max_length=128)
    surface: str = Field(min_length=1, max_length=300)
    duration_ms: int = Field(default=0, ge=0, le=86_400_000)
    referrer_domain: str | None = Field(default=None, max_length=300)
    started_at: str | None = None
    ended_at: str | None = None
    contributor_id: str | None = Field(default=None, max_length=200)


@router.get(
    "/meeting/{entity_type}/{entity_id}",
    summary="Felt state of a viewer meeting an entity — for full-screen immersion",
)
async def sense_meeting(
    entity_type: str,
    entity_id: str,
    request: Request,
    contributor_id: str | None = Query(None, description="Optional viewer contributor id"),
) -> dict:
    if entity_type not in reaction_service.SUPPORTED_ENTITY_TYPES:
        raise HTTPException(
            status_code=400,
            detail=localize(
                "unsupported_entity_type",
                caller_lang(request),
                entity_type=entity_type,
            ),
        )
    return meeting_service.sense_meeting(
        entity_type=entity_type,
        entity_id=entity_id,
        contributor_id=contributor_id,
    )


@router.post(
    "/meetings/anonymous-traces",
    status_code=201,
    summary="Record a privacy-light anonymous meeting trace",
)
def record_anonymous_meeting_trace(body: AnonymousMeetingTraceIn) -> dict:
    try:
        return anonymous_meeting_trace_service.record_anonymous_meeting_trace(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/meetings/anonymous-traces",
    summary="List recent privacy-light anonymous meeting traces",
)
def list_anonymous_meeting_traces(
    source_point_id: str | None = Query(default=None, min_length=6, max_length=40),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    return anonymous_meeting_trace_service.list_anonymous_meeting_traces(
        source_point_id=source_point_id,
        limit=limit,
    )
