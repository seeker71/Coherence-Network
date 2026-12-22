"""Agent active task: find by fingerprint/session_key, upsert."""

from typing import Any

from app.models.agent import AgentTaskCreate, TaskType

from app.services import agent_task_store_service
from app.services.agent_service_store import (
    ACTIVE_TASK_STATUSES,
    _deserialize_task,
    _ensure_store_loaded,
    _load_task_from_db,
    _now,
    _persistence_enabled,
    _save_store_to_disk,
    _serialize_task,
    _store,
)
from app.services.agent_service_task_derive import is_active_status
from app.services.agent_service_crud import create_task, _claim_running_task


def active_tasks_by_fingerprint() -> dict[str, dict[str, Any]]:
    """Every active task that carries a fingerprint, indexed by it.

    With a database-backed store this is one status-filtered query (the rows the flow needs, read
    fresh); otherwise one pass over the in-memory store. A lookup per idea scanned the whole store
    4,600 times (91 s on production), and loading the whole store once still cost 8.3 s of every
    uncached flow build.
    """
    if _persistence_enabled() and agent_task_store_service.enabled():
        candidates = [
            task
            for task in (
                _deserialize_task(raw)
                for raw in agent_task_store_service.load_active_tasks(
                    {status.value for status in ACTIVE_TASK_STATUSES}
                )
            )
            if task
        ]
    else:
        _ensure_store_loaded(include_output=False)
        candidates = list(_store.values())
    index: dict[str, dict[str, Any]] = {}
    for task in candidates:
        if not is_active_status(task.get("status")):
            continue
        context = task.get("context")
        if not isinstance(context, dict):
            continue
        fingerprint = str(context.get("task_fingerprint") or "").strip()
        if fingerprint and fingerprint not in index:
            index[fingerprint] = task
    return index

def _newest_active_task(name: str, value: str) -> dict[str, Any] | None:
    """The newest active task whose context holds this value under this name."""
    _ensure_store_loaded(include_output=False)
    wanted = (value or "").strip()
    if not wanted:
        return None
    matches = [
        task
        for task in list(_store.values())
        if is_active_status(task.get("status"))
        and isinstance(task.get("context"), dict)
        and str(task["context"].get(name) or "").strip() == wanted
    ]
    return max(matches, key=lambda task: task["created_at"], default=None)


def find_active_task_by_fingerprint(task_fingerprint: str) -> dict[str, Any] | None:
    return _newest_active_task("task_fingerprint", task_fingerprint)


def find_active_task_by_session_key(session_key: str) -> dict[str, Any] | None:
    return _newest_active_task("session_key", session_key)


def _stored_active_task(session_key: str) -> dict[str, Any] | None:
    """The newest active task of the session as the database holds it now, without reading the whole store."""
    for raw in agent_task_store_service.load_active_tasks({status.value for status in ACTIVE_TASK_STATUSES}):
        if str(raw["context"].get("session_key") or "").strip() == session_key:
            return _load_task_from_db(raw["id"], include_output=True)
    return None


def upsert_active_task(
    *,
    session_key: str,
    direction: str,
    task_type: TaskType,
    worker_id: str | None = None,
    context: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Ensure a running task exists for a unique session key. Returns (task, created)."""
    normalized_key = (session_key or "").strip()
    if not normalized_key:
        raise ValueError("session_key is required")

    if _persistence_enabled() and agent_task_store_service.enabled():
        existing = _stored_active_task(normalized_key)
    else:
        existing = find_active_task_by_session_key(normalized_key)
    if existing is not None:
        _claim_running_task(existing, worker_id)
        existing["updated_at"] = _now()
        if agent_task_store_service.enabled():
            agent_task_store_service.upsert_task(_serialize_task(existing))
        else:
            _save_store_to_disk()
        return existing, False

    payload_context = dict(context or {})
    payload_context["session_key"] = normalized_key
    payload_context.setdefault("source", "external_active_session")
    created = create_task(
        AgentTaskCreate(direction=direction, task_type=task_type, context=payload_context)
    )
    _claim_running_task(created, worker_id)
    created["updated_at"] = _now()
    if agent_task_store_service.enabled():
        agent_task_store_service.upsert_task(_serialize_task(created))
    else:
        _save_store_to_disk()
    return created, True
