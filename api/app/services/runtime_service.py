"""Runtime telemetry persistence and aggregation service."""

from __future__ import annotations

import json
import time
import hashlib
import logging
import re
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import httpx

from app.config_loader import database_url, get_bool, get_float, get_int, get_str
from app.models.runtime import (
    EndpointRuntimeSummary,
    IdeaRuntimeSummary,
    RuntimeEvent,
    RuntimeEventCreate,
)
from app.services import (
    agent_task_store_service,
    idea_lineage_service,
    route_registry_service,
    runtime_event_store,
    telemetry_persistence_service,
    value_lineage_service,
)

logger = logging.getLogger(__name__)


# One entry per (limit, since, source, prefix) key. A single-entry cache thrashed between the
# readers (mesh organs, inventory, usage) and a write of any endpoint cleared it, so every
# request made every reader refetch thousands of rows; production's API spent a core on it.
_RUNTIME_EVENTS_CACHE: dict[str, dict[str, Any]] = {}
_RUNTIME_EVENTS_CACHE_TTL_SECONDS = 30.0
_RUNTIME_EVENTS_CACHE_MAX_KEYS = 64
_RUNTIME_EVENTS_FILE_LOCK = threading.Lock()

_LIVE_CHANGE_CACHE: dict[str, Any] = {
    "expires_at": 0.0,
    "payload": {},
}
_LIVE_CHANGE_CACHE_TTL_SECONDS = 5.0

_RUNTIME_ENDPOINT_CACHE_NAMESPACE = "runtime_endpoint_cache_v1"
_RUNTIME_ENDPOINT_CACHE_DEFAULT_TTL_SECONDS = 120.0
_RUNTIME_ENDPOINT_CACHE_MAX_STALE_SECONDS = 7 * 24 * 60 * 60
_RUNTIME_ENDPOINT_CACHE_REFRESH_FUTURES: dict[str, Future[Any]] = {}
_RUNTIME_ENDPOINT_CACHE_REFRESH_LOCK = threading.Lock()
def _runtime_endpoint_cache_max_workers() -> int:
    return max(2, min(get_int("runtime", "endpoint_cache_max_workers", 4), 8))


_RUNTIME_ENDPOINT_CACHE_REFRESH_POOL = ThreadPoolExecutor(
    max_workers=_runtime_endpoint_cache_max_workers(),
    thread_name_prefix="runtime-endpoint-cache-refresh",
)
_RUNTIME_ENDPOINT_CACHE_BUSTER = 0


def _default_events_path() -> Path:
    return Path(__file__).resolve().parents[2] / "logs" / "runtime_events.json"


def _events_path() -> Path:
    configured = get_str("runtime", "events_path", "")
    return Path(configured) if configured else _default_events_path()


def _default_idea_map_path() -> Path:
    return Path(__file__).resolve().parents[2] / "logs" / "runtime_idea_map.json"


def _idea_map_path() -> Path:
    configured = get_str("runtime", "idea_map_path", "")
    return Path(configured) if configured else _default_idea_map_path()


def _logs_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "logs"


def _agent_tasks_path() -> Path:
    configured = get_str("runtime", "agent_tasks_path", "")
    if configured:
        return Path(configured)
    return _logs_dir() / "agent_tasks.json"


def _monitor_issues_path() -> Path:
    return _logs_dir() / "monitor_issues.json"


def _status_report_path() -> Path:
    return _logs_dir() / "pipeline_status_report.json"


def _path_signature(path: Path) -> dict[str, Any]:
    try:
        stat = path.stat()
    except OSError:
        return {"exists": False, "size": 0, "mtime_ns": 0}
    return {
        "exists": True,
        "size": int(stat.st_size),
        "mtime_ns": int(stat.st_mtime_ns),
    }


def _runtime_cost_per_second() -> float:
    return get_float("runtime", "cost_per_second", 0.002)


def estimate_runtime_cost(runtime_ms: float) -> float:
    return round((max(0.0, float(runtime_ms)) / 1000.0) * _runtime_cost_per_second(), 8)


def _runtime_events_store_cache_key() -> str:
    if runtime_event_store.enabled():
        db_url = database_url("runtime") or database_url(None)
        url = db_url or "<runtime-database>"
        return f"db:{url}"
    return f"file:{_events_path()}"


def _runtime_events_cache_key(
    limit: int,
    since: datetime | None,
    source: str | None,
    endpoint_prefix: str | None = None,
) -> str:
    cutoff = "all"
    if since is not None:
        since_ts = int(since.timestamp())
        cutoff = str(since_ts // max(1, int(_RUNTIME_EVENTS_CACHE_TTL_SECONDS)))
    source_value = str(source or "").strip().lower() or "all"
    prefix_value = str(endpoint_prefix or "").strip() or "all"
    return (
        f"store={_runtime_events_store_cache_key()}|limit={limit}"
        f"|cutoff={cutoff}|source={source_value}|prefix={prefix_value}"
    )


def _runtime_endpoint_cache_ttl_seconds(cache_name: str, default: float = _RUNTIME_ENDPOINT_CACHE_DEFAULT_TTL_SECONDS) -> float:
    parsed = get_float("runtime", "endpoint_cache_ttl_seconds", default)
    return max(1.0, min(float(parsed), 86400.0))


def _runtime_endpoint_cache_meta_key(endpoint: str, params: dict[str, Any] | None = None) -> str:
    scope_parts = [
        get_str("runtime", "events_path") or "",
        get_str("database_overrides", "runtime") or "",
        database_url(None) or "",
        str(get_bool("api", "testing", False)),
        get_str("api", "test_context_id") or "",
        str(_runtime_events_store_cache_key()),
        str(_RUNTIME_ENDPOINT_CACHE_BUSTER),
    ]
    scope_digest = hashlib.sha1("||".join(scope_parts).encode("utf-8")).hexdigest()[:12]
    canonical = json.dumps(params or {}, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha1(f"{endpoint}|{canonical}".encode("utf-8")).hexdigest()
    return f"{_RUNTIME_ENDPOINT_CACHE_NAMESPACE}::{scope_digest}::{endpoint}::{digest}"


def _parse_runtime_cache_timestamp(raw: Any) -> datetime | None:
    value = str(raw or "").strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _runtime_endpoint_cache_read(
    endpoint: str,
    params: dict[str, Any] | None = None,
) -> tuple[Any | None, float | None]:
    key = _runtime_endpoint_cache_meta_key(endpoint, params)
    raw = telemetry_persistence_service.get_meta_value(key)
    if not raw:
        return None, None
    try:
        envelope = json.loads(raw)
    except (TypeError, ValueError):
        return None, None
    if not isinstance(envelope, dict) or "payload" not in envelope:
        return None, None
    payload = envelope.get("payload")
    stored_at = _parse_runtime_cache_timestamp(envelope.get("stored_at"))
    if stored_at is None:
        return payload, None
    age_seconds = max(0.0, (datetime.now(timezone.utc) - stored_at).total_seconds())
    if age_seconds > float(_RUNTIME_ENDPOINT_CACHE_MAX_STALE_SECONDS):
        return None, None
    return payload, age_seconds


def _runtime_endpoint_cache_write(endpoint: str, payload: Any, params: dict[str, Any] | None = None) -> None:
    key = _runtime_endpoint_cache_meta_key(endpoint, params)
    envelope = {
        "stored_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
    telemetry_persistence_service.set_meta_value(
        key,
        json.dumps(envelope, separators=(",", ":"), default=str),
    )


def _runtime_endpoint_cache_schedule_refresh(
    endpoint: str,
    *,
    producer: Callable[[], Any],
    params: dict[str, Any] | None = None,
) -> bool:
    key = _runtime_endpoint_cache_meta_key(endpoint, params)
    with _RUNTIME_ENDPOINT_CACHE_REFRESH_LOCK:
        active = _RUNTIME_ENDPOINT_CACHE_REFRESH_FUTURES.get(key)
        if active is not None and not active.done():
            return False

        def _run_refresh() -> Any:
            payload = producer()
            _runtime_endpoint_cache_write(endpoint, payload, params=params)
            return payload

        future = _RUNTIME_ENDPOINT_CACHE_REFRESH_POOL.submit(_run_refresh)
        _RUNTIME_ENDPOINT_CACHE_REFRESH_FUTURES[key] = future

        def _cleanup(done_future: Future[Any]) -> None:
            with _RUNTIME_ENDPOINT_CACHE_REFRESH_LOCK:
                current = _RUNTIME_ENDPOINT_CACHE_REFRESH_FUTURES.get(key)
                if current is done_future:
                    _RUNTIME_ENDPOINT_CACHE_REFRESH_FUTURES.pop(key, None)
            try:
                done_future.result()
            except Exception:
                logger.exception("runtime endpoint cache refresh failed", extra={"endpoint": endpoint})

        future.add_done_callback(_cleanup)
        return True


def _runtime_endpoint_cached_value(
    endpoint: str,
    *,
    fresh_ttl_seconds: float,
    refresh_producer: Callable[[], Any],
    fallback_producer: Callable[[], Any] | None = None,
    params: dict[str, Any] | None = None,
    force_refresh: bool = False,
) -> Any:
    if force_refresh:
        payload = refresh_producer()
        _runtime_endpoint_cache_write(endpoint, payload, params=params)
        return payload

    ttl = _runtime_endpoint_cache_ttl_seconds(endpoint, default=fresh_ttl_seconds)
    cached_payload, cached_age = _runtime_endpoint_cache_read(endpoint, params=params)
    if cached_payload is not None and cached_age is not None and cached_age <= ttl:
        return cached_payload
    if cached_payload is not None:
        _runtime_endpoint_cache_schedule_refresh(
            endpoint,
            producer=refresh_producer,
            params=params,
        )
        return cached_payload
    try:
        payload = refresh_producer()
        _runtime_endpoint_cache_write(endpoint, payload, params=params)
        return payload
    except Exception:
        if fallback_producer is not None:
            fallback_payload = fallback_producer()
            _runtime_endpoint_cache_write(endpoint, fallback_payload, params=params)
            return fallback_payload
        raise


def _coerce_runtime_event_rows(payload: Any, *, limit: int) -> list[RuntimeEvent]:
    if not isinstance(payload, list):
        return []
    rows: list[RuntimeEvent] = []
    for raw in payload:
        if not isinstance(raw, dict):
            continue
        try:
            rows.append(RuntimeEvent(**raw))
        except Exception:
            continue
    rows.sort(key=lambda row: row.recorded_at, reverse=True)
    return rows[: max(1, min(int(limit), 5000))]


def _invalidate_runtime_events_cache(endpoint: str | None = None) -> None:
    """Drop the cached lists a new event could change: every unfiltered list, and the lists whose
    endpoint family the event belongs to. A mesh organ announce leaves the reactions list alone."""
    if endpoint is None:
        _RUNTIME_EVENTS_CACHE.clear()
        return
    for key in list(_RUNTIME_EVENTS_CACHE):
        prefix = str(_RUNTIME_EVENTS_CACHE[key].get("prefix") or "")
        if not prefix or endpoint.startswith(prefix):
            _RUNTIME_EVENTS_CACHE.pop(key, None)


def _remember_runtime_events(cache_key: str, prefix: str, rows: list[RuntimeEvent], now: float) -> None:
    if len(_RUNTIME_EVENTS_CACHE) >= _RUNTIME_EVENTS_CACHE_MAX_KEYS:
        oldest = min(_RUNTIME_EVENTS_CACHE, key=lambda k: _RUNTIME_EVENTS_CACHE[k].get("expires_at", 0.0))
        _RUNTIME_EVENTS_CACHE.pop(oldest, None)
    _RUNTIME_EVENTS_CACHE[cache_key] = {
        "expires_at": now + _RUNTIME_EVENTS_CACHE_TTL_SECONDS,
        "prefix": prefix,
        "rows": rows,
    }


def _ensure_events_store() -> None:
    if runtime_event_store.enabled():
        runtime_event_store.ensure_schema()
        return
    path = _events_path()
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"events": []}, indent=2), encoding="utf-8")


def _read_store() -> dict:
    if runtime_event_store.enabled():
        rows = runtime_event_store.list_events(limit=5000)
        return {"events": [row.model_dump(mode="json") for row in rows]}
    _ensure_events_store()
    path = _events_path()
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"events": []}
    if not isinstance(data, dict):
        return {"events": []}
    events = data.get("events") if isinstance(data.get("events"), list) else []
    return {"events": events}


def _write_store(data: dict) -> None:
    if runtime_event_store.enabled():
        # Writes happen via record_event() for DB-backed storage.
        return
    path = _events_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _default_idea_map() -> dict:
    return {
        "prefix_map": {
            "/api/health": "oss-interface-alignment",
            "/api/ideas": "portfolio-governance",
            "/api/inventory": "portfolio-governance",
            "/api/agent": "portfolio-governance",
            "/api/value-lineage": "portfolio-governance",
            "/api/gates": "oss-interface-alignment",
            "/api/runtime": "oss-interface-alignment",
            "/api/health-proxy": "oss-interface-alignment",
            "/v1": "portfolio-governance",
            "/api": "oss-interface-alignment",
            "/gates": "oss-interface-alignment",
            "/search": "coherence-signal-depth",
            "/": "oss-interface-alignment",
        }
    }


def _load_idea_map() -> dict:
    path = _idea_map_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_default_idea_map(), indent=2), encoding="utf-8")
        return _default_idea_map()
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return _default_idea_map()
    if not isinstance(data, dict):
        return _default_idea_map()
    return data


def _normalize_path(endpoint: str) -> str:
    cleaned = str(endpoint or "").strip()
    if not cleaned:
        return "/"
    path = cleaned.split("?", 1)[0].strip()
    if not path:
        return "/"
    return path if path.startswith("/") else f"/{path}"


def _canonical_api_routes() -> list[dict]:
    routes = route_registry_service.get_canonical_routes().get("api_routes", [])
    if not isinstance(routes, list):
        return []
    return [row for row in routes if isinstance(row, dict) and isinstance(row.get("path"), str)]


def _template_regex(template: str) -> str:
    escaped = re.escape(template)
    return "^" + re.sub(r"\\\{[^{}]+\\\}", r"[^/]+", escaped) + "$"


def _method_allowed(route: dict, method: str | None) -> bool:
    if not method:
        return True
    methods = route.get("methods")
    if not isinstance(methods, list) or not methods:
        return True
    normalized = method.strip().upper()
    return normalized in {
        m.strip().upper() for m in methods if isinstance(m, str) and m.strip()
    }


def _match_canonical_route(endpoint: str, method: str | None = None) -> dict | None:
    path = _normalize_path(endpoint)
    routes = _canonical_api_routes()

    for row in routes:
        template = str(row.get("path") or "").strip()
        if template == path and _method_allowed(row, method):
            return row

    for row in routes:
        template = str(row.get("path") or "").strip()
        if "{" not in template or "}" not in template:
            continue
        if not _method_allowed(row, method):
            continue
        if re.match(_template_regex(template), path):
            return row

    return None


def normalize_endpoint(endpoint: str, method: str | None = None) -> str:
    path = _normalize_path(endpoint)
    canonical = _match_canonical_route(path, method=method)
    if isinstance(canonical, dict):
        canonical_path = str(canonical.get("path") or "").strip()
        if canonical_path:
            return canonical_path
    return path


def resolve_origin_idea_id(idea_id: str | None) -> str:
    return idea_lineage_service.resolve_origin_idea_id(idea_id)


def resolve_idea_id(
    endpoint: str,
    explicit_idea_id: str | None = None,
    method: str | None = None,
) -> str:
    if explicit_idea_id:
        return explicit_idea_id

    canonical = _match_canonical_route(endpoint, method=method)
    if isinstance(canonical, dict):
        canonical_idea_id = str(canonical.get("idea_id") or "").strip()
        if canonical_idea_id:
            return canonical_idea_id

    normalized_endpoint = normalize_endpoint(endpoint, method=method)
    map_data = _load_idea_map()
    prefix_map = map_data.get("prefix_map") if isinstance(map_data.get("prefix_map"), dict) else {}
    for prefix, idea_id in prefix_map.items():
        if isinstance(prefix, str) and isinstance(idea_id, str) and normalized_endpoint.startswith(prefix):
            return idea_id

    # Derive idea from lineage endpoint references where possible.
    marker = "/api/value-lineage/links/"
    if marker in endpoint:
        tail = endpoint.split(marker, 1)[1]
        lineage_id = tail.split("/", 1)[0]
        link = value_lineage_service.get_link(lineage_id)
        if link:
            return link.idea_id

    if normalized_endpoint.startswith("/api"):
        return "oss-interface-alignment"
    if normalized_endpoint.startswith("/v1"):
        return "portfolio-governance"
    if normalized_endpoint.startswith("/"):
        return "oss-interface-alignment"

    return "unmapped"


def record_event(payload: RuntimeEventCreate) -> RuntimeEvent:
    normalized_endpoint = normalize_endpoint(payload.endpoint, payload.method)
    raw_endpoint = _normalize_path(payload.raw_endpoint or payload.endpoint)
    idea_id = resolve_idea_id(endpoint=payload.endpoint, explicit_idea_id=payload.idea_id, method=payload.method)
    origin_idea_id = resolve_origin_idea_id(idea_id)
    runtime_cost = estimate_runtime_cost(float(payload.runtime_ms))
    metadata = dict(payload.metadata)
    if raw_endpoint != normalized_endpoint:
        metadata.setdefault("normalized_from", raw_endpoint)
    event = RuntimeEvent(
        id=f"rt_{uuid4().hex[:12]}",
        source=payload.source,
        endpoint=normalized_endpoint,
        raw_endpoint=raw_endpoint,
        method=payload.method.upper(),
        status_code=payload.status_code,
        runtime_ms=round(float(payload.runtime_ms), 4),
        idea_id=idea_id,
        origin_idea_id=origin_idea_id,
        metadata=metadata,
        runtime_cost_estimate=runtime_cost,
    )
    if runtime_event_store.enabled():
        runtime_event_store.write_event(event)
    else:
        with _RUNTIME_EVENTS_FILE_LOCK:
            data = _read_store()
            data["events"].append(event.model_dump(mode="json"))
            _write_store(data)
    _invalidate_runtime_events_cache(event.endpoint)
    return event


def list_events(
    limit: int = 100,
    since: datetime | None = None,
    source: str | None = None,
    endpoint_prefix: str | None = None,
) -> list[RuntimeEvent]:
    requested_limit = max(1, min(int(limit), 5000))
    source_value = str(source or "").strip().lower()
    prefix_value = str(endpoint_prefix or "").strip()
    cache_key = _runtime_events_cache_key(
        requested_limit, since, source_value or None, prefix_value or None
    )
    now = time.time()
    cached = _RUNTIME_EVENTS_CACHE.get(cache_key)
    if cached is not None and cached.get("expires_at", 0.0) > now and isinstance(cached.get("rows"), list):
        return [row.model_copy(deep=True) for row in cached["rows"][:requested_limit]]

    if runtime_event_store.enabled():
        rows = runtime_event_store.list_events(
            limit=max(1, min(requested_limit, 5000)),
            since=since,
            source=source_value or None,
            endpoint_prefix=prefix_value or None,
        )
        out: list[RuntimeEvent] = []
        for event in rows:
            try:
                if not event.raw_endpoint:
                    event.raw_endpoint = event.endpoint
                if source_value and str(event.source).strip().lower() != source_value:
                    continue
                if prefix_value and not str(event.endpoint or "").startswith(prefix_value):
                    continue
                if not event.origin_idea_id:
                    event.origin_idea_id = resolve_origin_idea_id(event.idea_id)
                out.append(event)
            except Exception:
                continue
        out.sort(key=lambda x: x.recorded_at, reverse=True)
        out = out[:requested_limit]
        _remember_runtime_events(cache_key, prefix_value, out, now)
        return out

    data = _read_store()
    out: list[RuntimeEvent] = []
    for raw in data["events"]:
        try:
            event = RuntimeEvent(**raw)
            if not event.raw_endpoint:
                event.raw_endpoint = event.endpoint
            if source_value and str(event.source).strip().lower() != source_value:
                continue
            if prefix_value and not str(event.endpoint or "").startswith(prefix_value):
                continue
            event.endpoint = normalize_endpoint(event.endpoint, event.method)
            if not event.origin_idea_id:
                event.origin_idea_id = resolve_origin_idea_id(event.idea_id)
            out.append(event)
        except Exception:
            continue
    out.sort(key=lambda x: x.recorded_at, reverse=True)
    out = out[:requested_limit]
    _remember_runtime_events(cache_key, prefix_value, out, now)
    return out


def cached_runtime_events(
    *,
    limit: int = 100,
    source: str | None = None,
    force_refresh: bool = False,
) -> list[RuntimeEvent]:
    requested_limit = max(1, min(int(limit), 5000))
    source_value = str(source or "").strip().lower() or None
    params = {
        "limit": requested_limit,
        "source": source_value or "",
    }
    payload = _runtime_endpoint_cached_value(
        "runtime_events_list",
        fresh_ttl_seconds=45.0,
        refresh_producer=lambda: [
            row.model_dump(mode="json")
            for row in list_events(limit=requested_limit, source=source_value)
        ],
        params=params,
        force_refresh=force_refresh,
    )
    rows = _coerce_runtime_event_rows(payload, limit=requested_limit)
    if rows:
        return rows
    return list_events(limit=requested_limit, source=source_value)


def live_change_token(force_refresh: bool = False) -> dict[str, Any]:
    now = time.time()
    if (
        not force_refresh
        and isinstance(_LIVE_CHANGE_CACHE.get("payload"), dict)
        and float(_LIVE_CHANGE_CACHE.get("expires_at") or 0.0) > now
    ):
        return dict(_LIVE_CHANGE_CACHE["payload"])

    runtime_checkpoint: dict[str, Any]
    try:
        if runtime_event_store.enabled():
            runtime_checkpoint = runtime_event_store.checkpoint(
                exclude_endpoints=["/api/runtime/change-token"],
            )
        else:
            runtime_checkpoint = {
                "enabled": False,
                "count": None,
                "max_recorded_at": None,
                "file": _path_signature(_events_path()),
            }
    except Exception as exc:
        runtime_checkpoint = {"error": str(exc), "enabled": runtime_event_store.enabled()}

    task_checkpoint: dict[str, Any]
    try:
        if agent_task_store_service.enabled():
            task_checkpoint = agent_task_store_service.checkpoint()
        else:
            task_checkpoint = {
                "enabled": False,
                "count": None,
                "max_updated_at": None,
                "file": _path_signature(_agent_tasks_path()),
            }
    except Exception as exc:
        task_checkpoint = {"error": str(exc), "enabled": agent_task_store_service.enabled()}

    try:
        telemetry_checkpoint = telemetry_persistence_service.checkpoint()
    except Exception as exc:
        telemetry_checkpoint = {"error": str(exc)}

    file_checkpoints = {
        "monitor_issues": _path_signature(_monitor_issues_path()),
        "status_report": _path_signature(_status_report_path()),
    }

    components: dict[str, Any] = {
        "runtime": runtime_checkpoint,
        "tasks": task_checkpoint,
        "telemetry": telemetry_checkpoint,
        "files": file_checkpoints,
    }
    token_basis = json.dumps(components, sort_keys=True, default=str)
    token = hashlib.sha256(token_basis.encode("utf-8")).hexdigest()[:24]
    payload = {
        "token": token,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "components": components,
    }
    _LIVE_CHANGE_CACHE["expires_at"] = now + _LIVE_CHANGE_CACHE_TTL_SECONDS
    _LIVE_CHANGE_CACHE["payload"] = payload
    return dict(payload)


def _event_count_weight(event: RuntimeEvent) -> int:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    raw_count = metadata.get("event_count") or metadata.get("sample_count") or 1
    try:
        return max(1, int(raw_count))
    except (TypeError, ValueError):
        return 1


def _event_total_runtime_ms(event: RuntimeEvent) -> float:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    raw_total = metadata.get("total_runtime_ms")
    if raw_total is not None:
        try:
            return max(0.0, float(raw_total))
        except (TypeError, ValueError):
            pass
    return float(event.runtime_ms or 0.0) * _event_count_weight(event)


def _event_total_runtime_cost(event: RuntimeEvent) -> float:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    raw_total = metadata.get("total_runtime_cost_estimate")
    if raw_total is not None:
        try:
            return max(0.0, float(raw_total))
        except (TypeError, ValueError):
            pass
    return float(event.runtime_cost_estimate or 0.0) * _event_count_weight(event)


def summarize_by_idea(
    seconds: int = 3600,
    event_limit: int = 2000,
    summary_limit: int = 500,
    summary_offset: int = 0,
    event_rows: list[RuntimeEvent] | None = None,
) -> list[IdeaRuntimeSummary]:
    window_seconds = runtime_event_store.kept_seconds(seconds)
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
    if event_rows is None:
        rows = list_events(limit=max(1, min(int(event_limit), 5000)), since=cutoff)
    else:
        rows = [row for row in event_rows if row.recorded_at >= cutoff]

    grouped: dict[str, list[RuntimeEvent]] = {}
    for event in rows:
        grouped.setdefault(event.idea_id or "unmapped", []).append(event)

    summaries: list[IdeaRuntimeSummary] = []
    for idea_id, events in grouped.items():
        event_count = sum(_event_count_weight(e) for e in events)
        total_runtime = round(sum(_event_total_runtime_ms(e) for e in events), 4)
        total_cost = round(sum(_event_total_runtime_cost(e) for e in events), 8)
        by_source: dict[str, int] = {}
        for event in events:
            by_source[event.source] = by_source.get(event.source, 0) + _event_count_weight(event)
        summaries.append(
            IdeaRuntimeSummary(
                idea_id=idea_id,
                event_count=event_count,
                total_runtime_ms=total_runtime,
                average_runtime_ms=round(total_runtime / event_count, 4) if event_count else 0.0,
                runtime_cost_estimate=total_cost,
                by_source=by_source,
            )
        )
    summaries.sort(key=lambda x: x.runtime_cost_estimate, reverse=True)
    safe_offset = max(0, int(summary_offset))
    safe_limit = max(1, min(int(summary_limit), 2000))
    return summaries[safe_offset:safe_offset + safe_limit]


def summarize_by_endpoint(
    seconds: int = 3600,
    summary_limit: int = 500,
    source: str | None = None,
) -> list[EndpointRuntimeSummary]:
    window_seconds = runtime_event_store.kept_seconds(seconds)
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=window_seconds)
    source_value = str(source or "").strip().lower() or None
    rows = list_events(limit=2000, since=cutoff, source=source_value)

    grouped: dict[str, list[RuntimeEvent]] = {}
    for event in rows:
        grouped.setdefault(event.endpoint, []).append(event)

    summaries: list[EndpointRuntimeSummary] = []
    for endpoint, events in grouped.items():
        methods = sorted({e.method.upper() for e in events})
        by_source: dict[str, int] = {}
        status_counts: dict[str, int] = {}
        idea_counts: dict[str, int] = {}
        paid_tool_event_count = 0
        paid_tool_failure_count = 0
        paid_tool_runtime_ms = 0.0
        paid_tool_runtime_cost = 0.0
        event_count = 0

        for event in events:
            weight = _event_count_weight(event)
            event_count += weight
            by_source[event.source] = by_source.get(event.source, 0) + weight
            status_key = str(event.status_code)
            status_counts[status_key] = status_counts.get(status_key, 0) + weight
            idea_key = str(event.idea_id or "unmapped")
            idea_counts[idea_key] = idea_counts.get(idea_key, 0) + weight

            metadata = event.metadata if isinstance(event.metadata, dict) else {}
            if bool(metadata.get("is_paid_provider")):
                paid_tool_event_count += weight
                paid_tool_runtime_ms += _event_total_runtime_ms(event)
                raw_runtime_cost = metadata.get("runtime_cost_usd")
                if raw_runtime_cost is not None:
                    try:
                        paid_tool_runtime_cost += float(raw_runtime_cost) * weight
                    except (TypeError, ValueError):
                        paid_tool_runtime_cost += _event_total_runtime_cost(event)
                else:
                    paid_tool_runtime_cost += _event_total_runtime_cost(event)
                if event.status_code >= 400:
                    paid_tool_failure_count += weight

        primary_idea_id = max(idea_counts.items(), key=lambda item: item[1])[0]
        total_runtime = round(sum(_event_total_runtime_ms(e) for e in events), 4)
        total_cost = round(sum(_event_total_runtime_cost(e) for e in events), 8)
        paid_tool_ratio = float(paid_tool_event_count) / float(event_count) if event_count else 0.0
        paid_tool_average_runtime_ms = (
            round((paid_tool_runtime_ms / paid_tool_event_count), 4) if paid_tool_event_count else 0.0
        )
        summaries.append(
            EndpointRuntimeSummary(
                endpoint=endpoint,
                methods=methods,
                idea_id=primary_idea_id,
                origin_idea_id=resolve_origin_idea_id(primary_idea_id),
                event_count=event_count,
                total_runtime_ms=total_runtime,
                average_runtime_ms=round(total_runtime / event_count, 4) if event_count else 0.0,
                runtime_cost_estimate=total_cost,
                paid_tool_event_count=paid_tool_event_count,
                paid_tool_failure_count=paid_tool_failure_count,
                paid_tool_ratio=round(paid_tool_ratio, 4),
                paid_tool_runtime_cost=round(paid_tool_runtime_cost, 8),
                paid_tool_average_runtime_ms=paid_tool_average_runtime_ms,
                by_source=by_source,
                status_counts=status_counts,
            )
        )
    summaries.sort(key=lambda x: (x.runtime_cost_estimate, x.endpoint), reverse=True)
    return summaries[: max(1, min(int(summary_limit), 2000))]


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default
