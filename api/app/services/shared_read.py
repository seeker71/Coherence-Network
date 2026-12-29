"""One read for everyone who asks the same at the same time.

A live mark tells every open page of a change at once, so they all ask the same question together.
Whoever asks while the answer is being read waits for the next reading, and shares it with all
others who do. However many ask, two readings serve them, and nobody is given an answer that was
begun before they asked: what a caller wrote just before is always in it.

The answer carries the live mark it stands for, so a page need not load again to be sure of it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Hashable
from typing import Any

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response

from app.services import live_marks_service

MARK_HEADER = "X-Live-Mark"
# A reading that hangs keeps its own callers waiting, but not those who come after it.
WAIT_FOR_READING_SECONDS = 10.0

_Answer = tuple[bytes, dict[str, str]]

_reading: dict[Hashable, asyncio.Task[_Answer]] = {}
_next: dict[Hashable, asyncio.Task[_Answer]] = {}


async def shared_json(topic: str, question: Hashable, read: Callable[[], Any]) -> Response:
    """What `read` answers of a live topic, as JSON. It runs in a thread; `question` names it with all it depends on."""
    key = (asyncio.get_running_loop(), question)
    # A reading in _next has not begun, one in _reading may be past what the caller wants to see.
    answer = _next.get(key)
    if answer is None:
        before = _reading.get(key)
        answer = asyncio.create_task(_read(key, topic, read, before))
        (_reading if before is None else _next)[key] = answer
    # A caller that leaves does not take the answer from the others.
    body, headers = await asyncio.shield(answer)
    return Response(body, media_type="application/json", headers=headers)


async def _read(key: Hashable, topic: str, read: Callable[[], Any], before: asyncio.Task[_Answer] | None) -> _Answer:
    if before is not None:
        await asyncio.wait({before}, timeout=WAIT_FOR_READING_SECONDS)
        _reading[key] = _next.pop(key)
    mine = _reading[key]
    try:
        # The mark first: a change after it is told by the next mark, whether or not it is in the answer.
        mark = (await live_marks_service.marks([topic])).get(topic)
        body = await asyncio.to_thread(lambda: JSONResponse(jsonable_encoder(read())).body)
        return body, {MARK_HEADER: mark} if mark else {}
    finally:
        if _reading.get(key) is mine:
            del _reading[key]
