"""Runtime telemetry API routes."""

from __future__ import annotations

from fastapi import APIRouter, Body, Query, Request
from pydantic import BaseModel

from app.models.pagination import PaginatedResponse
from app.models.runtime import RuntimeEvent, RuntimeEventCreate
from app.services import runtime_event_store, runtime_service

router = APIRouter()


@router.post("/runtime/events", response_model=RuntimeEvent, status_code=201, summary="Create Runtime Event")
async def create_runtime_event(payload: RuntimeEventCreate) -> RuntimeEvent:
    return runtime_service.record_event(payload)


@router.get("/runtime/events", response_model=PaginatedResponse[RuntimeEvent], summary="List Runtime Events")
async def list_runtime_events(
    limit: int = Query(100, ge=1, le=2000),
    offset: int = Query(0, ge=0, description="Number of items to skip"),
    source: str | None = Query(default=None, max_length=64),
    force_refresh: bool = Query(False),
) -> PaginatedResponse[RuntimeEvent]:
    # Telemetry stream is high-volume and time-cursor would be cleaner long-term;
    # for now, fetch a window large enough to cover offset+limit and slice. The
    # underlying service caches the full window so subsequent pages reuse it.
    window = max(limit + offset, limit)
    full = runtime_service.cached_runtime_events(limit=window, source=source, force_refresh=force_refresh)
    page = full[offset : offset + limit]
    return PaginatedResponse(items=page, total=len(full), limit=limit, offset=offset)


@router.get("/runtime/change-token", summary="Runtime Change Token")
def runtime_change_token(force_refresh: bool = Query(False)) -> dict:
    return runtime_service.live_change_token(force_refresh=force_refresh)


@router.get("/runtime/endpoints/summary", summary="Runtime Summary By Endpoint")
async def runtime_summary_by_endpoint(
    seconds: int = Query(3600, ge=60, le=2592000),
    limit: int = Query(200, ge=1, le=2000),
    source: str | None = Query(default=None, max_length=64),
) -> dict:
    rows = runtime_service.summarize_by_endpoint(seconds=seconds, summary_limit=limit, source=source)
    return {
        "window_seconds": runtime_event_store.kept_seconds(seconds),
        "source": source,
        "endpoints": [row.model_dump(mode="json") for row in rows],
    }
