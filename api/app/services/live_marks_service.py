"""Live marks: one short text per topic that is different whenever the topic changed.

A page keeps the mark it last loaded for and loads again only when it reads a
different one. Any number of readers share one look at the data per interval.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections.abc import AsyncIterator, Callable, Sequence

from app.services import agent_service_store, agent_task_store_service, federation_service, task_activity_service

logger = logging.getLogger(__name__)

LOOK_EVERY_SECONDS = 2.0
# Sent when nothing changed, so that no proxy on the way takes the stream for dead.
HEARTBEAT_SECONDS = 20.0
# A reader that vanished without a word is let go at the latest after this; one that is there reconnects.
STREAM_SECONDS = 900.0
# An open stream holds one of the 64 requests the edge lets through at once.
# Whoever comes later is told so and asks for the marks instead.
MAX_STREAMS = 24


def _tasks_mark() -> str:
    if not agent_task_store_service.enabled():
        tasks = list(agent_service_store._store.values())
        return f"{len(tasks)}@{max((str(t.get('updated_at') or t.get('created_at')) for t in tasks), default='')}"
    at = agent_task_store_service.checkpoint()
    return f"{at['count']}@{at['max_updated_at']}"


TOPICS: dict[str, Callable[[], str]] = {
    "tasks": _tasks_mark,
    "activity": task_activity_service.mark,
    "nodes": federation_service.nodes_mark,
}

_LOCK = threading.Lock()
_marks: dict[str, str] = {}
_looked_at = float("-inf")
_open_streams = 0


class TooManyStreams(Exception):
    """Every place for a stream is taken."""


def _look() -> dict[str, str]:
    """The marks, at most one interval old. While one caller looks, the others keep the last ones."""
    global _marks, _looked_at
    if not _LOCK.acquire(blocking=not _marks):
        return _marks
    try:
        if time.monotonic() - _looked_at >= LOOK_EVERY_SECONDS:
            fresh = dict(_marks)
            for topic, read in TOPICS.items():
                try:
                    fresh[topic] = read()
                except Exception:
                    # An unreadable topic keeps its last mark: a page must not load again because of it.
                    logger.warning("live mark of %s could not be read", topic, exc_info=True)
            _marks, _looked_at = fresh, time.monotonic()
        return _marks
    finally:
        _LOCK.release()


async def marks(topics: Sequence[str]) -> dict[str, str]:
    known = _marks
    if not known or time.monotonic() - _looked_at >= LOOK_EVERY_SECONDS:
        known = await asyncio.to_thread(_look)
    return {topic: known[topic] for topic in topics if topic in known}


def open_stream(topics: Sequence[str]) -> _Stream:
    """Server-sent events: the marks at once, then again each time one of them changed."""
    global _open_streams
    if _open_streams >= MAX_STREAMS:
        raise TooManyStreams
    _open_streams += 1
    return _Stream(topics)


class _Stream:
    """Gives its place back when closed, also when it was never read from."""

    def __init__(self, topics: Sequence[str]) -> None:
        self._events = _events(topics)
        self._holds_place = True

    def __aiter__(self) -> _Stream:
        return self

    async def __anext__(self) -> str:
        try:
            return await self._events.__anext__()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        global _open_streams
        if self._holds_place:
            self._holds_place = False
            _open_streams -= 1

    async def closed(self) -> None:
        self.close()

    __del__ = close


async def _events(topics: Sequence[str]) -> AsyncIterator[str]:
    yield "retry: 5000\n\n"
    sent: dict[str, str] | None = None
    ends = time.monotonic() + STREAM_SECONDS
    spoke = time.monotonic()
    while time.monotonic() < ends:
        now = await marks(topics)
        if now != sent:
            yield f"data: {json.dumps(now)}\n\n"
            sent, spoke = now, time.monotonic()
        elif time.monotonic() - spoke >= HEARTBEAT_SECONDS:
            # An event, not a comment: a page that no longer hears it knows that its stream is dead.
            yield "event: here\ndata:\n\n"
            spoke = time.monotonic()
        await asyncio.sleep(LOOK_EVERY_SECONDS)
