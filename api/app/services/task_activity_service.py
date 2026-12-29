"""Task activity log — in-memory ring buffer for live task visibility.

Tracks what nodes are executing, provides event streams per task,
and supports SSE-based live updates.
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

_MAX_ACTIVITY = 1000
_LOCK = threading.Lock()
_ACTIVITY_LOG: list[dict[str, Any]] = []
_TASK_STREAMS: dict[str, list[dict[str, Any]]] = {}
_ACTIVE_TASKS: dict[str, dict[str, Any]] = {}  # task_id -> latest executing event
_STARTED: dict[str, str] = {}  # task_id -> when this attempt was first heard of, while it is active

_STARTS = ("claimed", "executing")
_GOES_ON = ("progress", "heartbeat")
_ENDS = ("completed", "failed", "timeout")


def mark() -> str:
    """Different whenever something happened or the set of tasks still executing changed, also across a restart.

    A worker that says it is still at it is no news.
    """
    with _LOCK:
        last = next((e["id"] for e in reversed(_ACTIVITY_LOG) if e["event_type"] != "heartbeat"), "")
        now = datetime.now(timezone.utc)
        executing = sum(not _is_stale(event, now) for event in _ACTIVE_TASKS.values())
    return f"{last}+{executing}"


def log_activity(task_id: str, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
    """Record a task activity event.

    event_types: "claimed", "executing", "progress", "heartbeat", "output", "completed", "failed", "timeout"
    """
    event: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "task_id": task_id,
        "node_id": data.get("node_id", ""),
        "node_name": data.get("node_name", ""),
        "provider": data.get("provider", ""),
        "event_type": event_type,
        "data": {k: v for k, v in data.items() if k not in ("node_id", "node_name", "provider")},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    with _LOCK:
        _follow(event)
        _ACTIVITY_LOG.append(event)
        # A stream holds the events of the log that are of one task, and goes with them.
        _TASK_STREAMS.setdefault(task_id, []).append(event)
        if len(_ACTIVITY_LOG) > _MAX_ACTIVITY:
            for dropped in _ACTIVITY_LOG[:-_MAX_ACTIVITY]:
                stream = _TASK_STREAMS[dropped["task_id"]]
                stream.remove(dropped)
                if not stream:
                    del _TASK_STREAMS[dropped["task_id"]]
            _ACTIVITY_LOG[:] = _ACTIVITY_LOG[-_MAX_ACTIVITY:]

    return event


def _follow(event: dict[str, Any]) -> None:
    """Keep which tasks are being worked on, and since when. Called with the lock, before the event is in the log."""
    task_id, what = event["task_id"], event["event_type"]
    known = _ACTIVE_TASKS.get(task_id)
    if known and what in _STARTS and (what == "claimed" or _is_stale(known, datetime.now(timezone.utc))):
        # Another attempt: the one before was left without a word.
        del _ACTIVE_TASKS[task_id], _STARTED[task_id]
        known = None
    # A worker's last words of being at it may arrive after its "completed"; they do not start the task again.
    turns = (e["event_type"] for e in reversed(_TASK_STREAMS.get(task_id, ())) if e["event_type"] in _STARTS + _ENDS)
    ended = not known and next(turns, None) in _ENDS
    if what in _STARTS or (what in _GOES_ON and not ended):
        before = known or {"node_id": "", "node_name": "", "provider": "", "data": {}}
        _ACTIVE_TASKS[task_id] = {
            **event,
            **{who: event[who] or before[who] for who in ("node_id", "node_name", "provider")},
            "data": {**before["data"], **event["data"]},
        }
        _STARTED.setdefault(task_id, event["timestamp"])
    elif what in _ENDS and known:
        del _ACTIVE_TASKS[task_id]
        took = datetime.fromisoformat(event["timestamp"]) - datetime.fromisoformat(_STARTED.pop(task_id))
        event["data"].setdefault("duration_s", round(took.total_seconds(), 1))


def last_heard() -> dict[str, str]:
    """When a worker of each node last reported on a task, by node id."""
    with _LOCK:
        return {event["node_id"]: event["timestamp"] for event in _ACTIVITY_LOG if event["node_id"]}


def get_activity(
    limit: int = 50,
    task_id: str | None = None,
    node_id: str | None = None,
) -> list[dict[str, Any]]:
    """Get recent activity, optionally filtered."""
    items, _total = get_activity_page(limit=limit, offset=0, task_id=task_id, node_id=node_id)
    return items


def get_activity_page(
    limit: int = 50,
    offset: int = 0,
    task_id: str | None = None,
    node_id: str | None = None,
    heartbeats: bool = True,
) -> tuple[list[dict[str, Any]], int]:
    """Page of recent activity (most-recent first) plus the filtered total."""
    with _LOCK:
        items = list(_ACTIVITY_LOG)

    if not heartbeats:
        items = [e for e in items if e["event_type"] != "heartbeat"]
    if task_id:
        items = [e for e in items if e["task_id"] == task_id]
    if node_id:
        items = [e for e in items if e["node_id"] == node_id]

    most_recent_first = list(reversed(items))
    total = len(most_recent_first)
    start = max(0, int(offset))
    end = start + max(1, int(limit))
    return most_recent_first[start:end], total


def get_task_stream(task_id: str) -> list[dict[str, Any]]:
    """Get all events for a specific task."""
    with _LOCK:
        return list(_TASK_STREAMS.get(task_id, []))


_ACTIVE_TTL_SECONDS = 900  # 15 min — if no update in this window, task is stale


def _is_stale(event: dict[str, Any], now: datetime) -> bool:
    try:
        ts = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        return (now - ts).total_seconds() > _ACTIVE_TTL_SECONDS
    except Exception:
        return False


def get_active_tasks() -> list[dict[str, Any]]:
    """Get currently executing tasks across all nodes.

    Filters out stale entries (no heartbeat in _ACTIVE_TTL_SECONDS).
    """
    now = datetime.now(timezone.utc)
    with _LOCK:
        active = []
        stale_ids = []
        for task_id, event in _ACTIVE_TASKS.items():
            if _is_stale(event, now):
                stale_ids.append(task_id)
                continue
            active.append({**event, "started_at": _STARTED[task_id], "data": dict(event["data"])})
        for stale_id in stale_ids:
            _ACTIVE_TASKS.pop(stale_id, None)
            _STARTED.pop(stale_id, None)

    return with_ideas(active)


def with_ideas(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The events, each with the idea its task is for and the name of it, where they are known."""
    from app.services import agent_service, idea_service

    try:
        of_task = agent_service.task_idea_ids({e["task_id"] for e in events if not e["data"].get("idea_id")})
        ideas = [str(e["data"].get("idea_id") or of_task.get(e["task_id"]) or "") for e in events]
        names = idea_service.idea_names(set(ideas))
    except Exception:
        logger.warning("ideas of the activity could not be read", exc_info=True)
        return events
    return [
        {**e, "data": {**e["data"], "idea_id": idea, **({"idea_name": names[idea]} if idea in names else {})}} if idea else e
        for e, idea in zip(events, ideas)
    ]
