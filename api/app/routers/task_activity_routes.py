"""Task activity endpoints — live task visibility and SSE streaming."""

import asyncio
import json
import logging

from fastapi import APIRouter, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from app.services.shared_read import shared_json
from app.services.task_activity_service import (
    get_active_tasks,
    get_activity_page,
    get_task_stream,
    log_activity,
    with_ideas,
)

logger = logging.getLogger(__name__)

router = APIRouter()


class ActivityEvent(BaseModel):
    node_id: str = ""
    node_name: str = ""
    provider: str = ""
    event_type: str
    data: dict = {}


@router.get("/tasks/activity", response_model=dict, summary="Recent activity across all tasks")
async def recent_activity(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, description="Number of items to skip"),
    task_id: str | None = Query(None),
    node_id: str | None = Query(None),
    heartbeats: bool = Query(True, description="false: without the events that only say a worker is still at it"),
) -> Response:
    """Recent activity across all tasks."""

    def read() -> dict:
        items, total = get_activity_page(
            limit=limit, offset=offset, task_id=task_id, node_id=node_id, heartbeats=heartbeats
        )
        return {"items": with_ideas(items), "total": total, "limit": limit, "offset": offset}

    return await shared_json("activity", ("activity", limit, offset, task_id, node_id, heartbeats), read)


@router.get("/tasks/active", response_model=list[dict], summary="Currently executing tasks across all nodes")
async def active_tasks() -> Response:
    """Currently executing tasks across all nodes."""
    return await shared_json("activity", "active tasks", get_active_tasks)


@router.get("/tasks/{task_id}/stream", summary="All events for one task")
async def task_stream(task_id: str) -> list[dict]:
    """All events for one task."""
    return get_task_stream(task_id)


@router.post("/tasks/{task_id}/activity", status_code=201, summary="Log an activity event (from runners)")
async def post_activity(task_id: str, body: ActivityEvent) -> dict:
    """Log an activity event (from runners)."""
    event = log_activity(
        task_id=task_id,
        event_type=body.event_type,
        data={
            "node_id": body.node_id,
            "node_name": body.node_name,
            "provider": body.provider,
            **body.data,
        },
    )
    return event


@router.get("/tasks/{task_id}/events", summary="Server-Sent Events stream for live task updates")
async def task_events_sse(task_id: str):
    """Server-Sent Events stream for live task updates."""

    async def event_generator():
        last_id = None
        while True:
            events = get_task_stream(task_id)
            # Older events leave the log, so a place in the list does not stay the same one.
            sent = next((i + 1 for i, e in enumerate(events) if e["id"] == last_id), 0)
            for event in events[sent:]:
                yield f"data: {json.dumps(event)}\n\n"
            last_id = events[-1]["id"] if events else last_id

            # Check if task is done
            if any(
                e["event_type"] in ("completed", "failed", "timeout") for e in events
            ):
                yield f"data: {json.dumps({'event_type': 'end'})}\n\n"
                break

            await asyncio.sleep(2)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
