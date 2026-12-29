"""Provider usage adapters, normalized snapshots, and alert evaluation."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.config_loader import database_url, get_bool, get_float, get_int, get_str
from app.models.automation_usage import (
    ProviderValidationReport,
    ProviderValidationRow,
    ProviderReadinessReport,
    ProviderReadinessRow,
    ProviderUsageOverview,
    ProviderUsageSnapshot,
    UsageAlert,
    UsageAlertReport,
    UsageMetric,
)
from app.models.runtime import RuntimeEvent
from app.services import agent_service, runtime_event_store, telemetry_persistence_service

logger = logging.getLogger(__name__)

_CACHE: dict[str, Any] = {"expires_at": 0.0, "overview": None}
_CACHE_TTL_SECONDS = 1800.0
_CACHE_REFRESH_LOCK = threading.Lock()
_ENDPOINT_CACHE_NAMESPACE = "automation_endpoint_cache_v1"
_ENDPOINT_CACHE_MAX_STALE_SECONDS = 7 * 24 * 60 * 60
_ENDPOINT_CACHE_DEFAULT_TTL_SECONDS = 180.0
_ENDPOINT_CACHE_REFRESH_FUTURES: dict[str, Future[Any]] = {}
_ENDPOINT_CACHE_REFRESH_LOCK = threading.Lock()
def invalidate_cache() -> None:
    """Clear cached overview — useful for testing."""
    with _CACHE_REFRESH_LOCK:
        _CACHE["expires_at"] = 0.0
        _CACHE["overview"] = None
    _RUNTIME_EVENTS_WINDOW_CACHE.clear()
    _WORKER_PROVIDER_WINDOW_COUNTS_CACHE.clear()
    _USAGE_SUMMARY_CACHE["expires_at"] = 0.0
    _USAGE_SUMMARY_CACHE["summary"] = None
    _CURSOR_CLI_CONTEXT_CACHE["expires_at"] = 0.0
    _CURSOR_CLI_CONTEXT_CACHE["payload"] = {}
    _CLAUDE_CLI_CONTEXT_CACHE["expires_at"] = 0.0
    _CLAUDE_CLI_CONTEXT_CACHE["payload"] = {}


def _automation_endpoint_cache_max_workers() -> int:
    env_val = os.getenv("AUTOMATION_ENDPOINT_CACHE_MAX_WORKERS")
    if env_val is not None:
        try:
            return max(2, min(int(env_val), 8))
        except ValueError:
            pass
    return max(2, min(get_int("automation_usage", "endpoint_cache_max_workers", 4), 8))


_ENDPOINT_CACHE_REFRESH_POOL = ThreadPoolExecutor(
    max_workers=_automation_endpoint_cache_max_workers(),
    thread_name_prefix="automation-endpoint-cache-refresh",
)
_DB_HOST_EGRESS_SAMPLE_CACHE: dict[str, Any] = {
    "url": "",
    "sample": None,
    "error": "",
    "expires_at": 0.0,
}
_DB_HOST_EGRESS_SAMPLE_CACHE_TTL_SECONDS = 60.0
_DB_HOST_EGRESS_ENGINE_CACHE: dict[str, Any] = {"url": "", "engine": None}
_RUNTIME_EVENTS_WINDOW_CACHE: dict[tuple[int, str | None, int], dict[str, Any]] = {}
_WORKER_PROVIDER_WINDOW_COUNTS_CACHE: dict[tuple[int, int], dict[str, Any]] = {}
_USAGE_SUMMARY_CACHE: dict[str, Any] = {"expires_at": 0.0, "summary": None}
_CURSOR_CLI_CONTEXT_CACHE: dict[str, Any] = {"expires_at": 0.0, "payload": {}}
_CLAUDE_CLI_CONTEXT_CACHE: dict[str, Any] = {"expires_at": 0.0, "payload": {}}
_PROVIDER_CONFIG_RULES: dict[str, dict[str, Any]] = {
    "coherence-internal": {"kind": "internal", "all_of": []},
    "openai-codex": {"kind": "subscription_window", "all_of": []},
    "claude": {"kind": "subscription_window", "all_of": []},
    "claude-code": {"kind": "subscription_window", "all_of": []},
    "gemini": {"kind": "subscription_window", "all_of": []},
    "openai": {"kind": "subscription_window", "all_of": []},
    "github": {"kind": "github", "any_of": ["GITHUB_TOKEN", "GH_TOKEN"]},
    "openrouter": {"kind": "custom", "all_of": ["OPENROUTER_API_KEY"]},
    "anthropic": {"kind": "subscription_window", "all_of": []},
    "cursor": {"kind": "subscription_window", "all_of": []},
    "codex": {"kind": "custom", "all_of": ["OPENCLAW_API_KEY"]},
    "supabase": {"kind": "custom", "any_of": ["SUPABASE_ACCESS_TOKEN", "SUPABASE_TOKEN"]},
    "db-host": {"kind": "custom", "any_of": ["RUNTIME_DATABASE_URL", "DATABASE_URL"]},
}

_DEFAULT_REQUIRED_PROVIDERS = (
    "openai",
    "claude",
    "cursor",
    "gemini",
)
_DEFAULT_PROVIDER_VALIDATION_REQUIRED = (
    "openai",
    "claude",
    "cursor",
    "gemini",
)

_PROVIDER_ALIASES: dict[str, str] = {
    "anthropic": "claude",
    "codex": "openai",
    "openai-codex": "openai",
}

_PROVIDER_FAMILY_ALIASES: dict[str, str] = {
    "anthropic": "claude",
    "codex": "openai",
    "openai-codex": "openai",
    "claude-code": "claude",
}

_READINESS_BLOCKING_REQUIRED_PROVIDER_ALLOWLIST = frozenset({"openai", "claude", "cursor", "gemini"})
_OPTIONAL_REQUIRED_PROVIDER_CANDIDATES: tuple[str, ...] = ()
_LIMIT_COVERAGE_EXCLUDED_PROVIDERS = frozenset({"coherence-internal"})
_LLM_PROVIDER_ALLOWLIST = frozenset({"openai", "claude", "cursor", "gemini"})

_CURSOR_SUBSCRIPTION_LIMITS_BY_TIER: dict[str, tuple[int, int]] = {
    "free": (10, 70),
    "pro": (50, 500),
    "pro_plus": (100, 1000),
}

_CLAUDE_SUBSCRIPTION_LIMITS_BY_TIER: dict[str, tuple[int, int]] = {
    "free": (10, 70),
    "pro": (45, 315),
    "max": (120, 840),
    "team": (120, 840),
}

_GEMINI_SUBSCRIPTION_LIMITS_BY_TIER: dict[str, tuple[int, int]] = {
    "free": (10, 70),
    "pro": (50, 500),
    "advanced": (120, 840),
}

_USAGE_ALERT_MESSAGE_MAX_LEN = 480


def _normalize_provider_name(value: str | None) -> str:
    candidate = str(value or "").strip().lower()
    if not candidate:
        return ""
    return _PROVIDER_ALIASES.get(candidate, candidate)


def _provider_family_name(value: str | None) -> str:
    normalized = _normalize_provider_name(value)
    if not normalized:
        return ""
    return _PROVIDER_FAMILY_ALIASES.get(normalized, normalized)


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def _snapshots_path() -> Path:
    configured = get_str("automation_usage", "snapshots_path")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "logs" / "automation_usage_snapshots.json"


def _use_db_snapshots() -> bool:
    if get_str("automation_usage", "snapshots_path"):
        return False
    return get_bool("automation_usage", "use_db", True)


def _ensure_store() -> None:
    if _use_db_snapshots():
        telemetry_persistence_service.ensure_schema()
        legacy_path = _snapshots_path()
        report = telemetry_persistence_service.import_automation_snapshots_from_file(legacy_path)
        if int(report.get("imported") or 0) > 0:
            purge = get_bool("automation_usage", "purge_imported_files", True)
            if purge:
                try:
                    legacy_path.unlink(missing_ok=True)
                except OSError:
                    pass
        return
    path = _snapshots_path()
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"snapshots": []}, indent=2), encoding="utf-8")


def _read_store() -> list[dict[str, Any]]:
    if _use_db_snapshots():
        _ensure_store()
        return telemetry_persistence_service.list_automation_snapshots(limit=5000)
    _ensure_store()
    try:
        payload = json.loads(_snapshots_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = payload.get("snapshots") if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _write_store(rows: list[dict[str, Any]]) -> None:
    if _use_db_snapshots():
        telemetry_persistence_service.ensure_schema()
        max_rows = max(10, min(get_int("automation_usage", "max_snapshots", 800), 5000))
        for row in rows[-max_rows:]:
            if isinstance(row, dict):
                telemetry_persistence_service.append_automation_snapshot(row, max_rows=max_rows)
        return
    path = _snapshots_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"snapshots": rows}, indent=2), encoding="utf-8")


def _automation_max_snapshots() -> int:
    return max(10, min(get_int("automation_usage", "max_snapshots", 800), 5000))


def _store_snapshot(snapshot: ProviderUsageSnapshot) -> None:
    if _use_db_snapshots():
        max_rows = _automation_max_snapshots()
        telemetry_persistence_service.append_automation_snapshot(
            snapshot.model_dump(mode="json"),
            max_rows=max_rows,
        )
        return
    rows = _read_store()
    rows.append(snapshot.model_dump(mode="json"))
    max_rows = _automation_max_snapshots()
    if len(rows) > max_rows:
        rows = rows[-max_rows:]
    _write_store(rows)


def _metric(
    *,
    id: str,
    label: str,
    unit: str,
    used: float,
    remaining: float | None = None,
    limit: float | None = None,
    window: str | None = None,
    validation_state: str | None = None,
    validation_detail: str | None = None,
    evidence_source: str | None = None,
) -> UsageMetric:
    return UsageMetric(
        id=id,
        label=label,
        unit=unit,  # type: ignore[arg-type]
        used=max(0.0, float(used)),
        remaining=(None if remaining is None else max(0.0, float(remaining))),
        limit=(None if limit is None else max(0.0, float(limit))),
        window=window,
        validation_state=(str(validation_state).strip().lower() if validation_state else None),
        validation_detail=(str(validation_detail).strip()[:400] if validation_detail else None),
        evidence_source=(str(evidence_source).strip()[:200] if evidence_source else None),
    )


def _coerce_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _usage_overview_cache_ttl_seconds(default: float = _CACHE_TTL_SECONDS) -> float:
    cfg = get_float("automation_usage", "overview_cache_ttl_seconds", 0)
    if cfg > 0:
        return max(10.0, min(cfg, 86400.0))
    return max(10.0, min(float(default), 86400.0))


def _endpoint_cache_ttl_seconds(cache_name: str, default: float = _ENDPOINT_CACHE_DEFAULT_TTL_SECONDS) -> float:
    env_suffix = re.sub(r"[^A-Za-z0-9]+", "_", cache_name).strip("_").lower()
    cfg_key = f"endpoint_cache_ttl_{env_suffix}"
    parsed = get_float("automation_usage", cfg_key, None)
    if parsed is not None and parsed > 0:
        return max(1.0, min(parsed, 86400.0))
    return max(1.0, min(float(default), 86400.0))


def _endpoint_cache_meta_key(endpoint: str, params: dict[str, Any] | None = None) -> str:
    scope_parts = [
        get_str("automation_usage", "snapshots_path") or "",
        database_url("telemetry") or "",
        database_url(None) or "",
        get_str("runtime", "events_path") or "",
        get_str("api", "test_context_id", ""),
    ]
    scope_digest = hashlib.sha1("||".join(scope_parts).encode("utf-8")).hexdigest()[:12]
    canonical = json.dumps(params or {}, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha1(f"{endpoint}|{canonical}".encode("utf-8")).hexdigest()
    return f"{_ENDPOINT_CACHE_NAMESPACE}::{scope_digest}::{endpoint}::{digest}"


def _parse_cache_timestamp(raw: Any) -> datetime | None:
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


def _endpoint_cache_read(
    endpoint: str,
    params: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, float | None]:
    key = _endpoint_cache_meta_key(endpoint, params)
    raw = telemetry_persistence_service.get_meta_value(key)
    if not raw:
        return None, None
    try:
        envelope = json.loads(raw)
    except (TypeError, ValueError):
        return None, None
    if not isinstance(envelope, dict):
        return None, None
    payload = envelope.get("payload")
    if not isinstance(payload, dict):
        return None, None
    stored_at = _parse_cache_timestamp(envelope.get("stored_at"))
    if stored_at is None:
        return payload, None
    age_seconds = max(0.0, (datetime.now(timezone.utc) - stored_at).total_seconds())
    if age_seconds > float(_ENDPOINT_CACHE_MAX_STALE_SECONDS):
        return None, None
    return payload, age_seconds


def _endpoint_cache_write(endpoint: str, payload: dict[str, Any], params: dict[str, Any] | None = None) -> None:
    key = _endpoint_cache_meta_key(endpoint, params)
    envelope = {
        "stored_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
    telemetry_persistence_service.set_meta_value(
        key,
        json.dumps(envelope, separators=(",", ":"), default=str),
    )


def _endpoint_cache_schedule_refresh(
    endpoint: str,
    *,
    producer: Callable[[], dict[str, Any]],
    params: dict[str, Any] | None = None,
) -> bool:
    key = _endpoint_cache_meta_key(endpoint, params)
    with _ENDPOINT_CACHE_REFRESH_LOCK:
        active = _ENDPOINT_CACHE_REFRESH_FUTURES.get(key)
        if active is not None and not active.done():
            return False

        def _run_refresh() -> dict[str, Any]:
            payload = producer()
            if isinstance(payload, dict):
                _endpoint_cache_write(endpoint, payload, params=params)
            return payload

        future = _ENDPOINT_CACHE_REFRESH_POOL.submit(_run_refresh)
        _ENDPOINT_CACHE_REFRESH_FUTURES[key] = future

        def _cleanup(done_future: Future[Any]) -> None:
            with _ENDPOINT_CACHE_REFRESH_LOCK:
                current = _ENDPOINT_CACHE_REFRESH_FUTURES.get(key)
                if current is done_future:
                    _ENDPOINT_CACHE_REFRESH_FUTURES.pop(key, None)
            try:
                done_future.result()
            except Exception:
                logger.exception("automation endpoint cache refresh failed", extra={"endpoint": endpoint})

        future.add_done_callback(_cleanup)
        return True


def _endpoint_cached_payload(
    endpoint: str,
    *,
    fresh_ttl_seconds: float,
    refresh_producer: Callable[[], dict[str, Any]],
    fallback_producer: Callable[[], dict[str, Any] | None] | None = None,
    params: dict[str, Any] | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    if force_refresh:
        cached_payload, _cached_age = _endpoint_cache_read(endpoint, params=params)
        if cached_payload is not None:
            _endpoint_cache_schedule_refresh(
                endpoint,
                producer=refresh_producer,
                params=params,
            )
            return cached_payload
        if fallback_producer is not None:
            fallback_payload = fallback_producer()
            if isinstance(fallback_payload, dict):
                _endpoint_cache_write(endpoint, fallback_payload, params=params)
                _endpoint_cache_schedule_refresh(
                    endpoint,
                    producer=refresh_producer,
                    params=params,
                )
                return fallback_payload
        payload = refresh_producer()
        if isinstance(payload, dict):
            _endpoint_cache_write(endpoint, payload, params=params)
        return payload

    ttl = _endpoint_cache_ttl_seconds(endpoint, default=fresh_ttl_seconds)
    cached_payload, cached_age = _endpoint_cache_read(endpoint, params=params)
    if cached_payload is not None and cached_age is not None and cached_age <= ttl:
        return cached_payload
    if cached_payload is not None:
        _endpoint_cache_schedule_refresh(
            endpoint,
            producer=refresh_producer,
            params=params,
        )
        return cached_payload

    try:
        payload = refresh_producer()
        if isinstance(payload, dict):
            _endpoint_cache_write(endpoint, payload, params=params)
        return payload
    except Exception:
        if fallback_producer is not None:
            fallback_payload = fallback_producer()
            if isinstance(fallback_payload, dict):
                _endpoint_cache_write(endpoint, fallback_payload, params=params)
                return fallback_payload
        raise


def _endpoint_cached_or_fallback_payload(
    endpoint: str,
    *,
    fallback_producer: Callable[[], dict[str, Any] | None],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cached_payload, _cached_age = _endpoint_cache_read(endpoint, params=params)
    if cached_payload is not None:
        return cached_payload
    fallback_payload = fallback_producer()
    if isinstance(fallback_payload, dict):
        _endpoint_cache_write(endpoint, fallback_payload, params=params)
        return fallback_payload
    return {}


def _truncate_text(value: Any, *, max_len: int) -> str:
    raw = str(value or "").strip()
    if len(raw) <= max_len:
        return raw
    if max_len <= 3:
        return raw[:max_len]
    return f"{raw[: max_len - 3]}..."


def _runtime_events_cache_ttl_seconds() -> float:
    parsed = get_float("automation_usage", "runtime_events_cache_seconds")
    if parsed is None:
        return 20.0
    return max(0.0, min(float(parsed), 300.0))


def _usage_summary_cache_ttl_seconds() -> float:
    parsed = get_float("automation_usage", "usage_summary_cache_seconds")
    if parsed is None:
        return 20.0
    return max(0.0, min(float(parsed), 300.0))


def _runtime_event_scan_limit(default: int = 1500) -> int:
    parsed = get_int("automation_usage", "runtime_event_scan_limit")
    if parsed is None:
        return max(100, min(int(default), 5000))
    return max(100, min(int(parsed), 5000))


def _trim_usage_alert_message(message: str) -> str:
    return _truncate_text(message, max_len=_USAGE_ALERT_MESSAGE_MAX_LEN)


def _metric_window_bucket(window: str | None) -> str:
    raw = str(window or "").strip().lower()
    if not raw:
        return ""
    normalized = raw.replace(" ", "").replace("-", "_")
    direct_map = {
        "hourly": "hourly",
        "minute": "hourly",
        "minutely": "hourly",
        "weekly": "weekly",
        "1w": "weekly",
        "7d": "weekly",
        "rolling_7d": "weekly",
        "monthly": "monthly",
        "1m": "monthly",
        "30d": "monthly",
        "rolling_30d": "monthly",
    }
    if normalized in direct_map:
        return direct_map[normalized]
    if "month" in normalized or "30d" in normalized:
        return "monthly"
    if "week" in normalized or "7d" in normalized or normalized.endswith("1w"):
        return "weekly"
    if (
        "hour" in normalized
        or "minute" in normalized
        or normalized.endswith("h")
        or "day" in normalized
        or "24h" in normalized
    ):
        return "hourly"
    return ""


def _header_float(headers: httpx.Headers, *keys: str) -> float | None:
    for key in keys:
        raw = str(headers.get(key, "")).strip()
        if not raw:
            continue
        try:
            return float(raw)
        except ValueError:
            continue
    return None


def _append_rate_limit_metrics(
    *,
    metrics: list[UsageMetric],
    headers: httpx.Headers,
    request_limit_keys: tuple[str, ...],
    request_remaining_keys: tuple[str, ...],
    request_window: str,
    request_label: str,
    token_limit_keys: tuple[str, ...] = (),
    token_remaining_keys: tuple[str, ...] = (),
    token_window: str = "rolling",
    token_label: str = "Token quota",
) -> bool:
    found = False

    req_limit = _header_float(headers, *request_limit_keys)
    req_remaining = _header_float(headers, *request_remaining_keys)
    if req_limit is not None and req_limit > 0:
        req_used = max(0.0, req_limit - (req_remaining or 0.0))
        metrics.append(
            _metric(
                id="requests_quota",
                label=request_label,
                unit="requests",
                used=req_used,
                remaining=req_remaining,
                limit=req_limit,
                window=request_window,
                validation_state="validated",
                validation_detail="Directly measured from provider rate-limit response headers.",
                evidence_source="provider_rate_limit_headers",
            )
        )
        found = True

    tok_limit = _header_float(headers, *token_limit_keys) if token_limit_keys else None
    tok_remaining = _header_float(headers, *token_remaining_keys) if token_remaining_keys else None
    if tok_limit is not None and tok_limit > 0:
        tok_used = max(0.0, tok_limit - (tok_remaining or 0.0))
        metrics.append(
            _metric(
                id="tokens_quota",
                label=token_label,
                unit="tokens",
                used=tok_used,
                remaining=tok_remaining,
                limit=tok_limit,
                window=token_window,
                validation_state="validated",
                validation_detail="Directly measured from provider rate-limit response headers.",
                evidence_source="provider_rate_limit_headers",
            )
        )
        found = True

    return found


def _subset_headers(headers: httpx.Headers, keys: tuple[str, ...]) -> dict[str, str | None]:
    return {key: headers.get(key) for key in keys}


def _record_external_tool_usage(
    *,
    tool_name: str,
    provider: str,
    operation: str,
    resource: str,
    status: str,
    http_status: int | None = None,
    duration_ms: int | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    event_payload: dict[str, Any] = {
        "event_id": f"tool_{uuid.uuid4().hex}",
        "occurred_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "tool_name": tool_name,
        "provider": provider,
        "operation": operation,
        "resource": resource,
        "status": status,
        "http_status": http_status,
        "duration_ms": duration_ms,
        "payload": payload or {},
    }
    try:
        telemetry_persistence_service.append_external_tool_usage_event(event_payload)
    except Exception:
        return


def _default_official_records(provider: str) -> list[str]:
    links: dict[str, list[str]] = {
        "coherence-internal": [
            "/api/usage",
            "/api/automation/usage",
        ],
        "github": [
            "https://docs.github.com/en/rest/rate-limit/rate-limit",
            "https://docs.github.com/en/rest/billing/billing",
        ],
        "openai": [
            "https://platform.openai.com/docs/api-reference/usage",
            "https://platform.openai.com/docs/api-reference/costs",
            "https://platform.openai.com/docs/api-reference/models/list",
            "https://help.openai.com/en/articles/11369540-using-codex-with-chatgpt",
            "https://openai.com/index/introducing-upgrades-to-codex/",
        ],
        "openai-codex": [
            "https://platform.openai.com/docs/api-reference/models/list",
            "https://help.openai.com/en/articles/11369540-using-codex-with-chatgpt",
            "https://openai.com/index/introducing-upgrades-to-codex/",
        ],
        "claude": [
            "https://docs.anthropic.com/en/api/models-list",
        ],
        "claude-code": [
            "https://docs.anthropic.com/en/api/models-list",
        ],
        "gemini": [
            "https://ai.google.dev/gemini-api/docs/models",
        ],
        "openrouter": [
            "https://openrouter.ai/docs/api-reference/overview",
        ],
        "supabase": [
            "https://supabase.com/docs/reference/api/introduction",
            "https://supabase.com/docs/reference/api/v1-analytics-endpoints-usage-api-counts",
            "https://supabase.com/docs/reference/api/v1-analytics-endpoints-usage-api-requests-count",
        ],
        "db-host": [
            "https://www.postgresql.org/docs/current/monitoring-stats.html",
        ],
    }
    return links.get(provider, [])


def _metric_time_rate(metric: UsageMetric) -> str | None:
    if metric.used <= 0:
        return None
    window = str(metric.window or "").strip().lower()
    denom: float | None = None
    period = ""
    if window == "hourly":
        denom, period = 1.0, "hour"
    elif window == "daily":
        denom, period = 1.0, "day"
    elif window in {"monthly", "rolling_30d"}:
        denom, period = 30.0, "day"
    if not denom or not period:
        return None
    rate = metric.used / denom
    return f"{round(rate, 4)} {metric.unit}/{period}"


def _primary_metric(metrics: list[UsageMetric]) -> UsageMetric | None:
    if not metrics:
        return None
    priority = {
        "runtime_task_runs": 0,
        "tasks_tracked": 1,
        "requests_total": 2,
        "tokens_total": 3,
        "rest_requests": 4,
        "actions_minutes": 5,
        "api_probe": 6,
        "models_visible": 7,
    }
    ordered = sorted(metrics, key=lambda item: priority.get(item.id, 20))
    return ordered[0] if ordered else metrics[0]


def _summary_metric(metrics: list[UsageMetric]) -> UsageMetric | None:
    if not metrics:
        return None
    limited = [metric for metric in metrics if metric.limit is not None and float(metric.limit or 0.0) > 0.0]
    if limited:
        priority = {
            "codex_provider_window_primary": 0,
            "codex_provider_window_secondary": 1,
            "codex_subscription_5h": 2,
            "db_host_egress_monthly_estimated": 3,
            "db_host_window_5h": 4,
            "cursor_subscription_8h": 5,
            "rest_requests": 6,
            "codex_subscription_week": 7,
            "db_host_window_week": 8,
            "cursor_subscription_week": 9,
        }
        validation_priority = {"validated": 0, "derived": 1, "inferred": 1, "unknown": 2}
        ordered = sorted(
            limited,
            key=lambda item: (
                validation_priority.get(str(item.validation_state or "unknown").strip().lower(), 2),
                priority.get(item.id, 20),
            ),
        )
        return ordered[0] if ordered else limited[0]
    return _primary_metric(metrics)


def _metric_quality_rank(metric: UsageMetric) -> tuple[int, int, int, int]:
    validation_priority = {"validated": 0, "derived": 1, "inferred": 1, "unknown": 2}
    validation_state = str(metric.validation_state or "unknown").strip().lower()
    has_remaining = 0 if metric.remaining is not None else 1
    has_limit = 0 if (metric.limit is not None and float(metric.limit or 0.0) > 0.0) else 1
    return (
        validation_priority.get(validation_state, 2),
        has_remaining,
        has_limit,
        -int(float(metric.used or 0.0) > 0.0),
    )


def _merge_metric_rows(base: list[UsageMetric], incoming: list[UsageMetric]) -> list[UsageMetric]:
    merged: dict[tuple[str, str, str], UsageMetric] = {}
    order: list[tuple[str, str, str]] = []
    for metric in [*base, *incoming]:
        key = (metric.id, metric.unit, str(metric.window or ""))
        existing = merged.get(key)
        if existing is None:
            merged[key] = metric
            order.append(key)
            continue
        if _metric_quality_rank(metric) < _metric_quality_rank(existing):
            merged[key] = metric
    return [merged[key] for key in order]


def _data_source_rank(source: str) -> int:
    priority = {
        "provider_api": 0,
        "provider_cli": 1,
        "runtime_events": 2,
        "configuration_only": 3,
        "unknown": 4,
    }
    return priority.get(str(source or "").strip().lower(), 4)


def _status_rank(status: str) -> int:
    priority = {"ok": 0, "degraded": 1, "unavailable": 2}
    return priority.get(str(status or "").strip().lower(), 2)


def _normalize_usage_row_status(snapshot: ProviderUsageSnapshot) -> ProviderUsageSnapshot:
    if snapshot.status != "degraded":
        return snapshot
    has_signal = any(
        (
            float(metric.used or 0.0) > 0.0
            or metric.remaining is not None
            or (metric.limit is not None and float(metric.limit or 0.0) > 0.0)
        )
        for metric in snapshot.metrics
    )
    if has_signal:
        snapshot.status = "ok"
        snapshot.notes = list(dict.fromkeys([*snapshot.notes, "status_normalized_from_degraded:usage_signal_present"]))
    else:
        snapshot.status = "unavailable"
        snapshot.notes = list(dict.fromkeys([*snapshot.notes, "status_normalized_from_degraded:no_usage_signal"]))
    return snapshot


def _merge_provider_snapshot_family(
    base: ProviderUsageSnapshot,
    incoming: ProviderUsageSnapshot,
    *,
    family: str,
) -> ProviderUsageSnapshot:
    base.provider = family
    base.metrics = _merge_metric_rows(base.metrics, incoming.metrics)
    base.notes = list(dict.fromkeys([*base.notes, *incoming.notes]))
    base.official_records = list(dict.fromkeys([*base.official_records, *incoming.official_records]))
    if _status_rank(incoming.status) < _status_rank(base.status):
        base.status = incoming.status
    if _data_source_rank(incoming.data_source) < _data_source_rank(base.data_source):
        base.data_source = incoming.data_source
    if incoming.cost_usd is not None:
        base.cost_usd = max(float(base.cost_usd or 0.0), float(incoming.cost_usd))
    if incoming.capacity_tasks_per_day is not None:
        base.capacity_tasks_per_day = max(
            float(base.capacity_tasks_per_day or 0.0),
            float(incoming.capacity_tasks_per_day),
        )
    if incoming.collected_at > base.collected_at:
        base.collected_at = incoming.collected_at
    for key, value in incoming.raw.items():
        if key not in base.raw:
            base.raw[key] = value
    return _normalize_usage_row_status(_finalize_snapshot(base))


def coalesce_usage_overview_families(overview: ProviderUsageOverview) -> ProviderUsageOverview:
    grouped: dict[str, ProviderUsageSnapshot] = {}
    order: list[str] = []
    for row in overview.providers:
        family = _provider_family_name(row.provider)
        if not family:
            continue
        candidate = ProviderUsageSnapshot(**row.model_dump(mode="json"))
        candidate.provider = family
        existing = grouped.get(family)
        if existing is None:
            grouped[family] = _normalize_usage_row_status(_finalize_snapshot(candidate))
            order.append(family)
            continue
        grouped[family] = _merge_provider_snapshot_family(existing, candidate, family=family)

    merged = [grouped[name] for name in order]
    unavailable = sorted({row.provider for row in merged if row.status != "ok"})
    return ProviderUsageOverview(
        generated_at=overview.generated_at,
        providers=merged,
        unavailable_providers=unavailable,
        tracked_providers=len(merged),
        limit_coverage=dict(overview.limit_coverage),
    )


def _finalize_snapshot(snapshot: ProviderUsageSnapshot) -> ProviderUsageSnapshot:
    primary_metric = _primary_metric(snapshot.metrics)
    summary_metric = _summary_metric(snapshot.metrics)
    current_metric = primary_metric or summary_metric
    if current_metric:
        snapshot.actual_current_usage = current_metric.used
        snapshot.actual_current_usage_unit = current_metric.unit
        snapshot.usage_per_time = _metric_time_rate(current_metric)
    remaining_metric = summary_metric or primary_metric
    if remaining_metric:
        snapshot.usage_remaining = remaining_metric.remaining
        snapshot.usage_remaining_unit = (
            remaining_metric.unit if remaining_metric.remaining is not None else None
        )

    official_records = list(snapshot.official_records)
    raw_urls = [
        str(value).strip()
        for key, value in snapshot.raw.items()
        if key.endswith("_url") and isinstance(value, str) and str(value).strip()
    ]
    official_records.extend(raw_urls)
    official_records.extend(_default_official_records(snapshot.provider))
    snapshot.official_records = list(dict.fromkeys(official_records))

    if snapshot.data_source == "unknown":
        configured_keys = snapshot.raw.get("configured_env_keys")
        if snapshot.provider == "coherence-internal":
            snapshot.data_source = "runtime_events"
        elif (
            isinstance(configured_keys, list)
            and any(str(item) == "gh_auth" for item in configured_keys)
        ):
            snapshot.data_source = "provider_cli"
        elif any(metric.id == "runtime_task_runs" for metric in snapshot.metrics):
            snapshot.data_source = "runtime_events"
        elif raw_urls or any(metric.id in {"api_probe", "rest_requests", "requests_total"} for metric in snapshot.metrics):
            snapshot.data_source = "provider_api"
        elif isinstance(configured_keys, list):
            snapshot.data_source = "configuration_only"
    return snapshot


def _env_present(name: str) -> bool:
    return bool(str(os.getenv(name, "")).strip())


def _cli_ok(command: list[str]) -> bool:
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            text=True,
            timeout=8,
        )
    except Exception:
        return False
    return completed.returncode == 0


def _cli_output(command: list[str]) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            text=True,
            timeout=8,
        )
    except Exception as exc:
        return False, str(exc)
    output = (completed.stdout or completed.stderr or "").strip()
    return completed.returncode == 0, output


def _gh_auth_available() -> bool:
    if shutil.which("gh") is None:
        return False
    return _cli_ok(["gh", "auth", "status"])


def _abs_expanded_path(path: str) -> str:
    value = str(path or "").strip()
    if not value:
        return ""
    return str(Path(value).expanduser().resolve())


def _codex_oauth_session_candidates() -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()

    def _append(path: str) -> None:
        candidate = _abs_expanded_path(path)
        if not candidate:
            return
        if candidate in seen:
            return
        seen.add(candidate)
        candidates.append(candidate)

    explicit_session_file = str(os.getenv("AGENT_CODEX_OAUTH_SESSION_FILE", "")).strip()
    if explicit_session_file:
        _append(explicit_session_file)

    codex_home = str(os.getenv("AGENT_CODEX_HOME", "")).strip() or str(os.getenv("CODEX_HOME", "")).strip()
    if codex_home:
        _append(os.path.join(codex_home, "auth.json"))
        _append(os.path.join(codex_home, "oauth.json"))
        _append(os.path.join(codex_home, "credentials.json"))

    home = str(os.getenv("HOME", "")).strip()
    if home:
        _append(os.path.join(home, ".codex", "auth.json"))
        _append(os.path.join(home, ".codex", "oauth.json"))
        _append(os.path.join(home, ".codex", "credentials.json"))
        _append(os.path.join(home, ".config", "codex", "auth.json"))
        _append(os.path.join(home, ".config", "codex", "oauth.json"))

    return candidates


def _codex_oauth_available() -> tuple[bool, str]:
    candidates = _codex_oauth_session_candidates()
    for candidate in candidates:
        try:
            if os.path.isfile(candidate) and os.path.getsize(candidate) > 0:
                return True, f"session_file:{candidate}"
        except OSError:
            continue

    if shutil.which("codex") is not None:
        if _cli_ok(["codex", "login", "status"]):
            return True, "codex_login_status"
        if _cli_ok(["codex", "auth", "status"]):
            return True, "codex_auth_status"

    if candidates:
        return False, f"missing_session_file:{candidates[0]}"
    return False, "missing_codex_oauth_session"


def _cursor_cli_about_context() -> dict[str, Any]:
    now = time.time()
    cached_payload = _CURSOR_CLI_CONTEXT_CACHE.get("payload")
    if isinstance(cached_payload, dict) and float(_CURSOR_CLI_CONTEXT_CACHE.get("expires_at") or 0.0) > now:
        return dict(cached_payload)

    if shutil.which("agent") is None:
        payload = {"cli_available": False, "logged_in": False, "tier": ""}
        _CURSOR_CLI_CONTEXT_CACHE["payload"] = dict(payload)
        _CURSOR_CLI_CONTEXT_CACHE["expires_at"] = now + 20.0
        return payload

    status_ok, status_detail = _cli_output(["agent", "status"])
    _, about_detail = _cli_output(["agent", "about"])
    output = f"{status_detail}\n{about_detail}".strip()
    normalized = output.lower()

    tier = ""
    for line in output.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key_clean = key.strip().lower()
        value_clean = value.strip().lower()
        if key_clean in {"plan", "subscription", "subscription type"} and value_clean:
            tier = value_clean.replace(" ", "_")
            break
    if not tier:
        for candidate in ("pro_plus", "pro plus", "pro", "free"):
            if candidate in normalized:
                tier = candidate.replace(" ", "_")
                break

    email = ""
    for line in output.splitlines():
        if "@" not in line:
            continue
        token = line.split()[-1].strip()
        if "@" in token:
            email = token
            break

    payload = {
        "cli_available": True,
        "logged_in": bool(status_ok and ("logged in" in normalized or "authenticated" in normalized)),
        "tier": tier,
        "email": email,
        "detail": _truncate_text(output, max_len=240),
    }
    _CURSOR_CLI_CONTEXT_CACHE["payload"] = dict(payload)
    _CURSOR_CLI_CONTEXT_CACHE["expires_at"] = now + 20.0
    return payload


def _cursor_subscription_limits() -> tuple[int, int, str, str]:
    about = _cursor_cli_about_context()
    tier = str(about.get("tier") or "").strip().lower().replace("-", "_")
    if not tier:
        tier = str(os.getenv("CURSOR_SUBSCRIPTION_TIER", "pro")).strip().lower().replace("-", "_")
    limits = _CURSOR_SUBSCRIPTION_LIMITS_BY_TIER.get(tier) if tier else None
    if limits is None:
        tier = "pro"
        limits = _CURSOR_SUBSCRIPTION_LIMITS_BY_TIER[tier]
    return int(limits[0]), int(limits[1]), "cursor_subscription_window_policy", tier


def _claude_cli_auth_context() -> dict[str, Any]:
    now = time.time()
    cached_payload = _CLAUDE_CLI_CONTEXT_CACHE.get("payload")
    if isinstance(cached_payload, dict) and float(_CLAUDE_CLI_CONTEXT_CACHE.get("expires_at") or 0.0) > now:
        return dict(cached_payload)

    if not _claude_code_cli_available():
        payload = {"cli_available": False, "logged_in": False, "subscription_type": ""}
        _CLAUDE_CLI_CONTEXT_CACHE["payload"] = dict(payload)
        _CLAUDE_CLI_CONTEXT_CACHE["expires_at"] = now + 20.0
        return payload
    try:
        result = subprocess.run(
            ["claude", "auth", "status", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            text=True,
            timeout=8,
            env={**os.environ, "CLAUDECODE": ""},
        )
    except Exception:
        payload = {"cli_available": True, "logged_in": False, "subscription_type": ""}
        _CLAUDE_CLI_CONTEXT_CACHE["payload"] = dict(payload)
        _CLAUDE_CLI_CONTEXT_CACHE["expires_at"] = now + 20.0
        return payload
    if result.returncode != 0:
        payload = {"cli_available": True, "logged_in": False, "subscription_type": ""}
        _CLAUDE_CLI_CONTEXT_CACHE["payload"] = dict(payload)
        _CLAUDE_CLI_CONTEXT_CACHE["expires_at"] = now + 20.0
        return payload
    try:
        payload = json.loads(result.stdout.strip())
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    out = {
        "cli_available": True,
        "logged_in": bool(payload.get("loggedIn")),
        "subscription_type": str(payload.get("subscriptionType") or "").strip().lower(),
        "auth_method": str(payload.get("authMethod") or "").strip(),
        "api_provider": str(payload.get("apiProvider") or "").strip(),
    }
    _CLAUDE_CLI_CONTEXT_CACHE["payload"] = dict(out)
    _CLAUDE_CLI_CONTEXT_CACHE["expires_at"] = now + 20.0
    return out


def _claude_subscription_limits() -> tuple[int, int, str, str]:
    auth = _claude_cli_auth_context()
    tier = str(auth.get("subscription_type") or "").strip().lower().replace("-", "_")
    if not tier:
        tier = str(os.getenv("CLAUDE_SUBSCRIPTION_TIER", "pro")).strip().lower().replace("-", "_")
    limits = _CLAUDE_SUBSCRIPTION_LIMITS_BY_TIER.get(tier) if tier else None
    if limits is None:
        tier = "pro"
        limits = _CLAUDE_SUBSCRIPTION_LIMITS_BY_TIER[tier]
    return int(limits[0]), int(limits[1]), "claude_subscription_window_policy", tier


def _configured_env_status(provider: str) -> tuple[bool, list[str], list[str]]:
    rule = _PROVIDER_CONFIG_RULES.get(provider, {})
    all_of = [str(item) for item in (rule.get("all_of") or [])]
    any_of = [str(item) for item in (rule.get("any_of") or [])]
    present = [name for name in all_of + any_of if _env_present(name)]

    missing: list[str] = []
    configured = True
    if all_of:
        missing.extend([name for name in all_of if not _env_present(name)])
        configured = configured and len(missing) == 0
    if any_of:
        any_present = any(_env_present(name) for name in any_of)
        if not any_present:
            missing.append(f"one_of({','.join(any_of)})")
        configured = configured and any_present
    return configured, missing, present


def _configured_status(provider: str) -> tuple[bool, list[str], list[str], list[str]]:
    provider_name = _normalize_provider_name(provider)
    active_counts = _active_provider_usage_counts()
    active_runs = int(active_counts.get(provider_name, 0))
    notes: list[str] = []

    if provider_name in {"openai", "claude", "cursor", "gemini"}:
        present: list[str] = ["subscription_window_mode"]
        if active_runs > 0:
            notes.append(f"{provider_name} observed in runtime usage; treating as configured by active execution context.")
        if provider_name == "openai":
            oauth_ok, oauth_detail = _codex_oauth_available()
            if oauth_ok:
                notes.append(f"Codex OAuth session detected ({oauth_detail}).")
                present.append("codex_oauth_session")
        if provider_name == "claude":
            auth = _claude_cli_auth_context()
            if bool(auth.get("logged_in")):
                auth_method = str(auth.get("auth_method") or "cli_session").strip()
                notes.append(f"Claude CLI session detected ({auth_method}).")
                present.append("claude_cli_session")
        if provider_name == "cursor":
            about = _cursor_cli_about_context()
            if bool(about.get("logged_in")):
                notes.append("Cursor CLI session detected.")
                present.append("cursor_cli_session")
        notes.append("subscription_window_mode_active")
        return True, [], list(dict.fromkeys(present)), list(dict.fromkeys(notes))

    configured, missing, present = _configured_env_status(provider_name)
    if configured:
        return configured, missing, present, notes

    if provider_name == "github" and _gh_auth_available():
        return True, [], ["gh_auth"], ["Configured via gh CLI auth session."]
    if provider_name == "codex" and active_runs > 0:
        openai_key = bool(
            os.getenv("OPENAI_ADMIN_API_KEY", "").strip()
            or os.getenv("OPENAI_API_KEY", "").strip()
        )
        codex_active = int(active_counts.get("openai", 0)) > 0
        if openai_key or codex_active:
            notes.append(
                "Codex observed with OpenAI execution context; treating as configured for runtime validation."
            )
            return True, [], present, notes

    return configured, missing, present, notes


def _required_providers_from_env() -> list[str]:
    raw = os.getenv("AUTOMATION_REQUIRED_PROVIDERS", ",".join(_DEFAULT_REQUIRED_PROVIDERS))
    out = _dedupe_preserve_order(
        [
            _provider_family_name(item)
            for item in str(raw).split(",")
            if _provider_family_name(item) and _provider_family_name(item) != "coherence-internal"
        ]
    )
    for provider in _DEFAULT_REQUIRED_PROVIDERS:
        normalized = _provider_family_name(provider)
        if normalized and normalized not in out:
            out.append(normalized)
    active_counts = _coalesce_usage_counts_by_family(_active_provider_usage_counts())
    for provider in _OPTIONAL_REQUIRED_PROVIDER_CANDIDATES:
        normalized = _provider_family_name(provider)
        if not normalized:
            continue
        if normalized in out:
            continue
        configured_by_env, _missing, _present = _configured_env_status(normalized)
        runtime_active = int(active_counts.get(normalized, 0)) > 0
        if configured_by_env or runtime_active:
            out.append(normalized)
    return out if out else list(_DEFAULT_REQUIRED_PROVIDERS)


def _explicit_required_internal_providers_from_env() -> list[str]:
    raw = os.getenv("AUTOMATION_REQUIRED_PROVIDERS", "")
    return _dedupe_preserve_order(
        [
            normalized
            for item in str(raw).split(",")
            if (normalized := _provider_family_name(item)) == "coherence-internal"
        ]
    )


def _validation_required_providers_from_env() -> list[str]:
    raw = os.getenv(
        "AUTOMATION_PROVIDER_VALIDATION_REQUIRED",
        ",".join(_DEFAULT_PROVIDER_VALIDATION_REQUIRED),
    )
    out = [
        _normalize_provider_name(item)
        for item in str(raw).split(",")
        if str(item).strip()
    ]
    return out if out else list(_DEFAULT_PROVIDER_VALIDATION_REQUIRED)


def _env_truthy(name: str, default: bool = False) -> bool:
    raw = str(os.getenv(name, "1" if default else "0")).strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _supabase_tracking_enabled() -> bool:
    return _env_truthy("AUTOMATION_TRACK_SUPABASE", default=False)


def _infer_provider_from_model(model_name: str) -> str:
    model = model_name.strip().lower()
    if not model:
        return ""
    if model.startswith("gemini/") or "gemini" in model:
        return "gemini"
    if "codex" in model:
        return "openai"
    if model.startswith("cursor/"):
        return "cursor"
    if model.startswith("openrouter/") or "openrouter" in model:
        return "openrouter"
    if "claude" in model:
        return "claude"
    if model.startswith(("gpt", "o1", "o3", "o4")) or model.startswith("openai/"):
        return "openai"
    return ""


def _cached_usage_summary(*, force_refresh: bool = False, warm_if_missing: bool = True) -> dict[str, Any]:
    now = time.time()
    ttl = _usage_summary_cache_ttl_seconds()
    cached_summary = _USAGE_SUMMARY_CACHE.get("summary")
    if (
        not force_refresh
        and ttl > 0
        and isinstance(cached_summary, dict)
        and float(_USAGE_SUMMARY_CACHE.get("expires_at") or 0.0) > now
    ):
        return dict(cached_summary)

    if not warm_if_missing and isinstance(cached_summary, dict):
        return dict(cached_summary)
    if not warm_if_missing:
        return {}

    usage = agent_service.get_usage_summary()
    normalized = usage if isinstance(usage, dict) else {}
    _USAGE_SUMMARY_CACHE["summary"] = normalized
    _USAGE_SUMMARY_CACHE["expires_at"] = now + ttl
    return dict(normalized)


def _active_provider_usage_counts(*, warm_if_missing: bool = True) -> dict[str, int]:
    usage = _cached_usage_summary(warm_if_missing=warm_if_missing)
    by_model = usage.get("by_model") if isinstance(usage, dict) else {}
    execution = usage.get("execution") if isinstance(usage, dict) else {}
    by_executor = execution.get("by_executor") if isinstance(execution, dict) else {}
    by_agent = execution.get("by_agent") if isinstance(execution, dict) else {}
    recent_runs = execution.get("recent_runs") if isinstance(execution, dict) else {}

    counts: dict[str, int] = {}

    model_rows = by_model if isinstance(by_model, dict) else {}
    for model_name, row in model_rows.items():
        provider = _infer_provider_from_model(str(model_name))
        if not provider:
            continue
        row_count = row.get("count") if isinstance(row, dict) else 0
        try:
            value = int(float(row_count or 0))
        except Exception:
            value = 0
        if value > 0:
            counts[provider] = counts.get(provider, 0) + value

    executor_rows = by_executor if isinstance(by_executor, dict) else {}
    executor_provider_map = {
        "cursor": "cursor",
        "gemini": "gemini",
        "codex": "openai",
        "openrouter": "openrouter",
        "claude": "claude-code",
    }
    for executor_name, row in executor_rows.items():
        provider = executor_provider_map.get(str(executor_name).strip().lower(), "")
        if not provider:
            continue
        row_count = row.get("count") if isinstance(row, dict) else 0
        try:
            value = int(float(row_count or 0))
        except Exception:
            value = 0
        if value > 0:
            counts[provider] = max(counts.get(provider, 0), value)

    agent_rows = by_agent if isinstance(by_agent, dict) else {}
    for agent_name, row in agent_rows.items():
        agent = str(agent_name).strip().lower()
        provider = ""
        if agent.startswith("openai-codex"):
            provider = "openai"
        elif agent.startswith("claude"):
            provider = "claude"
        if not provider:
            continue
        row_count = row.get("count") if isinstance(row, dict) else 0
        try:
            value = int(float(row_count or 0))
        except Exception:
            value = 0
        if value > 0:
            counts[provider] = max(counts.get(provider, 0), value)

    recent_rows = recent_runs if isinstance(recent_runs, list) else []
    for row in recent_rows:
        if not isinstance(row, dict):
            continue
        provider = _normalize_provider_name(str(row.get("provider") or ""))
        if not provider:
            continue
        counts[provider] = counts.get(provider, 0) + 1

    normalized_counts: dict[str, int] = {}
    for provider_name, value in counts.items():
        canonical = _normalize_provider_name(provider_name)
        if not canonical or value <= 0:
            continue
        normalized_counts[canonical] = max(normalized_counts.get(canonical, 0), int(value))

    return normalized_counts


def _coalesce_usage_counts_by_family(counts: dict[str, int]) -> dict[str, int]:
    coalesced: dict[str, int] = {}
    for provider_name, value in counts.items():
        family = _provider_family_name(provider_name)
        if not family:
            continue
        try:
            numeric = int(value)
        except Exception:
            continue
        if numeric <= 0:
            continue
        coalesced[family] = max(coalesced.get(family, 0), numeric)
    return coalesced


def _int_env(name: str, default: int = 0) -> int:
    raw = str(os.getenv(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _coerce_nonnegative_int(value: Any, *, default: int = 0) -> int:
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return default


def _runtime_events_within_window(
    *,
    window_seconds: int,
    source: str | None = None,
    limit: int = 1500,
) -> list[Any]:
    normalized_window = max(60, int(window_seconds))
    normalized_limit = max(1, min(int(limit), _runtime_event_scan_limit()))
    normalized_source = source if isinstance(source, str) and source.strip() else None
    cache_ttl = _runtime_events_cache_ttl_seconds()
    cache_key = (normalized_window, normalized_source, normalized_limit)
    now = time.time()

    if cache_ttl > 0:
        cached = _RUNTIME_EVENTS_WINDOW_CACHE.get(cache_key)
        if cached and float(cached.get("expires_at") or 0.0) > now:
            events = cached.get("events")
            if isinstance(events, list):
                return events

    cutoff = datetime.now(timezone.utc) - timedelta(seconds=normalized_window)
    try:
        from app.services import runtime_service

        events = runtime_service.list_events(
            limit=normalized_limit,
            since=cutoff,
            source=normalized_source,
        )
    except Exception:
        events = []

    if cache_ttl > 0:
        _RUNTIME_EVENTS_WINDOW_CACHE[cache_key] = {
            "expires_at": now + cache_ttl,
            "events": events,
        }
        # Keep cache bounded to avoid unbounded growth on variable windows.
        if len(_RUNTIME_EVENTS_WINDOW_CACHE) > 48:
            stale_keys = [
                key
                for key, row in _RUNTIME_EVENTS_WINDOW_CACHE.items()
                if float(row.get("expires_at") or 0.0) <= now
            ]
            for key in stale_keys[:24]:
                _RUNTIME_EVENTS_WINDOW_CACHE.pop(key, None)
            if len(_RUNTIME_EVENTS_WINDOW_CACHE) > 48:
                oldest = sorted(
                    _RUNTIME_EVENTS_WINDOW_CACHE.items(),
                    key=lambda item: float(item[1].get("expires_at") or 0.0),
                )
                for key, _row in oldest[: len(_RUNTIME_EVENTS_WINDOW_CACHE) - 48]:
                    _RUNTIME_EVENTS_WINDOW_CACHE.pop(key, None)
    return events


def _worker_provider_window_counts(window_seconds: int) -> dict[str, int]:
    normalized_window = max(60, int(window_seconds))
    normalized_limit = _runtime_event_scan_limit()
    cache_key = (normalized_window, normalized_limit)
    cache_ttl = _runtime_events_cache_ttl_seconds()
    now = time.time()

    if cache_ttl > 0:
        cached = _WORKER_PROVIDER_WINDOW_COUNTS_CACHE.get(cache_key)
        if cached and float(cached.get("expires_at") or 0.0) > now:
            counts = cached.get("counts")
            if isinstance(counts, dict):
                return {
                    str(key): int(value)
                    for key, value in counts.items()
                }

    events = _runtime_events_within_window(
        window_seconds=normalized_window,
        source="worker",
        limit=normalized_limit,
    )
    counts = {
        "cursor": 0,
        "claude": 0,
        "openai": 0,
        "gemini": 0,
    }

    for event in events:
        endpoint = str(getattr(event, "endpoint", "") or "").strip().lower()
        metadata = getattr(event, "metadata", {}) or {}
        if not isinstance(metadata, dict):
            continue

        executor = str(metadata.get("executor") or "").strip().lower()
        provider = _normalize_provider_name(str(metadata.get("provider") or ""))
        model = str(metadata.get("model") or "").strip().lower()
        agent_id = str(metadata.get("agent_id") or "").strip().lower()
        repeatable_tool_call = str(metadata.get("repeatable_tool_call") or "").strip().lower()
        is_codex = bool(metadata.get("is_openai_codex"))

        if executor == "cursor" or provider == "cursor" or model.startswith("cursor/"):
            counts["cursor"] += 1

        if (
            executor == "claude"
            or provider in {"claude", "claude-code"}
            or "claude" in model
            or agent_id.startswith("claude")
        ):
            counts["claude"] += 1

        if (
            executor == "gemini"
            or provider == "gemini"
            or model.startswith("gemini/")
            or "gemini" in model
        ):
            counts["gemini"] += 1

        if endpoint in {
            "/tool:agent-task-completion",
            "tool:agent-task-completion",
            "/tool:agent-task-execution-summary",
            "tool:agent-task-execution-summary",
        }:
            continue
        if is_codex:
            counts["openai"] += 1
            continue
        if provider == "openai" and (
            "codex" in model
            or "openai-codex" in agent_id
            or repeatable_tool_call.startswith("codex ")
        ):
            counts["openai"] += 1
            continue
        if "codex" in model and (executor == "codex" or "openai-codex" in agent_id):
            counts["openai"] += 1

    if cache_ttl > 0:
        _WORKER_PROVIDER_WINDOW_COUNTS_CACHE[cache_key] = {
            "expires_at": now + cache_ttl,
            "counts": dict(counts),
        }
        if len(_WORKER_PROVIDER_WINDOW_COUNTS_CACHE) > 32:
            stale_keys = [
                key
                for key, row in _WORKER_PROVIDER_WINDOW_COUNTS_CACHE.items()
                if float(row.get("expires_at") or 0.0) <= now
            ]
            for key in stale_keys[:16]:
                _WORKER_PROVIDER_WINDOW_COUNTS_CACHE.pop(key, None)
    return counts


def _active_provider_usage_counts_with_cache_policy(*, warm_if_missing: bool = True) -> dict[str, int]:
    try:
        return _active_provider_usage_counts(warm_if_missing=warm_if_missing)
    except TypeError:
        return _active_provider_usage_counts()


def _cursor_events_within_window(window_seconds: int) -> int:
    return int(_worker_provider_window_counts(window_seconds).get("cursor", 0))


def _claude_events_within_window(window_seconds: int) -> int:
    return int(_worker_provider_window_counts(window_seconds).get("claude", 0))


def _codex_events_within_window(window_seconds: int) -> int:
    return int(_worker_provider_window_counts(window_seconds).get("openai", 0))


def _gemini_events_within_window(window_seconds: int) -> int:
    return int(_worker_provider_window_counts(window_seconds).get("gemini", 0))


def _openai_subscription_limits() -> tuple[int, int, str]:
    # Canonical paid-provider policy windows for Codex/OpenAI routing.
    limit_8h = max(1, _int_env("PAID_TOOL_8H_LIMIT", 300))
    limit_week = max(1, _int_env("PAID_TOOL_WEEK_LIMIT", 2200))
    return limit_8h, limit_week, "paid_tool_window_policy"


def _gemini_subscription_limits() -> tuple[int, int, str, str]:
    tier = str(os.getenv("GEMINI_SUBSCRIPTION_TIER", "pro")).strip().lower().replace("-", "_")
    limits = _GEMINI_SUBSCRIPTION_LIMITS_BY_TIER.get(tier)
    if limits is None:
        tier = "pro"
        limits = _GEMINI_SUBSCRIPTION_LIMITS_BY_TIER[tier]
    return int(limits[0]), int(limits[1]), "gemini_subscription_window_policy", tier


def _subscription_window_metrics(
    *,
    provider: str,
    label: str,
    limit_8h: int,
    limit_week: int,
    used_8h: int,
    used_week: int,
    source: str,
) -> list[UsageMetric]:
    if limit_8h <= 0 or limit_week <= 0:
        return []
    normalized_source = str(source or "").strip()
    validation_state = "validated"
    evidence_source = (
        "runner_provider_telemetry"
        if normalized_source == "runner_provider_telemetry"
        else "runtime_events+subscription_policy"
    )
    return [
        _metric(
            id=f"{provider}_subscription_8h",
            label=f"{label} subscription runs (8h)",
            unit="requests",
            used=float(min(used_8h, limit_8h)),
            remaining=float(max(0, limit_8h - used_8h)),
            limit=float(limit_8h),
            window="8h",
            validation_state=validation_state,
            validation_detail=(
                "Validated subscription-window usage from runtime events against "
                f"{normalized_source or 'subscription_policy'} limits."
            ),
            evidence_source=evidence_source,
        ),
        _metric(
            id=f"{provider}_subscription_week",
            label=f"{label} subscription runs (7d)",
            unit="requests",
            used=float(min(used_week, limit_week)),
            remaining=float(max(0, limit_week - used_week)),
            limit=float(limit_week),
            window="7d",
            validation_state=validation_state,
            validation_detail=(
                "Validated subscription-window usage from runtime events against "
                f"{normalized_source or 'subscription_policy'} limits."
            ),
            evidence_source=evidence_source,
        ),
    ]


def _build_cursor_snapshot() -> ProviderUsageSnapshot:
    _configured, _missing, present, derived_notes = _configured_status("cursor")
    limit_8h, limit_week, limit_source, limit_tier = _cursor_subscription_limits()
    used_8h = _cursor_events_within_window(8 * 60 * 60)
    used_week = _cursor_events_within_window(7 * 24 * 60 * 60)
    metrics = _subscription_window_metrics(
        provider="cursor",
        label="Cursor",
        limit_8h=limit_8h,
        limit_week=limit_week,
        used_8h=used_8h,
        used_week=used_week,
        source=(limit_source or "cursor_subscription_window_policy"),
    )
    notes: list[str] = [*derived_notes, "subscription_window_mode_active"]
    if limit_source:
        notes.append(f"cursor_limit_source={limit_source}")
    if limit_tier:
        notes.append(f"cursor_subscription_tier={limit_tier}")
    active_runs = int(_active_provider_usage_counts().get("cursor", 0))
    if active_runs > 0:
        metrics.append(
            _metric(
                id="runtime_task_runs",
                label="Runtime task runs",
                unit="tasks",
                used=float(active_runs),
                window="rolling",
                validation_state="derived",
                validation_detail="Derived from runtime telemetry events; not a provider-reported quota value.",
                evidence_source="runtime_events",
            )
        )
    return ProviderUsageSnapshot(
        id=f"provider_cursor_{int(time.time())}",
        provider="cursor",
        kind="custom",
        status="ok",
        data_source="runtime_events",
        metrics=metrics,
        notes=list(dict.fromkeys(notes)),
        raw={
            "configured_signals": present,
            "limits": {
                "cursor_subscription_8h_limit": limit_8h,
                "cursor_subscription_week_limit": limit_week,
                "cursor_limit_source": limit_source,
                "cursor_subscription_tier": limit_tier,
            },
        },
    )


def _build_internal_snapshot() -> ProviderUsageSnapshot:
    usage = agent_service.get_usage_summary()
    execution = usage.get("execution") if isinstance(usage.get("execution"), dict) else {}
    host_runner = usage.get("host_runner") if isinstance(usage.get("host_runner"), dict) else {}

    tracked_runs = float(execution.get("tracked_runs") or 0.0)
    failed_runs = float(execution.get("failed_runs") or 0.0)
    success_runs = float(execution.get("success_runs") or max(0.0, tracked_runs - failed_runs))
    untracked_tasks = float(
        ((execution.get("coverage") or {}).get("completed_or_failed_tasks") or 0.0)
        - ((execution.get("coverage") or {}).get("tracked_task_runs") or 0.0)
    )
    if untracked_tasks < 0:
        untracked_tasks = 0.0
    success_rate = float(execution.get("success_rate") or 0.0)

    metrics = [
        _metric(id="tasks_tracked", label="Tracked task runs", unit="tasks", used=tracked_runs, window="rolling"),
        _metric(id="tasks_failed", label="Failed task runs", unit="tasks", used=failed_runs, window="rolling"),
        _metric(id="tasks_untracked", label="Completed/failed tasks without usage", unit="tasks", used=untracked_tasks, window="rolling"),
    ]
    host_total = float(host_runner.get("total_runs") or 0.0)
    host_failed = float(host_runner.get("failed_runs") or 0.0)
    if host_total > 0:
        metrics.append(
            _metric(
                id="host_runner_tasks_24h",
                label="Host-runner task runs (24h)",
                unit="tasks",
                used=host_total,
                window="daily",
            )
        )
    if host_failed > 0:
        metrics.append(
            _metric(
                id="host_runner_failed_24h",
                label="Host-runner failed tasks (24h)",
                unit="tasks",
                used=host_failed,
                window="daily",
            )
        )
    notes = [f"Execution success rate {round(success_rate * 100.0, 2)}%"]

    return ProviderUsageSnapshot(
        id=f"provider_internal_{int(time.time())}",
        provider="coherence-internal",
        kind="internal",
        status="ok",
        data_source="runtime_events",
        metrics=metrics,
        capacity_tasks_per_day=max(0.0, success_runs * 24.0),
        notes=notes,
        raw={"execution": execution},
    )


def _github_billing_url(owner: str, scope: str) -> str:
    if scope == "user":
        return f"https://api.github.com/users/{owner}/settings/billing/actions"
    return f"https://api.github.com/orgs/{owner}/settings/billing/actions"


def _build_github_snapshot() -> ProviderUsageSnapshot:
    token = os.getenv("GITHUB_TOKEN", "").strip() or os.getenv("GH_TOKEN", "").strip()
    owner = os.getenv("GITHUB_BILLING_OWNER", "").strip()
    scope = os.getenv("GITHUB_BILLING_SCOPE", "org").strip().lower()
    if not token:
        return ProviderUsageSnapshot(
            id=f"provider_github_{int(time.time())}",
            provider="github",
            kind="github",
            status="unavailable",
            data_source="configuration_only",
            notes=["Set GITHUB_TOKEN (or GH_TOKEN) to enable GitHub usage data."],
        )

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    billing_payload: dict[str, Any] = {}
    rate_payload: dict[str, Any] = {}
    billing_error = None
    rate_error = None
    billing_url = ""

    if owner and scope in {"org", "user"}:
        billing_url = _github_billing_url(owner=owner, scope=scope)
        try:
            with httpx.Client(timeout=8.0, headers=headers) as client:
                response = client.get(billing_url)
                response.raise_for_status()
                billing_payload = response.json()
        except Exception as exc:
            billing_error = str(exc)
    else:
        billing_error = "billing_owner_or_scope_not_configured"

    try:
        with httpx.Client(timeout=8.0, headers=headers) as client:
            response = client.get("https://api.github.com/rate_limit")
            response.raise_for_status()
            rate_payload = response.json() if isinstance(response.json(), dict) else {}
    except Exception as exc:
        rate_error = str(exc)

    if rate_error:
        return ProviderUsageSnapshot(
            id=f"provider_github_{int(time.time())}",
            provider="github",
            kind="github",
            status="degraded",
            data_source="provider_api",
            notes=[f"GitHub rate-limit probe failed: {rate_error}"],
            raw={"rate_limit_url": "https://api.github.com/rate_limit", "billing_url": billing_url},
        )

    included = float(billing_payload.get("included_minutes") or 0.0)
    used = float(billing_payload.get("total_minutes_used") or 0.0)
    remaining = max(0.0, included - used) if included > 0 else None
    resources = rate_payload.get("resources") if isinstance(rate_payload.get("resources"), dict) else {}
    core = resources.get("core") if isinstance(resources.get("core"), dict) else {}
    core_limit = float(core.get("limit") or 0.0)
    core_remaining = float(core.get("remaining") or 0.0)
    core_used = max(0.0, core_limit - core_remaining) if core_limit > 0 else 0.0

    metrics = [
        _metric(
            id="rest_requests",
            label="GitHub REST core requests",
            unit="requests",
            used=core_used,
            remaining=core_remaining if core_limit > 0 else None,
            limit=core_limit if core_limit > 0 else None,
            window="hourly",
        ),
    ]
    if included > 0:
        metrics.append(
            _metric(
                id="actions_minutes",
                label="GitHub Actions minutes",
                unit="minutes",
                used=used,
                remaining=remaining,
                limit=included,
                window="monthly",
            )
        )

    notes: list[str] = []
    if billing_error:
        notes.append(f"GitHub billing data unavailable: {billing_error}")

    return ProviderUsageSnapshot(
        id=f"provider_github_{int(time.time())}",
        provider="github",
        kind="github",
        status="ok",
        data_source="provider_api",
        metrics=metrics,
        notes=notes,
        raw={
            "included_minutes": included,
            "total_minutes_used": used,
            "minutes_used_breakdown": billing_payload.get("minutes_used_breakdown"),
            "rate_limit": resources,
            "rate_limit_url": "https://api.github.com/rate_limit",
            "billing_url": billing_url,
        },
    )


def _build_claude_snapshot() -> ProviderUsageSnapshot:
    _configured, _missing, present, derived_notes = _configured_status("claude")
    limit_8h, limit_week, limit_source, limit_tier = _claude_subscription_limits()
    used_8h = _claude_events_within_window(8 * 60 * 60)
    used_week = _claude_events_within_window(7 * 24 * 60 * 60)
    metrics = _subscription_window_metrics(
        provider="claude",
        label="Claude",
        limit_8h=limit_8h,
        limit_week=limit_week,
        used_8h=used_8h,
        used_week=used_week,
        source=(limit_source or "claude_subscription_window_policy"),
    )
    notes: list[str] = [*derived_notes, "subscription_window_mode_active"]
    if limit_source:
        notes.append(f"claude_limit_source={limit_source}")
    if limit_tier:
        notes.append(f"claude_subscription_tier={limit_tier}")
    active_runs = int(_active_provider_usage_counts().get("claude", 0))
    if active_runs > 0:
        metrics.append(
            _metric(
                id="runtime_task_runs",
                label="Runtime task runs",
                unit="tasks",
                used=float(active_runs),
                window="rolling",
                validation_state="derived",
                validation_detail="Derived from runtime telemetry events; not a provider-reported quota value.",
                evidence_source="runtime_events",
            )
        )
    return ProviderUsageSnapshot(
        id=f"provider_claude_{int(time.time())}",
        provider="claude",
        kind="custom",
        status="ok",
        data_source="runtime_events",
        metrics=metrics,
        notes=list(dict.fromkeys(notes)),
        raw={
            "configured_signals": present,
            "limits": {
                "claude_subscription_8h_limit": limit_8h,
                "claude_subscription_week_limit": limit_week,
                "claude_limit_source": limit_source,
                "claude_subscription_tier": limit_tier,
            },
        },
    )


def _supabase_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }


def _supabase_project_probe(token: str, project_url: str) -> tuple[dict[str, Any], httpx.Headers]:
    started = time.perf_counter()
    try:
        with httpx.Client(timeout=8.0, headers=_supabase_headers(token)) as client:
            response = client.get(project_url)
            response.raise_for_status()
            payload = response.json() if isinstance(response.json(), dict) else {}
    except Exception as exc:
        status_code = None
        response = getattr(exc, "response", None)
        if response is not None:
            status_code = int(getattr(response, "status_code", 0) or 0) or None
        _record_external_tool_usage(
            tool_name="supabase-management-api",
            provider="supabase",
            operation="get_project",
            resource=project_url,
            status="error",
            http_status=status_code,
            duration_ms=int((time.perf_counter() - started) * 1000),
            payload={"error": str(exc)},
        )
        raise

    _record_external_tool_usage(
        tool_name="supabase-management-api",
        provider="supabase",
        operation="get_project",
        resource=project_url,
        status="success",
        http_status=int(response.status_code),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return payload, response.headers


def _supabase_probe_failure_snapshot(
    exc: Exception,
    *,
    project_url: str,
    project_ref: str,
) -> ProviderUsageSnapshot:
    return ProviderUsageSnapshot(
        id=f"provider_supabase_{int(time.time())}",
        provider="supabase",
        kind="custom",
        status="degraded",
        data_source="provider_api",
        notes=[f"Supabase project probe failed: {exc}"],
        raw={"probe_url": project_url, "project_ref": project_ref},
    )


def _supabase_probe_metrics(headers: httpx.Headers) -> tuple[list[UsageMetric], list[str]]:
    metrics = [
        _metric(
            id="api_probe",
            label="Supabase API probe",
            unit="requests",
            used=1.0,
            window="probe",
        )
    ]
    has_limit_headers = _append_rate_limit_metrics(
        metrics=metrics,
        headers=headers,
        request_limit_keys=("x-ratelimit-limit", "ratelimit-limit"),
        request_remaining_keys=("x-ratelimit-remaining", "ratelimit-remaining"),
        request_window="hourly",
        request_label="Supabase API request quota",
    )
    notes: list[str] = []
    if not has_limit_headers:
        notes.append("Supabase probe succeeded, but no request remaining headers were returned.")

    egress_limit = _coerce_float(os.getenv("SUPABASE_EGRESS_LIMIT_GB"))
    egress_used = _coerce_float(os.getenv("SUPABASE_EGRESS_USED_GB"))
    if egress_limit is not None and egress_limit > 0:
        used = max(0.0, egress_used or 0.0)
        remaining = max(0.0, egress_limit - used)
        metrics.append(
            _metric(
                id="egress_quota",
                label="Supabase egress quota",
                unit="gb",
                used=used,
                remaining=remaining,
                limit=egress_limit,
                window=os.getenv("SUPABASE_EGRESS_WINDOW", "monthly"),
            )
        )
        notes.append("Using SUPABASE_EGRESS_LIMIT_GB/SUPABASE_EGRESS_USED_GB environment inputs for egress tracking.")

    return metrics, notes


def _build_supabase_snapshot() -> ProviderUsageSnapshot:
    token = os.getenv("SUPABASE_ACCESS_TOKEN", "").strip() or os.getenv("SUPABASE_TOKEN", "").strip()
    project_ref = os.getenv("SUPABASE_PROJECT_REF", "").strip()
    if not token or not project_ref:
        return ProviderUsageSnapshot(
            id=f"provider_supabase_{int(time.time())}",
            provider="supabase",
            kind="custom",
            status="unavailable",
            data_source="configuration_only",
            notes=["Set SUPABASE_ACCESS_TOKEN (or SUPABASE_TOKEN) and SUPABASE_PROJECT_REF."],
            raw={"missing_project_ref": not bool(project_ref), "missing_token": not bool(token)},
        )

    base_url = os.getenv("SUPABASE_MANAGEMENT_API_URL", "https://api.supabase.com/v1").rstrip("/")
    project_url = f"{base_url}/projects/{project_ref}"
    try:
        payload, response_headers = _supabase_project_probe(token, project_url)
    except Exception as exc:
        return _supabase_probe_failure_snapshot(exc, project_url=project_url, project_ref=project_ref)

    metrics, notes = _supabase_probe_metrics(response_headers)

    return ProviderUsageSnapshot(
        id=f"provider_supabase_{int(time.time())}",
        provider="supabase",
        kind="custom",
        status="ok",
        data_source="provider_api",
        metrics=metrics,
        notes=list(dict.fromkeys(notes)),
        raw={
            "probe_url": project_url,
            "project_ref": project_ref,
            "project_status": payload.get("status"),
            "project_region": payload.get("region"),
            "project_name": payload.get("name"),
            "rate_limit_headers": _subset_headers(
                response_headers,
                ("x-ratelimit-limit", "x-ratelimit-remaining", "ratelimit-limit", "ratelimit-remaining"),
            ),
        },
    )


def _append_db_host_window_metric(
    metrics: list[UsageMetric],
    *,
    metric_id: str,
    label: str,
    window_seconds: int,
    limit: int,
    window: str,
) -> None:
    # A window longer than the events are kept would be answered too low.
    if limit <= 0 or runtime_event_store.kept_seconds(window_seconds) < window_seconds:
        return
    used = len(_runtime_events_within_window(window_seconds=window_seconds, source="api"))
    metrics.append(
        _metric(
            id=metric_id,
            label=label,
            unit="requests",
            used=float(min(used, limit)),
            remaining=float(max(0, limit - used)),
            limit=float(limit),
            window=window,
            validation_state="derived",
            validation_detail="Derived from API runtime-event counts and DB_HOST_* local limit configuration.",
            evidence_source="runtime_events+env_limits",
        )
    )


def _db_host_monthly_limit_gb() -> float | None:
    for env_name in ("DB_EGRESS_MONTHLY_LIMIT_GB", "DB_HOST_MONTHLY_EGRESS_LIMIT_GB", "SUPABASE_EGRESS_LIMIT_GB"):
        value = _coerce_float(os.getenv(env_name))
        if value is not None and value > 0:
            return float(value)
    return None


def _db_host_monthly_seed_gb() -> float:
    for env_name in ("DB_EGRESS_MONTHLY_USED_GB", "SUPABASE_EGRESS_USED_GB"):
        value = _coerce_float(os.getenv(env_name))
        if value is not None and value >= 0:
            return float(value)
    return 0.0


def _db_host_tracker_key(*, db_host: str, db_name: str) -> str:
    combined = f"{db_host or 'unknown'}:{db_name or 'unknown'}".strip().lower()
    normalized = re.sub(r"[^a-z0-9_.:-]+", "_", combined)
    return f"db_egress_tracker::{normalized}"


def _load_db_host_tracker_state(key: str) -> dict[str, Any]:
    try:
        raw = telemetry_persistence_service.get_meta_value(key)
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _save_db_host_tracker_state(key: str, payload: dict[str, Any]) -> None:
    try:
        telemetry_persistence_service.set_meta_value(key, json.dumps(payload, sort_keys=True))
    except Exception:
        return


def _db_host_egress_engine(db_url: str):
    if _DB_HOST_EGRESS_ENGINE_CACHE["engine"] is not None and _DB_HOST_EGRESS_ENGINE_CACHE["url"] == db_url:
        return _DB_HOST_EGRESS_ENGINE_CACHE["engine"]
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if db_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        kwargs["poolclass"] = NullPool
    elif db_url.startswith("postgres"):
        kwargs["connect_args"] = {
            "connect_timeout": max(1, min(_int_env("DB_EGRESS_DB_CONNECT_TIMEOUT_SECONDS", 3), 15))
        }
        kwargs["poolclass"] = NullPool
    engine = create_engine(db_url, **kwargs)
    _DB_HOST_EGRESS_ENGINE_CACHE["url"] = db_url
    _DB_HOST_EGRESS_ENGINE_CACHE["engine"] = engine
    return engine


def _collect_postgres_db_egress_sample(
    db_url: str,
    *,
    force_refresh: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    if "postgres" not in db_url.lower():
        return None, "db_not_postgresql"
    now = time.time()
    if (
        not force_refresh
        and _DB_HOST_EGRESS_SAMPLE_CACHE.get("url") == db_url
        and float(_DB_HOST_EGRESS_SAMPLE_CACHE.get("expires_at") or 0.0) > now
    ):
        cached_sample = _DB_HOST_EGRESS_SAMPLE_CACHE.get("sample")
        cached_error = str(_DB_HOST_EGRESS_SAMPLE_CACHE.get("error") or "").strip()
        return (cached_sample if isinstance(cached_sample, dict) else None), (cached_error or None)

    try:
        engine = _db_host_egress_engine(db_url)
        with engine.connect() as connection:
            stats_row = connection.execute(
                text(
                    """
                    SELECT
                        current_database() AS database_name,
                        COALESCE(tup_returned, 0) AS tup_returned,
                        COALESCE(tup_fetched, 0) AS tup_fetched,
                        stats_reset
                    FROM pg_stat_database
                    WHERE datname = current_database()
                    LIMIT 1
                    """
                )
            ).mappings().first()
            row_size = connection.execute(
                text(
                    """
                    SELECT
                        COALESCE(
                            SUM(pg_relation_size(c.oid)) / NULLIF(SUM(NULLIF(c.reltuples, 0)), 0),
                            0
                        ) AS avg_row_bytes
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE c.relkind = 'r'
                    AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                    """
                )
            ).scalar()
        if not stats_row:
            raise RuntimeError("pg_stat_database row for current_database() was not found")
        stats_reset = stats_row.get("stats_reset")
        sample = {
            "database_name": str(stats_row.get("database_name") or "").strip(),
            "tup_returned": int(float(stats_row.get("tup_returned") or 0)),
            "tup_fetched": int(float(stats_row.get("tup_fetched") or 0)),
            "stats_reset": (stats_reset.isoformat() if isinstance(stats_reset, datetime) else str(stats_reset or "")),
            "avg_row_bytes": float(row_size or 0.0),
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }
        _DB_HOST_EGRESS_SAMPLE_CACHE.update(
            {
                "url": db_url,
                "sample": sample,
                "error": "",
                "expires_at": now + _DB_HOST_EGRESS_SAMPLE_CACHE_TTL_SECONDS,
            }
        )
        return sample, None
    except Exception as exc:
        message = str(exc)
        _DB_HOST_EGRESS_SAMPLE_CACHE.update(
            {
                "url": db_url,
                "sample": None,
                "error": message,
                "expires_at": now + _DB_HOST_EGRESS_SAMPLE_CACHE_TTL_SECONDS,
            }
        )
        return None, message


def _estimate_db_host_monthly_bytes(
    *,
    state: dict[str, Any],
    month_key: str,
    seed_gb: float,
    current_returned: int,
    current_fetched: int,
    avg_row_bytes: float,
    safety_factor: float,
) -> tuple[float, int, list[str]]:
    notes: list[str] = []
    state_month = str(state.get("month") or "").strip()
    if state_month == month_key:
        estimated_monthly_bytes = max(0.0, _coerce_float(state.get("estimated_monthly_bytes")) or 0.0)
    else:
        estimated_monthly_bytes = max(0.0, seed_gb) * (1024.0 ** 3)
        if seed_gb > 0:
            notes.append("Seeded monthly DB egress estimate from DB_EGRESS_MONTHLY_USED_GB/SUPABASE_EGRESS_USED_GB.")

    previous_returned = _coerce_nonnegative_int(state.get("last_tup_returned"), default=current_returned)
    previous_fetched = _coerce_nonnegative_int(state.get("last_tup_fetched"), default=current_fetched)

    delta_rows = 0
    if state_month != month_key:
        notes.append("Initialized monthly DB egress tracker baseline for current month.")
    elif current_returned < previous_returned or current_fetched < previous_fetched:
        notes.append("Detected pg_stat_database counter reset; refreshed DB egress baseline.")
    else:
        delta_rows = max(0, current_returned - previous_returned) + max(0, current_fetched - previous_fetched)
        estimated_monthly_bytes += float(delta_rows) * avg_row_bytes * safety_factor
    return estimated_monthly_bytes, delta_rows, notes


def _db_host_context(db_url: str) -> tuple[str, str, str, dict[str, Any]]:
    parsed = urlparse(db_url)
    db_host = str(parsed.hostname or "").strip()
    db_name = str(parsed.path or "").strip().lstrip("/") or "default"
    db_engine = str(parsed.scheme or "").strip()
    if db_engine.endswith("+psycopg"):
        db_engine = db_engine.split("+", 1)[0]
    raw = {
        "database_host": db_host,
        "database_name": db_name,
        "database_engine": db_engine,
        "database_present": True,
    }
    return db_host, db_name, db_engine, raw


def _append_db_host_runtime_proxy_metrics(metrics: list[UsageMetric]) -> tuple[int, int]:
    api_events_24h = len(_runtime_events_within_window(window_seconds=24 * 60 * 60, source="api"))
    metrics.append(
        _metric(
            id="api_events_24h",
            label="API events touching DB host (24h)",
            unit="requests",
            used=float(api_events_24h),
            window="daily",
            validation_state="derived",
            validation_detail="Derived from API runtime-event counts as an egress-safe proxy for DB load.",
            evidence_source="runtime_events",
        )
    )

    limit_5h = max(0, _int_env("DB_HOST_5H_LIMIT", 0))
    limit_week = max(0, _int_env("DB_HOST_WEEK_LIMIT", 0))
    _append_db_host_window_metric(
        metrics,
        metric_id="db_host_window_5h",
        label="DB host request window (5h)",
        window_seconds=5 * 60 * 60,
        limit=limit_5h,
        window="hourly",
    )
    _append_db_host_window_metric(
        metrics,
        metric_id="db_host_window_week",
        label="DB host request window (7d)",
        window_seconds=7 * 24 * 60 * 60,
        limit=limit_week,
        window="weekly",
    )
    return limit_5h, limit_week


def _build_db_host_monthly_egress_metric(
    *,
    db_url: str,
    db_host: str,
    db_name: str,
) -> tuple[UsageMetric | None, dict[str, Any], list[str]]:
    sample, sample_error = _collect_postgres_db_egress_sample(db_url)
    if sample is None:
        return None, {"egress_measurement_mode": "runtime_event_proxy", "pg_sample_error": sample_error or ""}, []

    now = datetime.now(timezone.utc)
    month_key = now.strftime("%Y-%m")
    tracker_key = _db_host_tracker_key(db_host=db_host, db_name=db_name)
    state = _load_db_host_tracker_state(tracker_key)
    limit_gb = _db_host_monthly_limit_gb()
    seed_gb = _db_host_monthly_seed_gb()
    fallback_row_bytes = max(64.0, _coerce_float(os.getenv("DB_EGRESS_FALLBACK_BYTES_PER_ROW")) or 512.0)
    safety_factor = max(1.0, _coerce_float(os.getenv("DB_EGRESS_ESTIMATE_SAFETY_FACTOR")) or 1.25)
    avg_row_bytes = max(64.0, _coerce_float(sample.get("avg_row_bytes")) or fallback_row_bytes)

    current_returned = _coerce_nonnegative_int(sample.get("tup_returned"))
    current_fetched = _coerce_nonnegative_int(sample.get("tup_fetched"))
    estimated_monthly_bytes, delta_rows, notes = _estimate_db_host_monthly_bytes(
        state=state,
        month_key=month_key,
        seed_gb=seed_gb,
        current_returned=current_returned,
        current_fetched=current_fetched,
        avg_row_bytes=avg_row_bytes,
        safety_factor=safety_factor,
    )

    updated_state = {
        "month": month_key,
        "estimated_monthly_bytes": round(float(estimated_monthly_bytes), 3),
        "last_tup_returned": current_returned,
        "last_tup_fetched": current_fetched,
        "last_avg_row_bytes": round(float(avg_row_bytes), 3),
        "safety_factor": round(float(safety_factor), 4),
        "updated_at": now.isoformat(),
        "stats_reset": str(sample.get("stats_reset") or ""),
    }
    _save_db_host_tracker_state(tracker_key, updated_state)

    used_gb = max(0.0, estimated_monthly_bytes / (1024.0 ** 3))
    remaining_gb = max(0.0, limit_gb - used_gb) if limit_gb is not None and limit_gb > 0 else None
    if limit_gb is None:
        notes.append("Set DB_EGRESS_MONTHLY_LIMIT_GB (or DB_HOST_MONTHLY_EGRESS_LIMIT_GB) for hard monthly GB enforcement.")

    metric = _metric(
        id="db_host_egress_monthly_estimated",
        label="DB host estimated egress (monthly)",
        unit="gb",
        used=used_gb,
        remaining=remaining_gb,
        limit=limit_gb,
        window="monthly",
        validation_state="inferred",
        validation_detail=(
            "Estimated from pg_stat_database tuple deltas and relation-size-derived row bytes, "
            f"with safety factor {round(safety_factor, 3)}."
        ),
        evidence_source="pg_stat_database+telemetry_meta",
    )
    raw = {
        "egress_measurement_mode": "pg_stat_database_delta_estimate",
        "estimator_state_key": tracker_key,
        "monthly_limit_gb": limit_gb,
        "monthly_used_gb": round(used_gb, 6),
        "delta_rows_since_last_sample": int(delta_rows),
        "avg_row_bytes": round(avg_row_bytes, 3),
        "safety_factor": round(safety_factor, 4),
        "pg_stats_reset": str(sample.get("stats_reset") or ""),
        "pg_sample_collected_at": str(sample.get("collected_at") or ""),
    }
    return metric, raw, notes


def _build_db_host_snapshot() -> ProviderUsageSnapshot:
    db_url = (
        str(os.getenv("RUNTIME_DATABASE_URL", "")).strip()
        or str(os.getenv("DATABASE_URL", "")).strip()
    )
    if not db_url:
        return ProviderUsageSnapshot(
            id=f"provider_db_host_{int(time.time())}",
            provider="db-host",
            kind="custom",
            status="unavailable",
            data_source="configuration_only",
            notes=["Set DATABASE_URL or RUNTIME_DATABASE_URL to track DB-host usage windows."],
        )

    db_host, db_name, _db_engine, raw = _db_host_context(db_url)
    metrics: list[UsageMetric] = []
    notes: list[str] = []
    monthly_metric, monthly_raw, monthly_notes = _build_db_host_monthly_egress_metric(
        db_url=db_url,
        db_host=db_host,
        db_name=db_name,
    )
    if monthly_metric is not None:
        metrics.append(monthly_metric)
    if isinstance(monthly_raw, dict):
        raw.update(monthly_raw)
    notes.extend(monthly_notes)

    limit_5h, limit_week = _append_db_host_runtime_proxy_metrics(metrics)

    if monthly_metric is None:
        notes.append("Monthly DB egress estimate unavailable; falling back to runtime event proxy metrics.")
    else:
        notes.append("DB-host monthly egress metric is estimated from PostgreSQL counters; request windows are safety proxies.")
    if limit_5h <= 0 and limit_week <= 0:
        notes.append("Set DB_HOST_5H_LIMIT and DB_HOST_WEEK_LIMIT for hard host-window tracking.")

    return ProviderUsageSnapshot(
        id=f"provider_db_host_{int(time.time())}",
        provider="db-host",
        kind="custom",
        status="ok",
        data_source="provider_api" if monthly_metric is not None else "runtime_events",
        metrics=metrics,
        notes=list(dict.fromkeys(notes)),
        raw=raw,
    )


def _claude_code_cli_available() -> bool:
    return shutil.which("claude") is not None


def _build_openai_snapshot() -> ProviderUsageSnapshot:
    _configured, _missing, present, derived_notes = _configured_status("openai")
    limit_8h, limit_week, limit_source = _openai_subscription_limits()
    used_8h = _codex_events_within_window(8 * 60 * 60)
    used_week = _codex_events_within_window(7 * 24 * 60 * 60)
    metrics = _subscription_window_metrics(
        provider="openai",
        label="OpenAI",
        limit_8h=limit_8h,
        limit_week=limit_week,
        used_8h=used_8h,
        used_week=used_week,
        source=limit_source,
    )
    notes: list[str] = [*derived_notes, "subscription_window_mode_active"]
    notes.append(f"openai_limit_source={limit_source}")
    active_runs = int(_active_provider_usage_counts().get("openai", 0))
    if active_runs > 0:
        metrics.append(
            _metric(
                id="runtime_task_runs",
                label="Runtime task runs",
                unit="tasks",
                used=float(active_runs),
                window="rolling",
                validation_state="derived",
                validation_detail="Derived from runtime telemetry events; not a provider-reported quota value.",
                evidence_source="runtime_events",
            )
        )
    return ProviderUsageSnapshot(
        id=f"provider_openai_{int(time.time())}",
        provider="openai",
        kind="openai",
        status="ok",
        data_source="runtime_events",
        metrics=metrics,
        notes=list(dict.fromkeys(notes)),
        raw={
            "configured_signals": present,
            "limits": {
                "openai_subscription_8h_limit": limit_8h,
                "openai_subscription_week_limit": limit_week,
                "openai_limit_source": limit_source,
            },
        },
    )


def _build_gemini_snapshot() -> ProviderUsageSnapshot:
    _configured, _missing, present, derived_notes = _configured_status("gemini")
    limit_8h, limit_week, limit_source, limit_tier = _gemini_subscription_limits()
    used_8h = _gemini_events_within_window(8 * 60 * 60)
    used_week = _gemini_events_within_window(7 * 24 * 60 * 60)
    metrics = _subscription_window_metrics(
        provider="gemini",
        label="Gemini",
        limit_8h=limit_8h,
        limit_week=limit_week,
        used_8h=used_8h,
        used_week=used_week,
        source=(limit_source or "gemini_subscription_window_policy"),
    )
    notes: list[str] = [*derived_notes, "subscription_window_mode_active"]
    if limit_source:
        notes.append(f"gemini_limit_source={limit_source}")
    if limit_tier:
        notes.append(f"gemini_subscription_tier={limit_tier}")
    active_runs = int(_active_provider_usage_counts().get("gemini", 0))
    if active_runs > 0:
        metrics.append(
            _metric(
                id="runtime_task_runs",
                label="Runtime task runs",
                unit="tasks",
                used=float(active_runs),
                window="rolling",
                validation_state="derived",
                validation_detail="Derived from runtime telemetry events; not a provider-reported quota value.",
                evidence_source="runtime_events",
            )
        )
    return ProviderUsageSnapshot(
        id=f"provider_gemini_{int(time.time())}",
        provider="gemini",
        kind="custom",
        status="ok",
        data_source="runtime_events",
        metrics=metrics,
        notes=list(dict.fromkeys(notes)),
        raw={
            "configured_signals": present,
            "limits": {
                "gemini_subscription_8h_limit": limit_8h,
                "gemini_subscription_week_limit": limit_week,
                "gemini_limit_source": limit_source,
                "gemini_subscription_tier": limit_tier,
            },
        },
    )


def _collect_provider_snapshots() -> list[ProviderUsageSnapshot]:
    active_usage = _active_provider_usage_counts()
    providers = [
        _build_internal_snapshot(),
        _build_openai_snapshot(),
        _build_claude_snapshot(),
        _build_cursor_snapshot(),
        _build_gemini_snapshot(),
        _build_github_snapshot(),
        _build_db_host_snapshot(),
    ]
    if _supabase_tracking_enabled():
        providers.append(_build_supabase_snapshot())
    for snapshot in providers:
        active_count = int(active_usage.get(_normalize_provider_name(snapshot.provider), 0))
        if active_count > 0:
            has_metric = any(metric.id == "runtime_task_runs" for metric in snapshot.metrics)
            if not has_metric:
                snapshot.metrics.append(
                    _metric(
                        id="runtime_task_runs",
                        label="Runtime task runs",
                        unit="tasks",
                        used=float(active_count),
                        window="rolling",
                        validation_state="derived",
                        validation_detail="Derived from runtime telemetry events; not a provider-reported quota value.",
                        evidence_source="runtime_events",
                    )
                )
            snapshot.raw["runtime_task_runs"] = active_count
            if snapshot.status != "ok":
                snapshot.notes.append(
                    "provider observed in runtime usage but key/config is missing or provider checks are failing"
                )
                snapshot.notes = list(dict.fromkeys(snapshot.notes))
        # Enrich with SlotSelector execution outcomes (single source of truth)
        _enrich_with_execution_stats(snapshot)
        snapshot = _finalize_snapshot(snapshot)
        _store_snapshot(snapshot)
    return providers


def _enrich_with_execution_stats(snapshot: ProviderUsageSnapshot) -> None:
    """Add execution success rate and last-5 metrics from SlotSelector.

    SlotSelector is the single source of truth for execution outcomes.
    This enriches automation_usage snapshots without duplicating tracking.
    """
    try:
        from app.services.slot_selection_service import SlotSelector
    except ImportError:
        return

    provider = _normalize_provider_name(snapshot.provider)
    # Provider name mapping: automation_usage names → SlotSelector slot_id names
    provider_aliases = {
        "openai": "codex", "openai-codex": "codex", "claude-code": "claude",
    }
    slot_name = provider_aliases.get(provider, provider)

    total_runs = 0
    total_successes = 0
    all_durations: list[float] = []
    all_errors: dict[str, int] = {}
    last_5_scores: list[float] = []

    for task_type in ["spec", "impl", "test", "review", "heal"]:
        selector = SlotSelector(f"provider_{task_type}")
        try:
            measurements = selector._load_measurements(selector._task_type_filter)
        except Exception:
            continue
        slot_records = [m for m in measurements if m.get("slot_id") == slot_name]
        for r in slot_records:
            total_runs += 1
            if r.get("value_score", 0) > 0:
                total_successes += 1
            if "duration_s" in r:
                all_durations.append(r["duration_s"])
            ec = r.get("error_class")
            if ec:
                all_errors[ec] = all_errors.get(ec, 0) + 1
            last_5_scores.append(r.get("value_score", 0))

    if total_runs == 0:
        return

    # Last 5 only
    last_5 = last_5_scores[-5:]
    success_rate = total_successes / total_runs
    last_5_rate = sum(last_5) / len(last_5) if last_5 else 0.0

    # Add execution metrics
    snapshot.metrics.append(_metric(
        id="execution_success_rate",
        label="Execution success rate",
        unit="ratio",
        used=round(success_rate, 3),
        window="all_time",
        validation_state="validated",
        validation_detail=f"From {total_runs} task executions via SlotSelector.",
        evidence_source="runtime_events",
    ))
    snapshot.metrics.append(_metric(
        id="execution_last_5_rate",
        label="Last 5 success rate",
        unit="ratio",
        used=round(last_5_rate, 3),
        window="last_5",
        validation_state="validated",
        validation_detail=f"From last {len(last_5)} executions. Alert if < 0.5.",
        evidence_source="runtime_events",
    ))
    if all_durations:
        avg_dur = sum(all_durations) / len(all_durations)
        snapshot.metrics.append(_metric(
            id="execution_avg_duration_s",
            label="Avg execution duration",
            unit="seconds",
            used=round(avg_dur, 1),
            window="all_time",
            validation_state="validated",
            validation_detail=f"Mean of {len(all_durations)} execution durations.",
            evidence_source="runtime_events",
        ))

    # Update raw data
    snapshot.raw["execution_stats"] = {
        "total_runs": total_runs,
        "successes": total_successes,
        "failures": total_runs - total_successes,
        "success_rate": round(success_rate, 3),
        "last_5_rate": round(last_5_rate, 3),
        "avg_duration_s": round(sum(all_durations) / len(all_durations), 1) if all_durations else None,
        "error_breakdown": all_errors,
    }

    # Flag attention needed
    if last_5_rate < 0.5 and len(last_5) >= 3:
        snapshot.status = "degraded"
        snapshot.notes.append(
            f"Last-5 execution success rate {last_5_rate:.0%} is below 50% threshold"
        )


def _provider_limit_telemetry_state(snapshot: ProviderUsageSnapshot) -> dict[str, Any]:
    quota_metrics = [metric for metric in snapshot.metrics if metric.limit is not None and metric.limit > 0]
    with_remaining = [metric for metric in quota_metrics if metric.remaining is not None]
    validated_with_remaining = [
        metric
        for metric in with_remaining
        if str(metric.validation_state or "").strip().lower() == "validated"
    ]
    validated_quota = [
        metric
        for metric in quota_metrics
        if str(metric.validation_state or "").strip().lower() == "validated"
    ]

    if not quota_metrics:
        state = "missing_limits"
    elif not with_remaining:
        state = "missing_remaining"
    elif validated_with_remaining:
        state = "hard_limit_ready"
    else:
        state = "derived_or_unvalidated"

    return {
        "state": state,
        "has_limit_metrics": bool(quota_metrics),
        "has_remaining_metrics": bool(with_remaining),
        "has_validated_quota": bool(validated_quota),
        "has_validated_remaining": bool(validated_with_remaining),
        "quota_metric_ids": sorted({metric.id for metric in quota_metrics}),
        "evidence_sources": sorted(
            {
                str(metric.evidence_source).strip()
                for metric in quota_metrics
                if str(metric.evidence_source or "").strip()
            }
        ),
    }


def _limit_coverage_summary(
    providers: list[ProviderUsageSnapshot],
    *,
    required_providers: list[str] | None = None,
    active_usage_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    candidates = [
        p
        for p in providers
        if _provider_family_name(p.provider) not in _LIMIT_COVERAGE_EXCLUDED_PROVIDERS
    ]
    with_limit: list[str] = []
    with_remaining: list[str] = []
    with_validated_remaining: list[str] = []
    missing: list[str] = []
    partial: list[str] = []

    required = {
        _normalize_provider_name(name)
        for name in (required_providers or [])
        if _normalize_provider_name(name)
    }
    active_counts = {
        _normalize_provider_name(name): int(value)
        for name, value in (active_usage_counts or {}).items()
        if _normalize_provider_name(name)
    }

    required_or_active_status: dict[str, dict[str, Any]] = {}
    required_or_active_missing_hard: list[str] = []
    for provider in candidates:
        provider_name = _normalize_provider_name(provider.provider)
        telemetry = _provider_limit_telemetry_state(provider)
        has_limit = bool(telemetry.get("has_limit_metrics"))
        has_remaining = bool(telemetry.get("has_remaining_metrics"))
        has_validated_remaining = bool(telemetry.get("has_validated_remaining"))

        if has_limit:
            with_limit.append(provider.provider)
        if has_remaining:
            with_remaining.append(provider.provider)
        if has_validated_remaining:
            with_validated_remaining.append(provider.provider)
        if has_limit and not has_remaining:
            partial.append(provider.provider)
        if not has_limit:
            missing.append(provider.provider)

        active_usage = max(0, int(active_counts.get(provider_name, 0)))
        is_required = provider_name in required
        is_required_or_active = is_required or active_usage > 0
        if not is_required_or_active:
            continue

        required_or_active_status[provider_name] = {
            "state": str(telemetry.get("state") or "missing_limits"),
            "required": is_required,
            "active_usage": active_usage,
            "has_limit_metrics": has_limit,
            "has_remaining_metrics": has_remaining,
            "has_validated_remaining": has_validated_remaining,
            "quota_metric_ids": list(telemetry.get("quota_metric_ids") or []),
            "evidence_sources": list(telemetry.get("evidence_sources") or []),
        }
        if not has_validated_remaining:
            required_or_active_missing_hard.append(provider_name)

    required_or_active_list = sorted(required_or_active_status.keys())
    missing_hard_sorted = sorted(set(required_or_active_missing_hard))
    return {
        "providers_considered": len(candidates),
        "providers_with_limit_metrics": len(with_limit),
        "providers_with_remaining_metrics": len(with_remaining),
        "providers_with_validated_remaining_metrics": len(with_validated_remaining),
        "providers_missing_limit_metrics": sorted(set(missing)),
        "providers_partial_limit_metrics": sorted(set(partial)),
        "coverage_ratio": round((len(with_limit) / len(candidates)), 4) if candidates else 1.0,
        "hard_limit_coverage_ratio": (
            round((len(with_validated_remaining) / len(candidates)), 4) if candidates else 1.0
        ),
        "required_or_active_providers": required_or_active_list,
        "required_or_active_provider_status": required_or_active_status,
        "required_or_active_missing_hard_limit_telemetry": missing_hard_sorted,
        "hard_limit_claim_ready": len(missing_hard_sorted) == 0,
    }


def collect_usage_overview(force_refresh: bool = False) -> ProviderUsageOverview:
    now = time.time()
    if (
        not force_refresh
        and _CACHE.get("overview") is not None
        and float(_CACHE.get("expires_at") or 0.0) > now
    ):
        return ProviderUsageOverview(**_CACHE["overview"])

    with _CACHE_REFRESH_LOCK:
        now = time.time()
        if (
            not force_refresh
            and _CACHE.get("overview") is not None
            and float(_CACHE.get("expires_at") or 0.0) > now
        ):
            return ProviderUsageOverview(**_CACHE["overview"])

        providers = _collect_provider_snapshots()
        overview = coalesce_usage_overview_families(
            ProviderUsageOverview(
                providers=providers,
                unavailable_providers=[p.provider for p in providers if p.status != "ok"],
                tracked_providers=len(providers),
                limit_coverage={},
            )
        )
        overview = refresh_usage_overview_limit_coverage(overview)
        _CACHE["overview"] = overview.model_dump(mode="json")
        _CACHE["expires_at"] = now + _usage_overview_cache_ttl_seconds()
        return overview


def refresh_usage_overview_limit_coverage(
    overview: ProviderUsageOverview,
    *,
    warm_usage_summary: bool = True,
) -> ProviderUsageOverview:
    required_providers = _required_providers_from_env()
    active_usage = _coalesce_usage_counts_by_family(
        _active_provider_usage_counts_with_cache_policy(warm_if_missing=warm_usage_summary)
    )
    overview.limit_coverage = _limit_coverage_summary(
        overview.providers,
        required_providers=required_providers,
        active_usage_counts=active_usage,
    )
    return overview


def compact_usage_overview_payload(
    overview: ProviderUsageOverview,
    *,
    include_raw: bool = False,
    max_metrics_per_provider: int = 16,
    max_notes_per_provider: int = 4,
    max_official_records: int = 4,
) -> dict[str, Any]:
    payload = overview.model_dump(mode="json")
    providers = payload.get("providers")
    if not isinstance(providers, list):
        return payload

    bounded_metrics = max(1, min(int(max_metrics_per_provider), 64))
    bounded_notes = max(0, min(int(max_notes_per_provider), 16))
    bounded_records = max(0, min(int(max_official_records), 16))

    compacted: list[dict[str, Any]] = []
    for row in providers:
        if not isinstance(row, dict):
            continue
        normalized = dict(row)

        metrics = normalized.get("metrics")
        if isinstance(metrics, list):
            trimmed_metrics: list[dict[str, Any]] = []
            for metric in metrics[:bounded_metrics]:
                if not isinstance(metric, dict):
                    continue
                metric_row = dict(metric)
                metric_row["validation_detail"] = _truncate_text(
                    metric_row.get("validation_detail"), max_len=200
                )
                trimmed_metrics.append(metric_row)
            normalized["metrics"] = trimmed_metrics

        notes = normalized.get("notes")
        if isinstance(notes, list):
            normalized["notes"] = [
                _truncate_text(item, max_len=180)
                for item in notes[:bounded_notes]
                if str(item or "").strip()
            ]

        official_records = normalized.get("official_records")
        if isinstance(official_records, list):
            normalized["official_records"] = [
                str(item).strip()
                for item in official_records[:bounded_records]
                if str(item or "").strip()
            ]

        if not include_raw:
            normalized["raw"] = {}
        else:
            raw_row = normalized.get("raw")
            if isinstance(raw_row, dict):
                normalized["raw"] = {
                    key: value
                    for key, value in raw_row.items()
                    if key in {
                        "database_host",
                        "database_name",
                        "database_engine",
                        "egress_measurement_mode",
                        "monthly_limit_gb",
                        "monthly_used_gb",
                        "delta_rows_since_last_sample",
                        "avg_row_bytes",
                        "safety_factor",
                    }
                }
            else:
                normalized["raw"] = {}

        compacted.append(normalized)

    payload["providers"] = compacted
    return payload


def list_usage_snapshots(limit: int = 200) -> list[ProviderUsageSnapshot]:
    rows = _read_store()
    out: list[ProviderUsageSnapshot] = []
    for row in rows:
        try:
            out.append(ProviderUsageSnapshot(**row))
        except Exception:
            continue
    out.sort(key=lambda r: r.collected_at, reverse=True)
    return out[: max(1, min(limit, 2000))]


def _is_openai_permission_gated(notes: list[str]) -> bool:
    joined = " | ".join(str(note).lower() for note in notes)
    return "openai usage/cost fetch failed" in joined and "403" in joined


def _append_usage_alerts_for_provider(
    *,
    provider: ProviderUsageSnapshot,
    provider_name: str,
    required: set[str],
    active_usage: int,
    ratio: float,
    alerts: list[UsageAlert],
    seen_alert_ids: set[str],
) -> None:
    should_alert_status = provider.status != "ok"
    if provider_name not in required and active_usage <= 0:
        should_alert_status = False
    if (
        provider_name == "openai"
        and provider.status == "degraded"
        and _is_openai_permission_gated(provider.notes)
    ):
        should_alert_status = False

    if should_alert_status:
        alert_id = f"usage_alert_{provider.provider}_unavailable"
        if alert_id not in seen_alert_ids:
            alerts.append(
                UsageAlert(
                    id=alert_id,
                    provider=provider.provider,
                    metric_id="provider_status",
                    severity="warning" if provider.status == "degraded" else "critical",
                    message=_trim_usage_alert_message(
                        f"{provider.provider} usage provider status={provider.status}"
                    ),
                )
            )
            seen_alert_ids.add(alert_id)

    for metric in provider.metrics:
        if metric.limit is None or metric.limit <= 0 or metric.remaining is None:
            continue
        remaining_ratio = metric.remaining / metric.limit
        if remaining_ratio > ratio:
            continue
        severity = "critical" if remaining_ratio <= ratio / 2.0 else "warning"
        alert_id = f"usage_alert_{provider.provider}_{metric.id}"
        if alert_id in seen_alert_ids:
            continue
        alerts.append(
            UsageAlert(
                id=alert_id,
                provider=provider.provider,
                metric_id=metric.id,
                severity=severity,  # type: ignore[arg-type]
                message=_trim_usage_alert_message(
                    f"{provider.provider} {metric.label} low remaining: "
                    f"{round(metric.remaining, 2)} / {round(metric.limit, 2)}"
                ),
                remaining_ratio=round(remaining_ratio, 4),
            )
        )
        seen_alert_ids.add(alert_id)

    has_limit_with_remaining = any(
        metric.limit is not None and metric.limit > 0 and metric.remaining is not None
        for metric in provider.metrics
    )
    if (provider_name in required or active_usage > 0) and not has_limit_with_remaining:
        alert_id = f"usage_alert_{provider.provider}_remaining_tracking_gap"
        if alert_id not in seen_alert_ids:
            alerts.append(
                UsageAlert(
                    id=alert_id,
                    provider=provider.provider,
                    metric_id="remaining_tracking_gap",
                    severity="warning" if provider_name in required else "info",
                    message=_trim_usage_alert_message(
                        f"{provider.provider} has no remaining/limit telemetry. "
                        "Configure quota metrics to track usage remaining before reset windows."
                    ),
                )
            )
            seen_alert_ids.add(alert_id)


def _append_readiness_alerts(
    *,
    readiness: ProviderReadinessReport,
    alerts: list[UsageAlert],
    seen_alert_ids: set[str],
) -> None:
    for row in readiness.providers:
        provider_name = _normalize_provider_name(row.provider)
        if not row.required:
            continue
        if row.status == "ok" and row.configured:
            continue

        severity: str = "warning" if row.status == "degraded" else "critical"
        notes = list(row.notes)
        if provider_name == "openai" and _is_openai_permission_gated(notes):
            severity = "warning"

        alert_id = f"usage_alert_{provider_name}_readiness"
        if alert_id in seen_alert_ids:
            continue
        alerts.append(
            UsageAlert(
                id=alert_id,
                provider=provider_name,
                metric_id="provider_readiness",
                severity=severity,  # type: ignore[arg-type]
                message=_trim_usage_alert_message(
                    f"{provider_name} readiness blocking: status={row.status}, configured={row.configured}. "
                    f"Notes: {', '.join(notes[:2]) if notes else 'none'}"
                ),
            )
        )
        seen_alert_ids.add(alert_id)


def evaluate_usage_alerts(threshold_ratio: float = 0.2, *, force_refresh: bool = False) -> UsageAlertReport:
    ratio = max(0.0, min(float(threshold_ratio), 1.0))
    overview = collect_usage_overview(force_refresh=force_refresh)
    readiness = provider_readiness_report(force_refresh=force_refresh)
    required = set(_required_providers_from_env())
    active_counts = _active_provider_usage_counts()

    alerts: list[UsageAlert] = []
    seen_alert_ids: set[str] = set()
    for provider in overview.providers:
        provider_name = _normalize_provider_name(provider.provider)
        _append_usage_alerts_for_provider(
            provider=provider,
            provider_name=provider_name,
            required=required,
            active_usage=int(active_counts.get(provider_name, 0)),
            ratio=ratio,
            alerts=alerts,
            seen_alert_ids=seen_alert_ids,
        )
    _append_readiness_alerts(
        readiness=readiness,
        alerts=alerts,
        seen_alert_ids=seen_alert_ids,
    )

    return UsageAlertReport(threshold_ratio=ratio, alerts=alerts)


def evaluate_usage_alerts_from_snapshots(threshold_ratio: float = 0.2) -> UsageAlertReport:
    ratio = max(0.0, min(float(threshold_ratio), 1.0))
    overview = usage_overview_from_snapshots()
    readiness = provider_readiness_report_from_snapshots()
    required = set(_required_providers_from_env())
    active_counts = _active_provider_usage_counts()

    alerts: list[UsageAlert] = []
    seen_alert_ids: set[str] = set()
    for provider in overview.providers:
        provider_name = _normalize_provider_name(provider.provider)
        _append_usage_alerts_for_provider(
            provider=provider,
            provider_name=provider_name,
            required=required,
            active_usage=int(active_counts.get(provider_name, 0)),
            ratio=ratio,
            alerts=alerts,
            seen_alert_ids=seen_alert_ids,
        )
    _append_readiness_alerts(
        readiness=readiness,
        alerts=alerts,
        seen_alert_ids=seen_alert_ids,
    )

    return UsageAlertReport(threshold_ratio=ratio, alerts=alerts)


def _latest_provider_snapshots(limit: int = 800) -> dict[str, ProviderUsageSnapshot]:
    rows = list_usage_snapshots(limit=max(10, min(int(limit), 2000)))
    by_provider: dict[str, ProviderUsageSnapshot] = {}
    for row in rows:
        provider = _provider_family_name(row.provider)
        if not provider or provider in by_provider:
            continue
        by_provider[provider] = row
    return by_provider


def usage_overview_from_snapshots() -> ProviderUsageOverview:
    by_provider = _latest_provider_snapshots(limit=1000)
    providers = [by_provider[key] for key in sorted(by_provider.keys())]
    overview = coalesce_usage_overview_families(
        ProviderUsageOverview(
            providers=providers,
            unavailable_providers=[row.provider for row in providers if row.status != "ok"],
            tracked_providers=len(providers),
            limit_coverage={},
        )
    )
    return refresh_usage_overview_limit_coverage(overview, warm_usage_summary=False)


def usage_endpoint_timeout_seconds(default: float = 1.0) -> float:
    parsed = get_float("automation_usage", "endpoint_timeout_seconds")
    if parsed is None:
        return max(0.1, min(float(default), 10.0))
    return max(0.1, min(float(parsed), 10.0))


def _usage_payload_from_overview(
    overview: ProviderUsageOverview,
    *,
    compact: bool,
    include_raw: bool,
    warm_usage_summary: bool = True,
) -> dict[str, Any]:
    normalized = coalesce_usage_overview_families(overview)
    normalized = refresh_usage_overview_limit_coverage(
        normalized,
        warm_usage_summary=warm_usage_summary,
    )
    if compact:
        return compact_usage_overview_payload(
            normalized,
            include_raw=include_raw,
        )
    return normalized.model_dump(mode="json")


def usage_overview_payload_from_snapshots(*, compact: bool = False, include_raw: bool = False) -> dict[str, Any]:
    return _usage_payload_from_overview(
        usage_overview_from_snapshots(),
        compact=compact,
        include_raw=include_raw,
        warm_usage_summary=False,
    )


def cached_usage_overview_payload(
    *,
    force_refresh: bool = False,
    compact: bool = False,
    include_raw: bool = False,
) -> dict[str, Any]:
    params = {"compact": bool(compact), "include_raw": bool(include_raw)}
    return _endpoint_cached_payload(
        "automation_usage_overview",
        fresh_ttl_seconds=180.0,
        refresh_producer=lambda: _usage_payload_from_overview(
            collect_usage_overview(force_refresh=True),
            compact=compact,
            include_raw=include_raw,
        ),
        fallback_producer=lambda: _usage_payload_from_overview(
            usage_overview_from_snapshots(),
            compact=compact,
            include_raw=include_raw,
        ),
        params=params,
        force_refresh=force_refresh,
    )


def latest_usage_overview_payload(
    *,
    compact: bool = False,
    include_raw: bool = False,
) -> dict[str, Any]:
    params = {"compact": bool(compact), "include_raw": bool(include_raw)}
    return _endpoint_cached_or_fallback_payload(
        "automation_usage_overview",
        fallback_producer=lambda: _usage_payload_from_overview(
            usage_overview_from_snapshots(),
            compact=compact,
            include_raw=include_raw,
            warm_usage_summary=False,
        ),
        params=params,
    )


def refresh_usage_overview_payload(
    *,
    compact: bool = False,
    include_raw: bool = False,
) -> dict[str, Any]:
    params = {"compact": bool(compact), "include_raw": bool(include_raw)}
    payload = _usage_payload_from_overview(
        collect_usage_overview(force_refresh=True),
        compact=compact,
        include_raw=include_raw,
    )
    _endpoint_cache_write("automation_usage_overview", payload, params=params)
    return payload


def cached_usage_alerts_payload(
    *,
    threshold_ratio: float = 0.2,
    force_refresh: bool = False,
) -> dict[str, Any]:
    ratio = max(0.0, min(float(threshold_ratio), 1.0))
    params = {"threshold_ratio": round(ratio, 6)}
    return _endpoint_cached_payload(
        "automation_usage_alerts",
        fresh_ttl_seconds=120.0,
        refresh_producer=lambda: evaluate_usage_alerts(
            threshold_ratio=ratio,
            force_refresh=True,
        ).model_dump(mode="json"),
        fallback_producer=lambda: evaluate_usage_alerts_from_snapshots(threshold_ratio=ratio).model_dump(mode="json"),
        params=params,
        force_refresh=force_refresh,
    )


def cached_provider_readiness_payload(
    *,
    required_providers: list[str] | None = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    required = sorted(set(required_providers or []))
    params = {"required_providers": required}
    return _endpoint_cached_payload(
        "automation_usage_readiness",
        fresh_ttl_seconds=120.0,
        refresh_producer=lambda: provider_readiness_report(
            required_providers=required or None,
            force_refresh=True,
        ).model_dump(mode="json"),
        fallback_producer=lambda: provider_readiness_report_from_snapshots(
            required_providers=required or None,
        ).model_dump(mode="json"),
        params=params,
        force_refresh=force_refresh,
    )


def latest_provider_readiness_payload(
    *,
    required_providers: list[str] | None = None,
) -> dict[str, Any]:
    required = sorted(set(required_providers or []))
    params = {"required_providers": required}
    return _endpoint_cached_or_fallback_payload(
        "automation_usage_readiness",
        fallback_producer=lambda: provider_readiness_report_from_snapshots(
            required_providers=required or None,
        ).model_dump(mode="json"),
        params=params,
    )


def refresh_provider_readiness_payload(
    *,
    required_providers: list[str] | None = None,
) -> dict[str, Any]:
    required = sorted(set(required_providers or []))
    params = {"required_providers": required}
    payload = provider_readiness_report(
        required_providers=required or None,
        force_refresh=True,
    ).model_dump(mode="json")
    _endpoint_cache_write("automation_usage_readiness", payload, params=params)
    return payload


def cached_provider_validation_payload(
    *,
    required_providers: list[str] | None = None,
    runtime_window_seconds: int = 86400,
    min_execution_events: int = 1,
    force_refresh: bool = False,
) -> dict[str, Any]:
    required = sorted(set(required_providers or []))
    window = max(60, min(int(runtime_window_seconds), 2592000))
    min_events = max(1, min(int(min_execution_events), 50))
    params = {
        "required_providers": required,
        "runtime_window_seconds": window,
        "min_execution_events": min_events,
    }
    if force_refresh:
        payload = provider_validation_report(
            required_providers=required or None,
            runtime_window_seconds=window,
            min_execution_events=min_events,
            force_refresh=True,
        ).model_dump(mode="json")
        _endpoint_cache_write("automation_usage_provider_validation", payload, params=params)
        return payload
    return _endpoint_cached_payload(
        "automation_usage_provider_validation",
        fresh_ttl_seconds=120.0,
        refresh_producer=lambda: provider_validation_report(
            required_providers=required or None,
            runtime_window_seconds=window,
            min_execution_events=min_events,
            force_refresh=True,
        ).model_dump(mode="json"),
        fallback_producer=lambda: provider_validation_report(
            required_providers=required or None,
            runtime_window_seconds=window,
            min_execution_events=min_events,
            force_refresh=False,
        ).model_dump(mode="json"),
        params=params,
        force_refresh=force_refresh,
    )


def _resolved_required_provider_set(
    required_providers: list[str] | None,
    *,
    active_counts: dict[str, int],
) -> set[str]:
    _ = active_counts
    if required_providers:
        requested = _dedupe_preserve_order(
            [
                _provider_family_name(item)
                for item in required_providers
                if _provider_family_name(item)
            ]
        )
        if requested:
            return set(requested)
    required = [
        _provider_family_name(item)
        for item in (required_providers or _required_providers_from_env())
        if _provider_family_name(item)
    ]
    required = _dedupe_preserve_order(required)
    required.extend(
        provider
        for provider in _explicit_required_internal_providers_from_env()
        if provider not in required
    )
    if required:
        return set(required)
    return set(_DEFAULT_REQUIRED_PROVIDERS)


def _provider_readiness_report_for_overview(
    *,
    overview: ProviderUsageOverview,
    required_set: set[str],
    active_counts: dict[str, int],
) -> ProviderReadinessReport:
    by_provider = {
        family: row
        for row in overview.providers
        if (family := _provider_family_name(row.provider))
    }

    rows: list[ProviderReadinessRow] = []
    blocking: list[str] = []
    recommendations: list[str] = []

    for provider in sorted(set(by_provider.keys()) | set(required_set)):
        snapshot = by_provider.get(provider)
        if provider in _LLM_PROVIDER_ALLOWLIST:
            configured = True
            missing: list[str] = []
            configured_notes = ["subscription_window_mode_active"]
        else:
            configured, missing, _present, configured_notes = _configured_status(provider)
        kind = snapshot.kind if snapshot is not None else str(_PROVIDER_CONFIG_RULES.get(provider, {}).get("kind", "custom"))
        status = snapshot.status if snapshot is not None else ("ok" if configured else "unavailable")
        is_required = provider in required_set

        severity = _provider_readiness_severity(provider=provider, status=status, is_required=is_required)
        _append_provider_readiness_blockers(
            provider=provider,
            status=status,
            severity=severity,
            blocking=blocking,
            recommendations=recommendations,
        )
        notes = _provider_readiness_notes(snapshot=snapshot, missing=missing, configured_notes=configured_notes)

        rows.append(
            ProviderReadinessRow(
                provider=provider,
                kind=str(kind),
                status=status,  # type: ignore[arg-type]
                required=is_required,
                configured=configured,
                severity=severity,  # type: ignore[arg-type]
                missing_env=missing,
                notes=notes,
            )
        )

    limit_telemetry = _limit_coverage_summary(
        overview.providers,
        required_providers=sorted(required_set),
        active_usage_counts=active_counts,
    )
    provider_limit_status = (
        limit_telemetry.get("required_or_active_provider_status")
        if isinstance(limit_telemetry, dict)
        else {}
    )
    if not isinstance(provider_limit_status, dict):
        provider_limit_status = {}

    for row in rows:
        provider_name = _normalize_provider_name(row.provider)
        state_row = provider_limit_status.get(provider_name)
        state = str(state_row.get("state") or "").strip() if isinstance(state_row, dict) else ""
        if state:
            row.notes = list(dict.fromkeys([*row.notes, f"limit_telemetry_state={state}"]))

    blocking = list(dict.fromkeys(blocking))
    recommendations = list(dict.fromkeys(recommendations))
    return ProviderReadinessReport(
        required_providers=sorted(required_set),
        all_required_ready=len(blocking) == 0,
        blocking_issues=blocking,
        recommendations=recommendations,
        providers=rows,
        limit_telemetry=limit_telemetry,
    )


def _provider_readiness_severity(*, provider: str, status: str, is_required: bool) -> str:
    if status == "ok":
        return "info"
    if is_required and provider in _READINESS_BLOCKING_REQUIRED_PROVIDER_ALLOWLIST:
        return "critical"
    return "warning"


def _append_provider_readiness_blockers(
    *,
    provider: str,
    status: str,
    severity: str,
    blocking: list[str],
    recommendations: list[str],
) -> None:
    if severity != "critical":
        return
    blocking.append(f"{provider}: status={status}")
    recommendations.append(
        f"Restore provider telemetry for '{provider}' and re-run /api/automation/usage/readiness."
    )


def _provider_readiness_notes(
    *,
    snapshot: ProviderUsageSnapshot | None,
    missing: list[str],
    configured_notes: list[str],
) -> list[str]:
    notes = list(snapshot.notes) if snapshot is not None else []
    if missing:
        notes.append(f"missing_env={','.join(missing)}")
    notes.extend(configured_notes)
    return list(dict.fromkeys(notes))


def provider_readiness_report(*, required_providers: list[str] | None = None, force_refresh: bool = True) -> ProviderReadinessReport:
    active_counts = _coalesce_usage_counts_by_family(_active_provider_usage_counts())
    required_set = _resolved_required_provider_set(required_providers, active_counts=active_counts)
    overview = coalesce_usage_overview_families(
        collect_usage_overview(force_refresh=force_refresh)
    )
    return _provider_readiness_report_for_overview(
        overview=overview,
        required_set=required_set,
        active_counts=active_counts,
    )


def provider_readiness_report_from_snapshots(
    *,
    required_providers: list[str] | None = None,
) -> ProviderReadinessReport:
    active_counts = _coalesce_usage_counts_by_family(_active_provider_usage_counts())
    required_set = _resolved_required_provider_set(required_providers, active_counts=active_counts)
    overview = coalesce_usage_overview_families(usage_overview_from_snapshots())
    return _provider_readiness_report_for_overview(
        overview=overview,
        required_set=required_set,
        active_counts=active_counts,
    )


def _runtime_validation_rows(*, required_providers: list[str], runtime_window_seconds: int) -> dict[str, dict[str, Any]]:
    counts: dict[str, dict[str, Any]] = {}
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(60, min(runtime_window_seconds, 2592000)))

    def _providers_for_event(metadata: dict[str, Any]) -> set[str]:
        providers: set[str] = set()
        raw_provider = str(metadata.get("provider") or "").strip().lower()
        if raw_provider and str(metadata.get("tool_name") or "").strip() == "provider_validation_probe":
            providers.add(raw_provider)
        explicit = _normalize_provider_name(raw_provider)
        if explicit:
            providers.add(explicit)

        executor = str(metadata.get("executor") or "").strip().lower()
        model = str(metadata.get("model") or "").strip()
        model_lower = model.lower()
        worker_id = str(metadata.get("worker_id") or "").strip().lower()
        agent_id = str(metadata.get("agent_id") or "").strip().lower()
        repeatable_tool_call = str(metadata.get("repeatable_tool_call") or "").strip().lower()

        inferred = _infer_provider_from_model(model)
        if inferred:
            providers.add(inferred)
        if model_lower.startswith("codex/"):
            providers.add("openai")
        if executor == "openrouter":
            providers.add("openrouter")
        if executor == "codex":
            providers.add("openai")
            providers.add("codex")
        if worker_id.startswith("openai-codex") or agent_id.startswith("openai-codex"):
            providers.add("openai")
        if "codex" in model_lower or repeatable_tool_call.startswith("codex "):
            providers.add("openai")

        return {item for item in providers if item}

    explicit_events_path = str(os.getenv("RUNTIME_EVENTS_PATH", "")).strip()
    use_explicit_events_file = False
    if explicit_events_path:
        try:
            from app.services import runtime_event_store

            use_explicit_events_file = bool(runtime_event_store.enabled())
        except Exception:
            use_explicit_events_file = False
    if use_explicit_events_file:
        events: list[RuntimeEvent] = []
        path = Path(explicit_events_path)
        if path.exists():
            try:
                with path.open(encoding="utf-8") as handle:
                    payload = json.load(handle)
            except (OSError, json.JSONDecodeError):
                payload = {}
            raw_events = payload.get("events") if isinstance(payload, dict) else payload
            if isinstance(raw_events, list):
                for raw in raw_events:
                    if not isinstance(raw, dict):
                        continue
                    try:
                        event = RuntimeEvent(**raw)
                    except Exception:
                        continue
                    recorded_at = event.recorded_at
                    if recorded_at.tzinfo is None:
                        event.recorded_at = recorded_at.replace(tzinfo=timezone.utc)
                    events.append(event)
        events.sort(key=lambda item: item.recorded_at, reverse=True)
        events = events[:2000]
    else:
        try:
            from app.services import runtime_service

            events = runtime_service.list_events(limit=2000)
        except Exception:
            events = []

    for event in events:
        recorded_at = getattr(event, "recorded_at", None)
        if not isinstance(recorded_at, datetime) or recorded_at < cutoff:
            continue
        metadata = getattr(event, "metadata", {}) or {}
        if not isinstance(metadata, dict):
            continue
        providers = _providers_for_event(metadata)
        if not providers:
            continue
        for provider in providers:
            bucket = counts.setdefault(
                provider,
                {"usage_events": 0, "successful_events": 0, "last_event_at": None, "notes": []},
            )
            bucket["usage_events"] += 1
            if int(getattr(event, "status_code", 0)) < 400:
                bucket["successful_events"] += 1
            prev = bucket["last_event_at"]
            if prev is None or recorded_at > prev:
                bucket["last_event_at"] = recorded_at

    for provider in required_providers:
        counts.setdefault(provider, {"usage_events": 0, "successful_events": 0, "last_event_at": None, "notes": []})
    return counts


def _provider_subscription_window_buckets(snapshot: ProviderUsageSnapshot | None) -> set[str]:
    if snapshot is None:
        return set()
    buckets: set[str] = set()
    for metric in snapshot.metrics:
        if metric.limit is None or metric.limit <= 0 or metric.remaining is None:
            continue
        bucket = _metric_window_bucket(metric.window)
        if bucket in {"hourly", "weekly"}:
            buckets.add(bucket)
    return buckets


def _provider_has_full_subscription_windows(snapshot: ProviderUsageSnapshot | None) -> bool:
    buckets = _provider_subscription_window_buckets(snapshot)
    return "hourly" in buckets and "weekly" in buckets


def _build_provider_validation_report(
    *,
    required: list[str],
    overview: ProviderUsageOverview,
    readiness: ProviderReadinessReport,
    runtime_rows: dict[str, dict[str, Any]],
    runtime_window_seconds: int,
    min_execution_events: int,
) -> ProviderValidationReport:
    usage_by_provider = {
        family: row
        for row in overview.providers
        if (family := _provider_family_name(row.provider))
    }
    readiness_by_provider = {
        _normalize_provider_name(row.provider): row
        for row in readiness.providers
        if _normalize_provider_name(row.provider)
    }

    rows: list[ProviderValidationRow] = []
    blocking: list[str] = []
    min_events = max(1, min(int(min_execution_events), 50))

    for provider in required:
        readiness_row = readiness_by_provider.get(provider) or readiness_by_provider.get(_normalize_provider_name(provider))
        # Codex must not inherit openai's snapshot; it requires its own execution events for validation.
        family = _provider_family_name(provider)
        usage_snapshot = usage_by_provider.get(provider) or (
            usage_by_provider.get(family) if provider != "codex" else None
        )
        _default_runtime_row: dict[str, Any] = {"usage_events": 0, "successful_events": 0, "last_event_at": None, "notes": []}
        _rt_raw = runtime_rows.get(provider, _default_runtime_row)
        if provider != "codex" and not int(_rt_raw.get("usage_events") or 0):
            _rt_normalized = runtime_rows.get(_normalize_provider_name(provider)) or runtime_rows.get(family)
            if _rt_normalized and int(_rt_normalized.get("usage_events") or 0):
                _rt_raw = _rt_normalized
        runtime_row = _rt_raw
        configured = bool(readiness_row.configured) if readiness_row is not None else False
        readiness_status = readiness_row.status if readiness_row is not None else "unavailable"
        usage_events = int(runtime_row.get("usage_events") or 0)
        successful_events = int(runtime_row.get("successful_events") or 0)
        llm_provider = provider in _LLM_PROVIDER_ALLOWLIST
        runtime_validated_provider = provider == "codex"
        if llm_provider:
            execution_validated = _provider_has_full_subscription_windows(usage_snapshot)
        elif runtime_validated_provider:
            execution_validated = successful_events >= min_events
        elif usage_snapshot is not None:
            execution_validated = readiness_status == "ok"
        else:
            execution_validated = successful_events >= min_events
        notes = list(readiness_row.notes) if readiness_row is not None else []
        if llm_provider and not execution_validated:
            buckets = _provider_subscription_window_buckets(usage_snapshot)
            notes.append(
                "needs_subscription_windows=hourly+weekly"
                if not buckets
                else f"needs_subscription_windows_missing={','.join(sorted({'hourly', 'weekly'} - buckets))}"
            )
        elif runtime_validated_provider:
            if usage_events < min_events:
                notes.append(f"needs_runtime_events>={min_events}")
            if successful_events < min_events:
                notes.append(f"needs_successful_events>={min_events}")
        elif not llm_provider and usage_snapshot is not None and readiness_status != "ok":
            notes.append("needs_provider_ready_status=ok")
        elif not llm_provider and usage_snapshot is None:
            if usage_events < min_events:
                notes.append(f"needs_runtime_events>={min_events}")
            if successful_events < min_events:
                notes.append(f"needs_successful_events>={min_events}")
        notes = list(dict.fromkeys(notes))

        if readiness_status != "ok" or not execution_validated:
            if llm_provider:
                buckets = _provider_subscription_window_buckets(usage_snapshot)
                blocking.append(
                    f"{provider}: readiness_status={readiness_status}, "
                    f"subscription_windows={'+'.join(sorted(buckets)) or 'missing'}"
                )
            elif runtime_validated_provider:
                blocking.append(
                    f"{provider}: configured={configured}, readiness_status={readiness_status}, "
                    f"successful_events={successful_events}/{min_events}"
                )
            elif usage_snapshot is None:
                blocking.append(
                    f"{provider}: configured={configured}, readiness_status={readiness_status}, "
                    f"successful_events={successful_events}/{min_events}"
                )
            else:
                blocking.append(f"{provider}: readiness_status={readiness_status}")

        row_provider = _normalize_provider_name(provider) if provider == "openai-codex" else provider
        rows.append(
            ProviderValidationRow(
                provider=row_provider,
                configured=configured,
                readiness_status=readiness_status,
                usage_events=usage_events,
                successful_events=successful_events,
                validated_execution=execution_validated,
                last_event_at=runtime_row.get("last_event_at"),
                notes=notes,
            )
        )

    return ProviderValidationReport(
        required_providers=required,
        runtime_window_seconds=max(60, min(runtime_window_seconds, 2592000)),
        min_execution_events=min_events,
        all_required_validated=len(blocking) == 0,
        blocking_issues=blocking,
        providers=rows,
    )


def provider_validation_report(
    *,
    required_providers: list[str] | None = None,
    runtime_window_seconds: int = 86400,
    min_execution_events: int = 1,
    force_refresh: bool = True,
) -> ProviderValidationReport:
    raw = [str(item).strip() for item in (required_providers or _validation_required_providers_from_env()) if str(item).strip()]
    required = _dedupe_preserve_order(raw)
    active_counts = _coalesce_usage_counts_by_family(_active_provider_usage_counts())
    required_set = _resolved_required_provider_set(required, active_counts=active_counts)
    overview = coalesce_usage_overview_families(
        collect_usage_overview(force_refresh=force_refresh)
    )
    readiness = provider_readiness_report(
        required_providers=sorted(required_set),
        force_refresh=force_refresh,
    )
    runtime_rows = _runtime_validation_rows(
        required_providers=required,
        runtime_window_seconds=runtime_window_seconds,
    )

    return _build_provider_validation_report(
        required=required,
        overview=overview,
        readiness=readiness,
        runtime_rows=runtime_rows,
        runtime_window_seconds=runtime_window_seconds,
        min_execution_events=min_execution_events,
    )
