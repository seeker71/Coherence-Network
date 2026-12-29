"""What changed: marks to compare, and a stream that tells when they change.

A bridge, named for retirement: the activity log lives in the memory of this process and the
task store is written by it, so the marks can only be read here. When the task, activity and
node routes are served by the Form-native host, this file and live_marks_service go with them.
"""

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from app.services import live_marks_service

router = APIRouter()

_TOPICS = Query(..., description="Topics separated by commas: " + ", ".join(live_marks_service.TOPICS))


def _topics(raw: str) -> list[str]:
    topics = list(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))
    unknown = [topic for topic in topics if topic not in live_marks_service.TOPICS]
    # A page from the next deploy may know a topic this server does not; it still gets the others.
    if len(unknown) == len(topics):
        raise HTTPException(status_code=422, detail=f"Known topics: {', '.join(live_marks_service.TOPICS)}")
    return [topic for topic in topics if topic not in unknown]


@router.get("/live/marks", summary="One mark per topic, different whenever the topic changed")
async def live_marks(topics: str = _TOPICS) -> JSONResponse:
    return JSONResponse(await live_marks_service.marks(_topics(topics)), headers={"Cache-Control": "no-store"})


@router.get(
    "/live",
    summary="Server-Sent Events: the marks now, and again each time one changes",
    responses={204: {"description": "Every stream is taken: ask /api/live/marks"}},
)
async def live_stream(topics: str = _TOPICS) -> Response:
    wanted = _topics(topics)
    try:
        events = live_marks_service.open_stream(wanted)
    except live_marks_service.TooManyStreams:
        # The answer that tells an EventSource not to come back; its page asks for the marks instead.
        return Response(status_code=204)
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        background=BackgroundTask(events.closed),
    )
