"""Unified inventory service for ideas, questions, specs, implementations, and usage."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.config_loader import get_bool, get_float, get_str
from app.core.ttl_cache import ttl_cached
from app.models.agent import AgentTaskCreate, TaskType
from app.services import (
    agent_service,
    commit_evidence_service,
    idea_service,
    route_registry_service,
    runtime_service,
    spec_registry_service,
    value_lineage_service,
)

def _question_roi(value_to_whole: float, estimated_cost: float) -> float:
    if estimated_cost <= 0:
        return 0.0
    return round(float(value_to_whole) / float(estimated_cost), 4)


def _answer_roi(measured_delta: float | None, estimated_cost: float) -> float:
    if measured_delta is None or estimated_cost <= 0:
        return 0.0
    return round(float(measured_delta) / float(estimated_cost), 4)


_FLOW_STAGE_ORDER: tuple[str, ...] = ("spec", "process", "implementation", "validation")
_FLOW_STAGE_ESTIMATED_COST: dict[str, float] = {
    "spec": 2.0,
    "process": 3.0,
    "implementation": 5.0,
    "validation": 2.0,
}
_FLOW_STAGE_TASK_TYPE: dict[str, TaskType] = {
    "spec": TaskType.SPEC,
    "process": TaskType.SPEC,
    "implementation": TaskType.IMPL,
    "validation": TaskType.TEST,
}
logger = logging.getLogger("coherence.inventory")

_INVENTORY_CACHE: dict[str, dict[str, Any]] = {
    "system_lineage": {"expires_at": 0.0, "items": {}},
    "flow": {"expires_at": 0.0, "items": {}},
    "idea_cards": {"expires_at": 0.0, "items": {}},
}


def _inventory_cache_ttl_seconds() -> float:
    return max(1.0, get_float("inventory", "cache_ttl_seconds", 30.0))


def _inventory_timing_ms_threshold() -> float:
    return max(50.0, get_float("inventory", "timing_log_ms", 750.0))


def _inventory_timing_enabled() -> bool:
    return get_bool("inventory", "timing_enabled", False)


def _cache_key(*parts: object) -> str:
    return "|".join(str(part) for part in parts)


def _inventory_environment_cache_key() -> str:
    from app.services import unified_db as _udb
    return "|".join(
        [
            # Keys are written to the log, and the URL holds the password.
            f"db={hashlib.sha256(_udb.database_url().encode()).hexdigest()[:12]}",
            f"idea_portfolio={get_str('storage', 'idea_portfolio_path')}",
            f"value_lineage={get_str('storage', 'value_lineage_path')}",
            f"runtime_events={get_str('runtime', 'events_path')}",
            f"runtime_idea_map={get_str('runtime', 'idea_map_path')}",
        ]
    )


def _clone_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """An independent copy of a response payload.

    These payloads are JSON by construction (they leave as HTTP responses), and a JSON round-trip
    copies the 16 MB flow payload in 0.35 s where deepcopy takes 1.2 s — that deepcopy was the whole
    "warm" cost of /api/inventory/flow. A payload that is not JSON-shaped is still deep-copied.
    """
    try:
        return json.loads(json.dumps(payload))
    except (TypeError, ValueError):
        return copy.deepcopy(payload)


def _read_inventory_cache(cache_name: str, key: str) -> dict[str, Any] | None:
    cache = _INVENTORY_CACHE.get(cache_name, {})
    if not isinstance(cache, dict):
        return None
    if cache.get("expires_at", 0.0) <= time.time():
        return None
    items = cache.get("items", {})
    if not isinstance(items, dict):
        return None
    cached_payload = items.get(key)
    if not isinstance(cached_payload, dict):
        return None
    try:
        return _clone_payload(cached_payload)
    except Exception:
        return None


def _write_inventory_cache(cache_name: str, key: str, payload: dict[str, Any]) -> None:
    cache = _INVENTORY_CACHE.setdefault(cache_name, {"expires_at": 0.0, "items": {}})
    items = cache.setdefault("items", {})
    try:
        items[key] = _clone_payload(payload)
    except Exception:
        items[key] = payload
    cache["expires_at"] = time.time() + _inventory_cache_ttl_seconds()


def _row_signature(rows: list[dict[str, Any]] | None) -> str:
    if not isinstance(rows, list) or not rows:
        return "rows=0"
    first = rows[0] if isinstance(rows[0], dict) else {}
    last = rows[-1] if isinstance(rows[-1], dict) else {}
    if not isinstance(first, dict):
        first = {}
    if not isinstance(last, dict):
        last = {}
    return "rows=%s:first=%s:last=%s" % (
        len(rows),
        str(first.get("id") or "").strip(),
        str(last.get("id") or "").strip(),
    )


def _flow_unblock_fingerprint(idea_id: str, blocking_stage: str) -> str:
    payload = f"flow-unblock::{idea_id.strip().lower()}::{blocking_stage.strip().lower()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _clamp_confidence(value: Any) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(numeric, 1.0))


def _build_unblock_direction(
    idea_id: str,
    idea_name: str,
    blocking_stage: str,
    blocked_stages: list[str],
    spec_ids: list[str],
) -> str:
    blocked_text = ", ".join(blocked_stages) if blocked_stages else "flow completion"
    if blocking_stage == "spec":
        return (
            f"Unblock idea '{idea_id}' ({idea_name}) by adding/updating spec coverage. "
            f"This unlocks: {blocked_text}. Define acceptance checks and link to process and implementation."
        )
    if blocking_stage == "process":
        spec_hint = ", ".join(spec_ids[:5]) if spec_ids else "linked spec"
        return (
            f"Unblock idea '{idea_id}' ({idea_name}) by defining process and pseudocode grounded in {spec_hint}. "
            f"This unlocks: {blocked_text}."
        )
    if blocking_stage == "implementation":
        return (
            f"Unblock idea '{idea_id}' ({idea_name}) by implementing the tracked spec/process artifacts "
            f"and linking code references. This unlocks: {blocked_text}."
        )
    return (
        f"Unblock idea '{idea_id}' ({idea_name}) by validating the current implementation "
        "with local, CI, deploy, and e2e evidence updates."
    )


def _build_flow_interdependencies(
    *,
    idea_id: str,
    idea_name: str,
    spec_tracked: bool,
    process_tracked: bool,
    implementation_tracked: bool,
    validation_tracked: bool,
    spec_ids: list[str],
    idea_value_gap: float,
    idea_confidence: float,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    stage_tracked = {
        "spec": bool(spec_tracked),
        "process": bool(process_tracked),
        "implementation": bool(implementation_tracked),
        "validation": bool(validation_tracked),
    }
    missing = [stage for stage in _FLOW_STAGE_ORDER if not stage_tracked[stage]]
    if not missing:
        return (
            {
                "blocked": False,
                "blocking_stage": None,
                "upstream_required": [],
                "downstream_blocked": [],
                "estimated_unblock_cost": 0.0,
                "estimated_unblock_value": 0.0,
                "unblock_priority_score": 0.0,
                "task_fingerprint": None,
                "next_unblock_task": None,
            },
            None,
        )

    blocking_stage = missing[0]
    stage_index = _FLOW_STAGE_ORDER.index(blocking_stage)
    upstream_required = list(_FLOW_STAGE_ORDER[:stage_index])
    downstream_blocked = [stage for stage in _FLOW_STAGE_ORDER[stage_index + 1 :] if not stage_tracked[stage]]
    stage_cost = float(_FLOW_STAGE_ESTIMATED_COST.get(blocking_stage, 1.0))
    confidence = _clamp_confidence(idea_confidence)
    value_gap = max(float(idea_value_gap), 0.0)
    unlock_multiplier = (len(downstream_blocked) + 1) / max(1.0, float(len(_FLOW_STAGE_ORDER)))
    unlock_value = round(value_gap * confidence * unlock_multiplier, 4)
    priority_score = _question_roi(unlock_value, stage_cost)
    fingerprint = _flow_unblock_fingerprint(idea_id, blocking_stage)
    direction = _build_unblock_direction(
        idea_id=idea_id,
        idea_name=idea_name,
        blocking_stage=blocking_stage,
        blocked_stages=downstream_blocked,
        spec_ids=spec_ids,
    )
    task_type = _FLOW_STAGE_TASK_TYPE.get(blocking_stage, TaskType.IMPL)
    candidate = {
        "idea_id": idea_id,
        "idea_name": idea_name,
        "blocking_stage": blocking_stage,
        "upstream_required": upstream_required,
        "downstream_blocked": downstream_blocked,
        "estimated_unblock_cost": stage_cost,
        "estimated_unblock_value": unlock_value,
        "unblock_priority_score": priority_score,
        "task_fingerprint": fingerprint,
        "task_type": task_type.value,
        "direction": direction,
    }

    return (
        {
            "blocked": True,
            "blocking_stage": blocking_stage,
            "upstream_required": upstream_required,
            "downstream_blocked": downstream_blocked,
            "estimated_unblock_cost": stage_cost,
            "estimated_unblock_value": unlock_value,
            "unblock_priority_score": priority_score,
            "task_fingerprint": fingerprint,
            "next_unblock_task": {
                "task_type": task_type.value,
                "direction": direction,
            },
        },
        candidate,
    )


_SPEC_DISCOVERY_CACHE: dict[str, Any] = {"expires_at": 0.0, "items": [], "source": "none"}
_SPEC_DISCOVERY_CACHE_TTL_SECONDS = 300.0
_EVIDENCE_DISCOVERY_CACHE: dict[str, Any] = {"expires_at": 0.0, "items": [], "source": "none"}
_EVIDENCE_DISCOVERY_CACHE_TTL_SECONDS = 180.0
_DB_EVIDENCE_CACHE: dict[str, Any] = {"expires_at": 0.0, "items": []}
_DB_EVIDENCE_CACHE_TTL_SECONDS = 60.0
def _project_root() -> Path:
    configured = get_str("inventory", "project_root")
    if configured:
        configured_path = Path(configured).expanduser().resolve()
        if configured_path.exists():
            return configured_path

    source_path = Path(__file__).resolve()

    for candidate in [source_path, *source_path.parents]:
        if (candidate / "api" / "app").exists():
            return candidate

    for candidate in [source_path, *source_path.parents]:
        if (candidate / "app").exists() and (candidate / "scripts").exists():
            return candidate
    return source_path.parents[3]


def _tracking_repository() -> str:
    return get_str("inventory", "tracking_repository") or "seeker71/Coherence-Network"


def _tracking_ref() -> str:
    return get_str("inventory", "tracking_repository_ref") or "main"


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = get_str("github", "token") or get_str("github", "api_token")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _idea_api_path(idea_id: str) -> str:
    return f"/api/ideas/{quote(str(idea_id), safe='')}"


def _spec_api_path(spec_id: str) -> str:
    return f"/api/spec-registry/{quote(str(spec_id), safe='')}"


def _sort_spec_items(rows: list[dict]) -> list[dict]:
    def key(row: dict) -> tuple[int, int, str]:
        spec_id = str(row.get("spec_id") or "")
        if spec_id.isdigit():
            return (0, int(spec_id), "")
        return (1, 0, spec_id)

    return sorted(rows, key=key)


def _normalize_spec_item(row: dict[str, Any]) -> dict[str, Any]:
    spec_id = str(row.get("spec_id") or "").strip()
    path_value = str(row.get("path") or "").strip()
    api_path = str(row.get("api_path") or "").strip()

    source_path = str(row.get("source_path") or "").strip()
    if path_value.startswith("specs/") and not source_path:
        source_path = path_value

    if not api_path and spec_id:
        api_path = _spec_api_path(spec_id)

    normalized = dict(row)
    if api_path:
        normalized["api_path"] = api_path
        normalized["path"] = api_path
    if source_path:
        normalized["source_path"] = source_path
    return normalized


def _discover_specs_local(limit: int = 300) -> list[dict]:
    specs_dir = _project_root() / "specs"
    if not specs_dir.exists():
        return []
    files = sorted(specs_dir.glob("*.md"))
    out: list[dict] = []
    for path in files[: max(1, min(limit, 2000))]:
        stem = path.stem
        if stem.upper() in ("INDEX", "TEMPLATE"):
            continue
        # Full stem is the spec_id — slugs are plain, no numeric prefix to strip
        spec_id = stem
        title = stem.replace("-", " ")
        try:
            for line in path.read_text(encoding="utf-8").splitlines()[:8]:
                if line.lstrip().startswith("#"):
                    title = line.lstrip("#").strip()
                    break
        except OSError:
            pass
        out.append(
            _normalize_spec_item(
                {
                    "spec_id": spec_id,
                    "title": title,
                    "path": f"specs/{path.name}",
                }
            )
        )
    return _sort_spec_items(out)


def _discover_specs_from_github(limit: int = 300, timeout: float = 8.0) -> list[dict]:
    now = time.time()
    cached = _SPEC_DISCOVERY_CACHE.get("items")
    if isinstance(cached, list) and _SPEC_DISCOVERY_CACHE.get("expires_at", 0.0) > now:
        return [item for item in cached if isinstance(item, dict)][: max(1, min(limit, 2000))]

    repository = _tracking_repository()
    ref = _tracking_ref()
    url = f"https://api.github.com/repos/{repository}/contents/specs"
    out: list[dict] = []
    try:
        with httpx.Client(timeout=timeout, headers=_github_headers()) as client:
            response = client.get(url, params={"ref": ref})
            response.raise_for_status()
            rows = response.json()
        if not isinstance(rows, list):
            return []
        for row in rows[: max(1, min(limit, 2000))]:
            if not isinstance(row, dict):
                continue
            path = row.get("path")
            if not isinstance(path, str) or not path.startswith("specs/") or not path.endswith(".md"):
                continue
            name = row.get("name") if isinstance(row.get("name"), str) else Path(path).name
            stem = Path(name).stem
            if stem.upper() in ("INDEX", "TEMPLATE"):
                continue
            # Full stem is the spec_id — slugs are plain, no numeric prefix to strip
            spec_id = stem
            title = stem.replace("-", " ")
            out.append(
                _normalize_spec_item(
                    {
                        "spec_id": spec_id,
                        "title": title,
                        "path": path,
                    }
                )
            )
    except httpx.HTTPError:
        return []

    out = _sort_spec_items(out)
    _SPEC_DISCOVERY_CACHE["items"] = out
    _SPEC_DISCOVERY_CACHE["expires_at"] = now + _SPEC_DISCOVERY_CACHE_TTL_SECONDS
    _SPEC_DISCOVERY_CACHE["source"] = "github"
    return out


def _discover_specs(limit: int = 300) -> tuple[list[dict], str]:
    local = [_normalize_spec_item(item) for item in _discover_specs_local(limit=limit)]
    # If local checkout is sparse (e.g., deployment package without root specs), use GitHub source of truth.
    if len(local) >= 5:
        return local, "local"

    remote = [_normalize_spec_item(item) for item in _discover_specs_from_github(limit=limit)]
    if remote:
        if local:
            by_path = {str(item.get("path")): item for item in remote}
            for item in local:
                path = str(item.get("path"))
                if path and path not in by_path:
                    by_path[path] = item
            return _sort_spec_items(list(by_path.values())), "local+github"
        return remote, "github"

    if local:
        return local, "local"
    return [], "none"


def _build_lineage_idea_items(ideas_response: Any) -> list[dict[str, Any]]:
    return [
        {
            **item.model_dump(mode="json"),
            "api_path": _idea_api_path(item.id),
        }
        for item in ideas_response.ideas
    ]


def _build_lineage_question_rows(ideas_response: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    answered_questions: list[dict[str, Any]] = []
    unanswered_questions: list[dict[str, Any]] = []
    for idea in ideas_response.ideas:
        for q in idea.open_questions:
            row = {
                "idea_id": idea.id,
                "idea_api_path": _idea_api_path(idea.id),
                "idea_name": idea.name,
                "idea_type": getattr(getattr(idea, "idea_type", None), "value", "standalone"),
                "question": q.question,
                "value_to_whole": q.value_to_whole,
                "estimated_cost": q.estimated_cost,
                "question_roi": _question_roi(q.value_to_whole, q.estimated_cost),
                "answer": q.answer,
                "measured_delta": q.measured_delta,
                "answer_roi": _answer_roi(q.measured_delta, q.estimated_cost),
            }
            if q.answer:
                answered_questions.append(row)
            else:
                unanswered_questions.append(row)

    unanswered_questions.sort(key=lambda x: -float(x.get("question_roi") or 0.0))
    answered_questions.sort(
        key=lambda x: (
            -float(x.get("answer_roi") or 0.0),
            -float(x.get("question_roi") or 0.0),
        )
    )
    return answered_questions, unanswered_questions


def _build_lineage_link_rows(
    lineage_link_limit: int = 300,
    usage_event_limit: int = 1000,
) -> tuple[list[dict[str, Any]], list[Any], list[Any]]:
    links = value_lineage_service.list_links(limit=max(1, min(int(lineage_link_limit), 1000)))
    events = value_lineage_service.list_usage_events(limit=max(1, min(int(usage_event_limit), 5000)))
    rows: list[dict[str, Any]] = []
    for link in links:
        valuation = value_lineage_service.valuation(link.id)
        rows.append(
            {
                "lineage_id": link.id,
                "idea_id": link.idea_id,
                "idea_api_path": _idea_api_path(link.idea_id),
                "spec_id": link.spec_id,
                "spec_api_path": _spec_api_path(link.spec_id),
                "implementation_refs": link.implementation_refs,
                "estimated_cost": link.estimated_cost,
                "valuation": valuation.model_dump(mode="json") if valuation else None,
            }
        )
    return rows, links, events


def build_system_lineage_inventory(
    runtime_window_seconds: int = 3600,
    lineage_link_limit: int = 300,
    usage_event_limit: int = 1000,
    runtime_event_limit: int = 2000,
) -> dict:
    start_ms = time.perf_counter()
    cache_key = _cache_key(
        "system-lineage",
        runtime_window_seconds,
        lineage_link_limit,
        usage_event_limit,
        runtime_event_limit,
        _inventory_environment_cache_key(),
    )
    cached = _read_inventory_cache("system_lineage", cache_key)
    if cached is not None:
        if _inventory_timing_enabled():
            logger.warning("inventory_cache_hit endpoint=system-lineage key=%s", cache_key)
        return cached

    stage_timings: dict[str, float] = {}
    stage_start = time.perf_counter()
    ideas_response = idea_service.list_ideas()
    stage_timings["ideas"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()
    ideas = _build_lineage_idea_items(ideas_response)
    answered_questions, unanswered_questions = _build_lineage_question_rows(ideas_response)
    stage_timings["lineage_map"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()
    link_rows, links, events = _build_lineage_link_rows(
        lineage_link_limit=lineage_link_limit,
        usage_event_limit=usage_event_limit,
    )
    stage_timings["lineage_links"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    runtime_cutoff = datetime.now(timezone.utc) - timedelta(
        seconds=max(60, min(runtime_window_seconds, 60 * 60 * 24 * 30))
    )
    runtime_events = runtime_service.list_events(
        limit=runtime_event_limit,
        since=runtime_cutoff,
    )
    stage_timings["runtime_events"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()
    runtime_summary = [
        x.model_dump(mode="json")
        for x in runtime_service.summarize_by_idea(
            seconds=runtime_window_seconds,
            event_limit=runtime_event_limit,
            event_rows=runtime_events,
        )
    ]
    stage_timings["runtime_summary"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()
    spec_items, spec_source = _discover_specs()
    tracked_idea_ids = idea_service.list_tracked_idea_ids()
    stage_timings["spec_discovery"] = round((time.perf_counter() - stage_start) * 1000.0, 2)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ideas": {
            "summary": ideas_response.summary.model_dump(mode="json"),
            "items": ideas,
        },
        "questions": {
            "total": len(answered_questions) + len(unanswered_questions),
            "answered_count": len(answered_questions),
            "unanswered_count": len(unanswered_questions),
            "answered": answered_questions,
            "unanswered": unanswered_questions,
        },
        "specs": {
            "count": len(spec_items),
            "source": spec_source,
            "items": spec_items,
        },
        "implementation_usage": {
            "lineage_links_count": len(link_rows),
            "usage_events_count": len(events),
            "lineage_links": link_rows,
        },
        "runtime": {
            "window_seconds": runtime_window_seconds,
            "ideas": runtime_summary,
        },
        "tracking": {
            "tracked_idea_ids_count": len(tracked_idea_ids),
            "tracked_idea_ids": tracked_idea_ids,
            "tracked_ideas": [
                {"idea_id": idea_id, "api_path": _idea_api_path(idea_id)}
                for idea_id in tracked_idea_ids
            ],
            "spec_discovery_source": spec_source,
            "runtime_events_count": len(runtime_events),
            "commit_evidence_local_available": (_project_root() / "docs" / "system_audit").exists(),
        },
    }
    if _inventory_timing_enabled():
        payload["_timing_ms"] = stage_timings
    elapsed_ms = round((time.perf_counter() - start_ms) * 1000.0, 2)
    if _inventory_timing_enabled() and elapsed_ms >= _inventory_timing_ms_threshold():
        logger.warning(
            "inventory_timing endpoint=system-lineage elapsed_ms=%s cache=miss details=%s",
            elapsed_ms,
            ", ".join(f"{k}={v}ms" for k, v in stage_timings.items()),
        )
    _write_inventory_cache("system_lineage", cache_key, payload)
    return payload


def _commit_evidence_dir() -> Path:
    custom = get_str("commit_evidence", "directory")
    if custom:
        return Path(custom)
    return _project_root() / "docs" / "system_audit"


def _normalize_validation_status(value: Any) -> str:
    status = str(value or "").strip().lower()
    if status in {"pass", "fail", "pending"}:
        return status
    return "pending"


def _read_commit_evidence_records_from_files(evidence_dir: Path, limit: int) -> list[dict[str, Any]]:
    files: list[Path] = []
    if evidence_dir.exists():
        files = sorted(evidence_dir.glob("commit_evidence_*.json"))[: max(1, min(limit, 3000))]
    out: list[dict[str, Any]] = []
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        payload["_evidence_file"] = str(path)
        out.append(payload)
    return out


def _read_commit_evidence_records_from_github(limit: int) -> list[dict[str, Any]]:
    now = time.time()
    cached = _EVIDENCE_DISCOVERY_CACHE.get("items")
    if isinstance(cached, list) and _EVIDENCE_DISCOVERY_CACHE.get("expires_at", 0.0) > now:
        return [item for item in cached if isinstance(item, dict)][: max(1, min(limit, 3000))]

    repository = _tracking_repository()
    ref = _tracking_ref()
    list_url = f"https://api.github.com/repos/{repository}/contents/docs/system_audit"
    remote_out: list[dict[str, Any]] = []
    has_token = bool(get_str("github", "token") or get_str("github", "api_token"))
    try:
        with httpx.Client(timeout=8.0, headers=_github_headers()) as client:
            response = client.get(list_url, params={"ref": ref})
            response.raise_for_status()
            rows = response.json()
            if isinstance(rows, list):
                # Unauthenticated GitHub API calls are heavily rate-limited.
                remote_limit = min(limit, 200 if has_token else 20)
                evidence_rows = [
                    row
                    for row in rows
                    if isinstance(row, dict)
                    and isinstance(row.get("name"), str)
                    and row["name"].startswith("commit_evidence_")
                    and row["name"].endswith(".json")
                ]
                evidence_rows.sort(key=lambda row: str(row.get("name") or ""), reverse=True)
                evidence_rows = evidence_rows[: max(1, remote_limit)]
                for row in evidence_rows:
                    download_url = row.get("download_url")
                    if not isinstance(download_url, str) or not download_url:
                        continue
                    payload_resp = client.get(download_url)
                    if payload_resp.status_code != 200:
                        continue
                    try:
                        payload = payload_resp.json()
                    except ValueError:
                        continue
                    if not isinstance(payload, dict):
                        continue
                    payload["_evidence_file"] = str(row.get("path") or row.get("name") or "github")
                    remote_out.append(payload)
    except (httpx.HTTPError, TypeError):
        remote_out = []

    _EVIDENCE_DISCOVERY_CACHE["items"] = remote_out
    _EVIDENCE_DISCOVERY_CACHE["expires_at"] = now + _EVIDENCE_DISCOVERY_CACHE_TTL_SECONDS
    _EVIDENCE_DISCOVERY_CACHE["source"] = "github" if remote_out else "none"
    return remote_out


def _read_commit_evidence_records(limit: int = 400) -> list[dict[str, Any]]:
    """Read commit evidence from the unified DB (single source of truth).

    Falls back to file/github discovery only if the DB has no records,
    to bootstrap initial data.
    """
    from app.services import unified_db as _udb

    db_url = _udb.database_url()
    source_key = f"db:{db_url}"
    now = time.time()
    cached_source = str(_DB_EVIDENCE_CACHE.get("source_key", ""))
    if (
        cached_source == source_key
        and _DB_EVIDENCE_CACHE.get("expires_at", 0.0) > now
        and isinstance(_DB_EVIDENCE_CACHE.get("items"), list)
    ):
        requested_limit = max(1, min(int(limit), 5000))
        return [row for row in _DB_EVIDENCE_CACHE["items"][:requested_limit]]

    try:
        requested_limit = max(1, min(int(limit), 5000))
        rows = commit_evidence_service.list_records(limit=requested_limit)
        _DB_EVIDENCE_CACHE["expires_at"] = now + _DB_EVIDENCE_CACHE_TTL_SECONDS
        _DB_EVIDENCE_CACHE["items"] = rows
        _DB_EVIDENCE_CACHE["source_key"] = source_key
        if rows:
            return rows
    except Exception:
        logger.warning("DB evidence cache update failed", exc_info=True)

    # Bootstrap: no DB records yet — try files then github
    evidence_dir = _commit_evidence_dir()
    out = _read_commit_evidence_records_from_files(evidence_dir, limit)
    if out:
        return out
    return _read_commit_evidence_records_from_github(limit)


def _parse_record_datetime(record: dict[str, Any]) -> datetime:
    candidates = [
        record.get("updated_at"),
        record.get("created_at"),
        record.get("date"),
    ]
    for raw in candidates:
        if not isinstance(raw, str) or not raw.strip():
            continue
        value = raw.strip()
        try:
            if len(value) == 10 and value.count("-") == 2:
                return datetime.fromisoformat(f"{value}T00:00:00+00:00")
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except ValueError:
            continue
    return datetime.fromtimestamp(0, tz=timezone.utc)


def _latest_commit_evidence_records(limit: int = 20) -> list[dict[str, Any]]:
    requested = max(1, min(limit, 200))
    rows = _read_commit_evidence_records(limit=max(requested * 5, 200))
    sorted_rows = sorted(
        [row for row in rows if isinstance(row, dict)],
        key=lambda row: (
            _parse_record_datetime(row),
            str(row.get("_evidence_file") or ""),
        ),
        reverse=True,
    )
    return sorted_rows[:requested]


def build_commit_evidence_inventory(limit: int = 50) -> dict[str, Any]:
    requested = max(1, min(limit, 500))
    items = _latest_commit_evidence_records(limit=requested)
    info = commit_evidence_service.backend_info()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "limit": requested,
        "storage": info,
        "items": items,
    }


def _new_flow_row(idea_id: str, idea_name: str) -> dict[str, Any]:
    return {
        "idea_id": idea_id,
        "idea_name": idea_name,
        "_spec_ids": set(),
        "_task_ids": set(),
        "_thread_branches": set(),
        "_change_intents": set(),
        "_evidence_refs": set(),
        "_implementation_refs": set(),
        "_lineage_ids": set(),
        "_source_files": set(),
        "_public_endpoints": set(),
        "_contributors_all": set(),
        "_contributors_by_role": {},
        "_contributor_registry_ids": set(),
        "_contribution_ids": set(),
        "_asset_ids": set(),
        "process_evidence_count": 0,
        "usage_events_count": 0,
        "measured_value_total": 0.0,
        "runtime_events_count": 0,
        "runtime_total_ms": 0.0,
        "runtime_cost_estimate": 0.0,
        "validation_counts": {
            "local": {"pass": 0, "fail": 0, "pending": 0},
            "ci": {"pass": 0, "fail": 0, "pending": 0},
            "deploy": {"pass": 0, "fail": 0, "pending": 0},
            "e2e": {"pass": 0, "fail": 0, "pending": 0},
        },
        "phase_gate": {"pass_count": 0, "blocked_count": 0},
    }


def _add_contributor(flow: dict[str, Any], contributor_id: str, roles: list[str]) -> None:
    cid = str(contributor_id or "").strip()
    if not cid:
        return
    flow["_contributors_all"].add(cid)
    role_map = flow["_contributors_by_role"]
    for role in roles:
        normalized = str(role or "").strip().lower()
        if not normalized:
            continue
        if normalized not in role_map:
            role_map[normalized] = set()
        role_map[normalized].add(cid)


def _normalize_contributor_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _direct_idea_ids_from_contribution_metadata(metadata: Any) -> list[str]:
    if not isinstance(metadata, dict):
        return []
    out: set[str] = set()
    raw_single = metadata.get("idea_id")
    if isinstance(raw_single, str) and raw_single.strip():
        out.add(raw_single.strip())
    raw_multi = metadata.get("idea_ids")
    if isinstance(raw_multi, list):
        for item in raw_multi:
            if isinstance(item, str) and item.strip():
                out.add(item.strip())
    canonical: set[str] = set()
    for item in out:
        canonical_item = idea_service.canonical_discovered_idea_id(item)
        if canonical_item:
            canonical.add(canonical_item)
    return sorted(canonical)


def _sorted_limited(values: set[str], *, limit: int) -> tuple[list[str], int, bool]:
    rows = sorted(values)
    total = len(rows)
    if total <= limit:
        return rows, total, False
    return rows[:limit], total, True


# The list shape of the flow: per section, the keys a page reads, and `tracked` on every
# section (the stage state the dropped `chain` block echoed). Readers, 2026-10-21:
#   /flow (FlowItemCard, FlowSummaryCards, page filters): tracked flags, spec_ids, task_ids,
#     validation local/ci/e2e pass, contributors.all + total_unique, runtime_events_count,
#     usage_events_count, interdependencies blocked/blocking_stage/estimated_unblock_cost,
#     idea_signals confidence/value_gap.
#   /specs, /contributors, /demo: spec_ids, task_ids, implementation_refs, contributors.all,
#     contributors.by_role.
#   /specs/{spec_id}: thread_branches, source_files, evidence_refs, lineage_ids,
#     public_endpoints, contributors.by_role.
# The builder's full row is the detail shape — every other key: the total and truncation
# flag of each bounded list, chain, by_role_meta, assets, phase_gate, the deploy counts,
# registry contribution fields, the queue scores per item, task_fingerprint and the
# next-unblock direction paragraph. One idea (idea_id=) answers in the detail shape;
# detail=true asks for it over the whole list.
# Measured on production 2026-10-21: 4,597 ideas, 84 with anything tracked; the full list
# serialized to 16.1 MB. The shape is data: add a key here when a page starts reading it.
_FLOW_LIST_ITEM_KEYS: tuple[str, ...] = ("idea_id", "idea_name", "idea_classification")
_FLOW_LIST_SECTION_KEYS: dict[str, tuple[str, ...]] = {
    "spec": ("tracked", "spec_ids"),
    "process": ("tracked", "task_ids", "thread_branches", "evidence_refs", "source_files"),
    "implementation": (
        "tracked",
        "lineage_ids",
        "implementation_refs",
        "runtime_events_count",
        "runtime_total_ms",
        "runtime_cost_estimate",
    ),
    "validation": ("tracked", "local", "ci", "e2e", "public_endpoints"),
    "contributors": ("tracked", "total_unique", "all", "by_role"),
    "contributions": ("tracked", "usage_events_count", "measured_value_total"),
    "assets": ("tracked",),
    "interdependencies": ("blocked", "blocking_stage", "estimated_unblock_cost"),
    "idea_signals": ("value_gap", "confidence"),
}
FLOW_UNBLOCK_QUEUE_DEFAULT_LIMIT = 50


def flow_list_item(row: dict[str, Any]) -> dict[str, Any]:
    """One flow item in the list shape: the keys of `_FLOW_LIST_SECTION_KEYS`, nothing else."""
    item: dict[str, Any] = {key: row[key] for key in _FLOW_LIST_ITEM_KEYS if key in row}
    for section, keys in _FLOW_LIST_SECTION_KEYS.items():
        source = row.get(section)
        if isinstance(source, dict):
            item[section] = {key: source[key] for key in keys if key in source}
    return item


_FLOW_LINKS = ("spec", "process", "implementation", "validation", "contributors", "contributions", "assets")


def _is_linked_flow_item(row: dict[str, Any]) -> bool:
    """Whether anything is tracked for the idea; for most ideas nothing is yet."""
    return any(isinstance(row.get(name), dict) and row[name].get("tracked") for name in _FLOW_LINKS)


def project_flow_payload(
    payload: dict[str, Any],
    *,
    detail: bool,
    unblock_queue_limit: int | None,
    include_items: bool = True,
    linked_only: bool = False,
) -> dict[str, Any]:
    """The route's answer from the builder's payload.

    `detail` keeps the builder's full rows; otherwise each item takes the list shape.
    `unblock_queue_limit` bounds the queue (None keeps every row); `summary.queue_items`
    stays the whole count. `include_items=False` answers the summary and queue alone.
    `linked_only` keeps the items something is tracked for; the summary counts every idea still.
    The `filter` block records the shape so a reader can see what it was given.
    """
    queue = payload.get("unblock_queue")
    queue_rows = queue if isinstance(queue, list) else []
    items = payload.get("items")
    item_rows = items if isinstance(items, list) else []
    if linked_only:
        item_rows = [row for row in item_rows if isinstance(row, dict) and _is_linked_flow_item(row)]
    projected = {key: value for key, value in payload.items() if key not in ("unblock_queue", "items")}
    filter_block = payload.get("filter")
    projected["filter"] = {
        **(filter_block if isinstance(filter_block, dict) else {}),
        "detail": bool(detail),
        "unblock_queue_limit": unblock_queue_limit,
        "include_items": bool(include_items),
        "linked_only": bool(linked_only),
    }
    projected["unblock_queue"] = (
        list(queue_rows) if unblock_queue_limit is None else queue_rows[: max(0, int(unblock_queue_limit))]
    )
    if not include_items:
        projected["items"] = []
    elif detail:
        projected["items"] = list(item_rows)
    else:
        projected["items"] = [flow_list_item(row) for row in item_rows if isinstance(row, dict)]
    return projected


@ttl_cached(ttl_seconds=10)
def _flow_active_tasks() -> dict[str, dict[str, Any]]:
    """The active tasks by fingerprint, read once for the flows of many ideas."""
    return agent_service.active_tasks_by_fingerprint()


def build_spec_process_implementation_validation_flow(
    idea_id: str | None = None,
    include_internal_ideas: bool = False,
    runtime_window_seconds: int = 86400,
    contributor_rows: list[dict[str, Any]] | None = None,
    contribution_rows: list[dict[str, Any]] | None = None,
    asset_rows: list[dict[str, Any]] | None = None,
    spec_registry_limit: int = 200,
    lineage_link_limit: int = 180,
    usage_event_limit: int = 350,
    commit_evidence_limit: int = 200,
    runtime_event_limit: int = 600,
    list_item_limit: int = 12,
) -> dict[str, Any]:
    start_ms = time.perf_counter()
    bounded_list_item_limit = max(1, min(int(list_item_limit), 200))
    cache_key = _cache_key(
        "flow",
        idea_id or "",
        runtime_window_seconds,
        spec_registry_limit,
        lineage_link_limit,
        usage_event_limit,
        commit_evidence_limit,
        runtime_event_limit,
        bounded_list_item_limit,
        include_internal_ideas,
        _inventory_environment_cache_key(),
        _row_signature(contributor_rows),
        _row_signature(contribution_rows),
        _row_signature(asset_rows),
    )
    cached = _read_inventory_cache("flow", cache_key)
    if cached is not None:
        if _inventory_timing_enabled():
            logger.warning("inventory_cache_hit endpoint=flow key=%s", cache_key)
        return cached

    stage_timings: dict[str, float] = {}
    stage_start = time.perf_counter()
    ideas = idea_service.ideas_snapshot()
    stage_timings["ideas"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()
    idea_name_map = {item.id: item.name for item in ideas}
    idea_interfaces_map = {item.id: item.interfaces for item in ideas}
    idea_signal_map = {
        item.id: {
            "value_gap": round(max(item.potential_value - item.actual_value, 0.0), 4),
            "confidence": float(item.confidence),
            "estimated_cost": float(item.estimated_cost),
            "potential_value": float(item.potential_value),
            "actual_value": float(item.actual_value),
        }
        for item in ideas
    }

    stage_timings["idea_map"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()
    runtime_cutoff = datetime.now(timezone.utc) - timedelta(
        seconds=max(60, min(runtime_window_seconds, 60 * 60 * 24 * 30))
    )
    runtime_events = runtime_service.list_events(
        limit=runtime_event_limit,
        since=runtime_cutoff,
    )
    runtime_rows = runtime_service.summarize_by_idea(
        seconds=runtime_window_seconds,
        event_limit=runtime_event_limit,
        event_rows=runtime_events,
    )
    stage_timings["runtime_rows"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()
    runtime_by_idea: dict[str, dict[str, float]] = {}
    for row in runtime_rows:
        canonical_runtime_idea_id = idea_service.canonical_discovered_idea_id(getattr(row, "idea_id", ""))
        if not canonical_runtime_idea_id:
            continue
        bucket = runtime_by_idea.setdefault(
            canonical_runtime_idea_id,
            {"event_count": 0.0, "total_runtime_ms": 0.0, "runtime_cost_estimate": 0.0},
        )
        bucket["event_count"] += float(getattr(row, "event_count", 0) or 0)
        bucket["total_runtime_ms"] += float(getattr(row, "total_runtime_ms", 0.0) or 0.0)
        bucket["runtime_cost_estimate"] += float(getattr(row, "runtime_cost_estimate", 0.0) or 0.0)
    registry_specs = spec_registry_service.list_specs(limit=max(1, min(int(spec_registry_limit), 1000)))
    stage_timings["registry_specs"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    lineage_links = value_lineage_service.list_links(limit=max(1, min(int(lineage_link_limit), 1000)))
    usage_events = value_lineage_service.list_usage_events(limit=max(1, min(int(usage_event_limit), 5000)))

    usage_by_lineage_count: dict[str, int] = {}
    usage_by_lineage_value: dict[str, float] = {}
    for event in usage_events:
        usage_by_lineage_count[event.lineage_id] = usage_by_lineage_count.get(event.lineage_id, 0) + 1
        usage_by_lineage_value[event.lineage_id] = usage_by_lineage_value.get(event.lineage_id, 0.0) + float(event.value)
    stage_timings["lineage_and_usage"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    contributor_rows = contributor_rows or []
    contribution_rows = contribution_rows or []
    asset_rows = asset_rows or []
    known_asset_ids = {
        str(row.get("id")).strip()
        for row in asset_rows
        if isinstance(row, dict) and str(row.get("id") or "").strip()
    }
    stage_timings["contributor_input_shape"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    contributor_id_by_token: dict[str, set[str]] = {}
    for contributor in contributor_rows:
        if not isinstance(contributor, dict):
            continue
        contributor_id = str(contributor.get("id") or "").strip()
        if not contributor_id:
            continue
        token_candidates = {
            _normalize_contributor_token(contributor_id),
            _normalize_contributor_token(str(contributor.get("name") or "")),
            _normalize_contributor_token(str(contributor.get("email") or "")),
        }
        email = str(contributor.get("email") or "").strip().lower()
        if "@" in email:
            token_candidates.add(_normalize_contributor_token(email.split("@", 1)[0]))
        for token in token_candidates:
            if not token:
                continue
            contributor_id_by_token.setdefault(token, set()).add(contributor_id)
    stage_timings["contributor_token_index"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    evidence_records = _read_commit_evidence_records(limit=max(1, min(int(commit_evidence_limit), 3000)))
    stage_timings["evidence_records"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    requested_idea_id = idea_service.canonical_discovered_idea_id(idea_id) if idea_id else None
    discovered_ids: set[str] = set(idea_name_map.keys())
    discovered_ids.update(link.idea_id for link in lineage_links if link.idea_id)
    discovered_ids.update(
        str(spec.idea_id).strip()
        for spec in registry_specs
        if isinstance(spec.idea_id, str) and str(spec.idea_id).strip()
    )
    for record in evidence_records:
        raw_ids = record.get("idea_ids")
        if isinstance(raw_ids, list):
            for candidate in raw_ids:
                if isinstance(candidate, str) and candidate.strip():
                    discovered_ids.add(candidate.strip())

    canonical_discovered_ids = {
        canonical_id
        for candidate in discovered_ids
        if (canonical_id := idea_service.canonical_discovered_idea_id(candidate))
    }

    filtered_ids = sorted(canonical_discovered_ids)
    if idea_id:
        if requested_idea_id is None:
            filtered_ids = []
        else:
            filtered_ids = [item for item in filtered_ids if item == requested_idea_id]
    elif not include_internal_ideas:
        filtered_ids = [
            item
            for item in filtered_ids
            if not idea_service.is_internal_idea_id(item, idea_interfaces_map.get(item, []))
        ]
    stage_timings["discovered_ids"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    # Build per-idea graph skeleton from lineage/spec/evidence and compute
    # aggregate contribution-like counters.
    flows: dict[str, dict[str, Any]] = {}
    for current_idea_id in filtered_ids:
        flows[current_idea_id] = _new_flow_row(
            current_idea_id,
            idea_name_map.get(current_idea_id, current_idea_id),
        )

    def ensure(idea_key: str) -> dict[str, Any]:
        if idea_key not in flows:
            flows[idea_key] = _new_flow_row(idea_key, idea_name_map.get(idea_key, idea_key))
        return flows[idea_key]

    for link in lineage_links:
        current_idea_id = idea_service.canonical_discovered_idea_id(link.idea_id)
        if not current_idea_id:
            continue
        if requested_idea_id and current_idea_id != requested_idea_id:
            continue
        flow = ensure(current_idea_id)
        flow["_spec_ids"].add(link.spec_id)
        flow["_lineage_ids"].add(link.id)
        for ref in link.implementation_refs:
            if isinstance(ref, str) and ref.strip():
                flow["_implementation_refs"].add(ref.strip())
        _add_contributor(flow, str(link.contributors.idea or ""), ["idea"])
        _add_contributor(flow, str(link.contributors.spec or ""), ["spec"])
        _add_contributor(flow, str(link.contributors.implementation or ""), ["implementation"])
        _add_contributor(flow, str(link.contributors.review or ""), ["review"])
        flow["usage_events_count"] += int(usage_by_lineage_count.get(link.id, 0))
        flow["measured_value_total"] += float(usage_by_lineage_value.get(link.id, 0.0))

    for spec in registry_specs:
        spec_idea_id = idea_service.canonical_discovered_idea_id(str(spec.idea_id or "").strip())
        if not spec_idea_id:
            continue
        if requested_idea_id and spec_idea_id != requested_idea_id:
            continue
        flow = ensure(spec_idea_id)
        flow["_spec_ids"].add(spec.spec_id)
        if (spec.process_summary and str(spec.process_summary).strip()) or (
            spec.pseudocode_summary and str(spec.pseudocode_summary).strip()
        ):
            flow["process_evidence_count"] += 1
        if spec.implementation_summary and str(spec.implementation_summary).strip():
            flow["_implementation_refs"].add(f"spec-registry:{spec.spec_id}")

    # Graph-backed spec→idea links (single source of truth)
    try:
        from app.services import graph_service as _gs
        graph_specs = _gs.list_nodes(type="spec", limit=500).get("items", [])
        for gspec in graph_specs:
            gidea = str(gspec.get("idea_id") or "").strip()
            if not gidea:
                continue
            if requested_idea_id and gidea != requested_idea_id:
                continue
            flow = ensure(gidea)
            flow["_spec_ids"].add(gspec.get("id", gspec.get("spec_file", "")))
            if gspec.get("content_path"):
                flow["_source_files"].add(gspec["content_path"])
    except Exception:
        pass

    for record in evidence_records:
        raw_idea_ids = record.get("idea_ids")
        if not isinstance(raw_idea_ids, list):
            continue
        record_idea_ids: list[str] = []
        for item in raw_idea_ids:
            if not isinstance(item, str) or not item.strip():
                continue
            canonical_item = idea_service.canonical_discovered_idea_id(item.strip())
            if not canonical_item:
                continue
            if requested_idea_id and canonical_item != requested_idea_id:
                continue
            record_idea_ids.append(canonical_item)
        record_idea_ids = sorted(set(record_idea_ids))
        if not record_idea_ids:
            continue

        raw_spec_ids = record.get("spec_ids")
        spec_ids = [s.strip() for s in raw_spec_ids if isinstance(s, str) and s.strip()] if isinstance(raw_spec_ids, list) else []

        raw_task_ids = record.get("task_ids")
        task_ids = [s.strip() for s in raw_task_ids if isinstance(s, str) and s.strip()] if isinstance(raw_task_ids, list) else []

        raw_change_files = record.get("change_files")
        change_files = [
            item.strip()
            for item in raw_change_files
            if isinstance(item, str) and item.strip()
        ] if isinstance(raw_change_files, list) else []

        raw_evidence_refs = record.get("evidence_refs")
        evidence_refs = [
            item.strip()
            for item in raw_evidence_refs
            if isinstance(item, str) and item.strip()
        ] if isinstance(raw_evidence_refs, list) else []

        contributors = record.get("contributors") if isinstance(record.get("contributors"), list) else []
        local_status = _normalize_validation_status((record.get("local_validation") or {}).get("status"))
        ci_status = _normalize_validation_status((record.get("ci_validation") or {}).get("status"))
        deploy_status = _normalize_validation_status((record.get("deploy_validation") or {}).get("status"))
        e2e_status = _normalize_validation_status((record.get("e2e_validation") or {}).get("status"))
        phase_gate = record.get("phase_gate") if isinstance(record.get("phase_gate"), dict) else {}
        phase_pass = bool(phase_gate.get("can_move_next_phase"))

        thread_branch = str(record.get("thread_branch") or "").strip()
        change_intent = str(record.get("change_intent") or "").strip().lower()
        public_endpoints = (
            record.get("e2e_validation", {}).get("public_endpoints")
            if isinstance(record.get("e2e_validation"), dict)
            else []
        )

        for current_idea_id in record_idea_ids:
            flow = ensure(current_idea_id)
            flow["process_evidence_count"] += 1
            flow["validation_counts"]["local"][local_status] += 1
            flow["validation_counts"]["ci"][ci_status] += 1
            flow["validation_counts"]["deploy"][deploy_status] += 1
            flow["validation_counts"]["e2e"][e2e_status] += 1
            if phase_pass:
                flow["phase_gate"]["pass_count"] += 1
            else:
                flow["phase_gate"]["blocked_count"] += 1
            if thread_branch:
                flow["_thread_branches"].add(thread_branch)
            if change_intent:
                flow["_change_intents"].add(change_intent)
            for spec_id_value in spec_ids:
                flow["_spec_ids"].add(spec_id_value)
            for task_id_value in task_ids:
                flow["_task_ids"].add(task_id_value)
            for file_path in change_files:
                flow["_source_files"].add(file_path)
            for evidence_ref in evidence_refs:
                flow["_evidence_refs"].add(evidence_ref)
            if isinstance(public_endpoints, list):
                for endpoint in public_endpoints:
                    if isinstance(endpoint, str) and endpoint.strip():
                        flow["_public_endpoints"].add(endpoint.strip())
            for contributor in contributors:
                if not isinstance(contributor, dict):
                    continue
                cid = str(contributor.get("contributor_id") or "").strip()
                raw_roles = contributor.get("roles")
                roles = [role for role in raw_roles if isinstance(role, str)] if isinstance(raw_roles, list) else []
                _add_contributor(flow, cid, roles)
    stage_timings["skeleton_merge"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    for current_idea_id, runtime in runtime_by_idea.items():
        if requested_idea_id and current_idea_id != requested_idea_id:
            continue
        flow = ensure(current_idea_id)
        flow["runtime_events_count"] += int(runtime["event_count"])
        flow["runtime_total_ms"] += float(runtime["total_runtime_ms"])
        flow["runtime_cost_estimate"] += float(runtime["runtime_cost_estimate"])
    stage_timings["runtime_merge"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    contribution_by_id: dict[str, dict[str, Any]] = {}
    contributions_by_contributor_id: dict[str, list[dict[str, Any]]] = {}
    direct_contribs_by_idea: dict[str, list[dict[str, Any]]] = {}
    for row in contribution_rows:
        if not isinstance(row, dict):
            continue
        contribution_id = str(row.get("id") or "").strip()
        if contribution_id:
            contribution_by_id[contribution_id] = row
        contributor_id = str(row.get("contributor_id") or "").strip()
        if contributor_id:
            contributions_by_contributor_id.setdefault(contributor_id, []).append(row)
        for direct_idea_id in _direct_idea_ids_from_contribution_metadata(row.get("metadata")):
            direct_contribs_by_idea.setdefault(direct_idea_id, []).append(row)

    # Direct mapping: contribution metadata explicitly references idea ids.
    for current_idea_id, rows in direct_contribs_by_idea.items():
        if requested_idea_id and current_idea_id != requested_idea_id:
            continue
        flow = ensure(current_idea_id)
        for row in rows:
            contribution_id = str(row.get("id") or "").strip()
            if contribution_id:
                flow["_contribution_ids"].add(contribution_id)
            contributor_id = str(row.get("contributor_id") or "").strip()
            if contributor_id:
                flow["_contributor_registry_ids"].add(contributor_id)
                _add_contributor(flow, contributor_id, ["contribution"])
            asset_id = str(row.get("asset_id") or "").strip()
            if asset_id and (not known_asset_ids or asset_id in known_asset_ids):
                flow["_asset_ids"].add(asset_id)
    stage_timings["contribution_index"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    # Alias-based fallback: match evidence/lineage contributor handles to registry contributors.
    for flow in flows.values():
        for alias in list(flow["_contributors_all"]):
            token = _normalize_contributor_token(alias)
            if not token:
                continue
            resolved_ids = contributor_id_by_token.get(token, set())
            if not resolved_ids:
                continue
            for contributor_id in resolved_ids:
                flow["_contributor_registry_ids"].add(contributor_id)
                for row in contributions_by_contributor_id.get(contributor_id, []):
                    contribution_id = str(row.get("id") or "").strip()
                    if contribution_id:
                        flow["_contribution_ids"].add(contribution_id)
                    asset_id = str(row.get("asset_id") or "").strip()
                    if asset_id and (not known_asset_ids or asset_id in known_asset_ids):
                        flow["_asset_ids"].add(asset_id)
    stage_timings["contributor_alias_merge"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    # Ensure ALL portfolio ideas appear in the flow, even without runtime evidence.
    # This surfaces curated graph ideas with real differentiated scores.
    if not requested_idea_id:
        for portfolio_idea in ideas:
            pid = portfolio_idea.id
            if pid not in flows:
                flows[pid] = _new_flow_row(pid, portfolio_idea.name)
    stage_timings["portfolio_merge"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    items: list[dict[str, Any]] = []
    unblock_queue: list[dict[str, Any]] = []
    active_tasks = _flow_active_tasks()
    for current_idea_id in sorted(flows.keys()):
        if (
            requested_idea_id is None
            and not include_internal_ideas
            and idea_service.is_internal_idea_id(
                current_idea_id,
                idea_interfaces_map.get(current_idea_id, []),
            )
        ):
            continue
        flow = flows[current_idea_id]
        spec_count = len(flow["_spec_ids"])
        spec_ids = sorted(flow["_spec_ids"])
        process_tracked = bool(flow["process_evidence_count"] > 0 or flow["_task_ids"] or flow["_evidence_refs"])
        implementation_tracked = bool(flow["_lineage_ids"] or flow["_implementation_refs"])
        validation_tracked = bool(
            flow["validation_counts"]["local"]["pass"]
            or flow["validation_counts"]["ci"]["pass"]
            or flow["validation_counts"]["deploy"]["pass"]
            or flow["validation_counts"]["e2e"]["pass"]
            or flow["usage_events_count"] > 0
        )
        contributors_tracked = bool(flow["_contributors_all"])
        registry_contribution_count = len(flow["_contribution_ids"])
        registry_cost_total = round(
            sum(
                float((contribution_by_id.get(contribution_id) or {}).get("cost_amount") or 0.0)
                for contribution_id in flow["_contribution_ids"]
            ),
            4,
        )
        contributions_tracked = bool(
            flow["usage_events_count"] > 0
            or flow["measured_value_total"] > 0
            or registry_contribution_count > 0
        )
        idea_signals = idea_signal_map.get(
            current_idea_id,
            {"value_gap": 0.0, "confidence": 0.0, "estimated_cost": 0.0, "potential_value": 0.0, "actual_value": 0.0},
        )
        interdependencies, queue_candidate = _build_flow_interdependencies(
            idea_id=current_idea_id,
            idea_name=flow["idea_name"],
            spec_tracked=spec_count > 0,
            process_tracked=process_tracked,
            implementation_tracked=implementation_tracked,
            validation_tracked=validation_tracked,
            spec_ids=spec_ids,
            idea_value_gap=float(idea_signals.get("value_gap", 0.0)),
            idea_confidence=float(idea_signals.get("confidence", 0.0)),
        )
        if queue_candidate is not None:
            fingerprint = str(queue_candidate.get("task_fingerprint") or "")
            active_task = active_tasks.get(fingerprint) if fingerprint else None
            queue_candidate["active_task"] = (
                {
                    "id": active_task.get("id"),
                    "status": (
                        active_task["status"].value
                        if hasattr(active_task.get("status"), "value")
                        else str(active_task.get("status"))
                    ),
                    "claimed_by": active_task.get("claimed_by"),
                }
                if isinstance(active_task, dict)
                else None
            )
            unblock_queue.append(queue_candidate)

        task_ids, task_ids_total, task_ids_truncated = _sorted_limited(
            flow["_task_ids"], limit=bounded_list_item_limit
        )
        thread_branches, thread_branches_total, thread_branches_truncated = _sorted_limited(
            flow["_thread_branches"], limit=bounded_list_item_limit
        )
        change_intents, change_intents_total, change_intents_truncated = _sorted_limited(
            flow["_change_intents"], limit=bounded_list_item_limit
        )
        evidence_refs, evidence_refs_total, evidence_refs_truncated = _sorted_limited(
            flow["_evidence_refs"], limit=bounded_list_item_limit
        )
        source_files, source_files_total, source_files_truncated = _sorted_limited(
            flow["_source_files"], limit=bounded_list_item_limit
        )
        lineage_ids, lineage_ids_total, lineage_ids_truncated = _sorted_limited(
            flow["_lineage_ids"], limit=bounded_list_item_limit
        )
        implementation_refs, implementation_refs_total, implementation_refs_truncated = _sorted_limited(
            flow["_implementation_refs"], limit=bounded_list_item_limit
        )
        public_endpoints, public_endpoints_total, public_endpoints_truncated = _sorted_limited(
            flow["_public_endpoints"], limit=bounded_list_item_limit
        )
        contributor_registry_ids, contributor_registry_ids_total, contributor_registry_ids_truncated = _sorted_limited(
            flow["_contributor_registry_ids"], limit=bounded_list_item_limit
        )
        contribution_ids, contribution_ids_total, contribution_ids_truncated = _sorted_limited(
            flow["_contribution_ids"], limit=bounded_list_item_limit
        )
        # Source files from commit evidence and implementation refs are also tracked assets
        all_asset_ids = flow["_asset_ids"] | flow["_source_files"] | flow["_implementation_refs"]
        asset_ids, asset_ids_total, asset_ids_truncated = _sorted_limited(
            all_asset_ids, limit=bounded_list_item_limit
        )
        contributor_roles: dict[str, list[str]] = {}
        contributor_roles_meta: dict[str, dict[str, Any]] = {}
        for role, ids in sorted(flow["_contributors_by_role"].items(), key=lambda item: item[0]):
            role_ids, role_total, role_truncated = _sorted_limited(ids, limit=bounded_list_item_limit)
            contributor_roles[role] = role_ids
            contributor_roles_meta[role] = {
                "total": role_total,
                "truncated": role_truncated,
            }

        items.append(
            {
                "idea_id": current_idea_id,
                "idea_name": flow["idea_name"],
                "idea_classification": {
                    "internal": idea_service.is_internal_idea_id(
                        current_idea_id,
                        idea_interfaces_map.get(current_idea_id, []),
                    ),
                    "actionable": not idea_service.is_internal_idea_id(
                        current_idea_id,
                        idea_interfaces_map.get(current_idea_id, []),
                    ),
                },
                "spec": {
                    "count": spec_count,
                    "spec_ids": spec_ids,
                    "tracked": spec_count > 0,
                },
                "process": {
                    "tracked": process_tracked,
                    "evidence_count": flow["process_evidence_count"],
                    "task_ids": task_ids,
                    "task_ids_total": task_ids_total,
                    "task_ids_truncated": task_ids_truncated,
                    "thread_branches": thread_branches,
                    "thread_branches_total": thread_branches_total,
                    "thread_branches_truncated": thread_branches_truncated,
                    "change_intents": change_intents,
                    "change_intents_total": change_intents_total,
                    "change_intents_truncated": change_intents_truncated,
                    "evidence_refs": evidence_refs,
                    "evidence_refs_total": evidence_refs_total,
                    "evidence_refs_truncated": evidence_refs_truncated,
                    "source_files": source_files,
                    "source_files_total": source_files_total,
                    "source_files_truncated": source_files_truncated,
                },
                "implementation": {
                    "tracked": implementation_tracked,
                    "lineage_link_count": len(flow["_lineage_ids"]),
                    "lineage_ids": lineage_ids,
                    "lineage_ids_total": lineage_ids_total,
                    "lineage_ids_truncated": lineage_ids_truncated,
                    "implementation_refs": implementation_refs,
                    "implementation_refs_total": implementation_refs_total,
                    "implementation_refs_truncated": implementation_refs_truncated,
                    "runtime_events_count": flow["runtime_events_count"],
                    "runtime_total_ms": round(float(flow["runtime_total_ms"]), 4),
                    "runtime_cost_estimate": round(float(flow["runtime_cost_estimate"]), 8),
                },
                "validation": {
                    "tracked": validation_tracked,
                    "local": flow["validation_counts"]["local"],
                    "ci": flow["validation_counts"]["ci"],
                    "deploy": flow["validation_counts"]["deploy"],
                    "e2e": flow["validation_counts"]["e2e"],
                    "phase_gate": flow["phase_gate"],
                    "public_endpoints": public_endpoints,
                    "public_endpoints_total": public_endpoints_total,
                    "public_endpoints_truncated": public_endpoints_truncated,
                },
                "contributors": {
                    "tracked": contributors_tracked,
                    "total_unique": len(flow["_contributors_all"]),
                    "all": sorted(flow["_contributors_all"]),
                    "registry_ids": contributor_registry_ids,
                    "registry_ids_total": contributor_registry_ids_total,
                    "registry_ids_truncated": contributor_registry_ids_truncated,
                    "by_role": contributor_roles,
                    "by_role_meta": contributor_roles_meta,
                },
                "contributions": {
                    "tracked": contributions_tracked,
                    "usage_events_count": int(flow["usage_events_count"]),
                    "measured_value_total": round(float(flow["measured_value_total"]), 4),
                    "registry_contribution_count": registry_contribution_count,
                    "registry_total_cost": registry_cost_total,
                    "contribution_ids": contribution_ids,
                    "contribution_ids_total": contribution_ids_total,
                    "contribution_ids_truncated": contribution_ids_truncated,
                },
                "assets": {
                    "tracked": len(all_asset_ids) > 0,
                    "count": len(all_asset_ids),
                    "asset_ids": asset_ids,
                    "asset_ids_total": asset_ids_total,
                    "asset_ids_truncated": asset_ids_truncated,
                },
                "chain": {
                    "spec": "tracked" if spec_count > 0 else "missing",
                    "process": "tracked" if process_tracked else "missing",
                    "implementation": "tracked" if implementation_tracked else "missing",
                    "validation": "tracked" if validation_tracked else "missing",
                    "contributors": "tracked" if contributors_tracked else "missing",
                    "contributions": "tracked" if contributions_tracked else "missing",
                    "assets": "tracked" if len(all_asset_ids) > 0 else "missing",
                },
                "interdependencies": interdependencies,
                "idea_signals": {
                    "value_gap": round(float(idea_signals.get("value_gap", 0.0)), 4),
                    "confidence": round(float(idea_signals.get("confidence", 0.0)), 4),
                    "estimated_cost": round(float(idea_signals.get("estimated_cost", 0.0)), 4),
                    "potential_value": round(float(idea_signals.get("potential_value", 0.0)), 4),
                    "actual_value": round(float(idea_signals.get("actual_value", 0.0)), 4),
                },
            }
        )

    unblock_queue.sort(
        key=lambda row: (
            -float(row.get("unblock_priority_score") or 0.0),
            -len(row.get("downstream_blocked") or []),
            -float(row.get("estimated_unblock_value") or 0.0),
            str(row.get("idea_id") or ""),
        )
    )
    stage_timings["unblock_sort"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    summary = {
        "ideas": len(items),
        "actionable_ideas": sum(1 for row in items if row["idea_classification"]["actionable"]),
        "internal_ideas": sum(1 for row in items if row["idea_classification"]["internal"]),
        "with_spec": sum(1 for row in items if row["spec"]["tracked"]),
        "with_process": sum(1 for row in items if row["process"]["tracked"]),
        "with_implementation": sum(1 for row in items if row["implementation"]["tracked"]),
        "with_validation": sum(1 for row in items if row["validation"]["tracked"]),
        "with_contributors": sum(1 for row in items if row["contributors"]["tracked"]),
        "with_contributions": sum(1 for row in items if row["contributions"]["tracked"]),
        "with_assets": sum(1 for row in items if row["assets"]["tracked"]),
        "blocked_ideas": sum(1 for row in items if row["interdependencies"]["blocked"]),
        "blocked_actionable_ideas": sum(
            1
            for row in items
            if row["interdependencies"]["blocked"] and row["idea_classification"]["actionable"]
        ),
        "queue_items": len(unblock_queue),
    }
    stage_timings["summary_build"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    stage_start = time.perf_counter()

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runtime_window_seconds": runtime_window_seconds,
        "filter": {"idea_id": idea_id, "include_internal_ideas": include_internal_ideas},
        "summary": summary,
        "unblock_queue": unblock_queue,
        "items": items,
    }
    stage_timings["payload_build"] = round((time.perf_counter() - stage_start) * 1000.0, 2)
    if _inventory_timing_enabled():
        payload["_timing_ms"] = stage_timings
    elapsed_ms = round((time.perf_counter() - start_ms) * 1000.0, 2)
    if _inventory_timing_enabled() and elapsed_ms >= _inventory_timing_ms_threshold():
        logger.warning(
            "inventory_timing endpoint=flow elapsed_ms=%s cache=miss key=%s details=%s",
            elapsed_ms,
            cache_key,
            ", ".join(f"{k}={v}ms" for k, v in stage_timings.items()),
        )
    _write_inventory_cache("flow", cache_key, payload)
    return payload


_IDEA_CARD_STATE_ORDER: dict[str, int] = {
    "none": 0,
    "spec": 1,
    "implemented": 2,
    "validated": 3,
    "measured": 4,
}
_IDEA_CARD_STATE_ICON: dict[str, str] = {
    "none": "sparkle",
    "spec": "file-text",
    "implemented": "box",
    "validated": "shield-check",
    "measured": "chart-line",
}
_IDEA_CARD_ATTENTION_ORDER: dict[str, int] = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
}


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


def _normalize_card_enum(value: str | None, allowed: set[str], default: str) -> str:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return default
    return normalized if normalized in allowed else default


def _friendly_card_title(name: str, fallback_idea_id: str) -> str:
    raw = str(name or "").strip() or str(fallback_idea_id or "").strip()
    if not raw:
        return "Idea"
    if "_" not in raw and raw.lower() != str(fallback_idea_id or "").strip().lower():
        return raw
    words = [part for part in re.split(r"[_\\-]+", raw) if part]
    if not words:
        return raw
    return " ".join(word.capitalize() for word in words)


def _idea_card_state(flow_row: dict[str, Any]) -> str:
    spec = bool((flow_row.get("spec") or {}).get("tracked"))
    implementation = bool((flow_row.get("implementation") or {}).get("tracked"))
    validation = bool((flow_row.get("validation") or {}).get("tracked"))
    contributions = flow_row.get("contributions") or {}
    measured = (
        bool(contributions.get("tracked"))
        or _safe_float(contributions.get("measured_value_total")) > 0.0
        or _safe_int((flow_row.get("implementation") or {}).get("runtime_events_count")) > 0
    )
    if measured:
        return "measured"
    if validation:
        return "validated"
    if implementation:
        return "implemented"
    if spec:
        return "spec"
    return "none"


def _idea_card_state_from_manifestation(status: str | None) -> str:
    normalized = str(status or "").strip().lower()
    if normalized == "validated":
        return "validated"
    if normalized == "partial":
        return "implemented"
    if normalized == "external":
        return "implemented"
    return "none"


def _idea_card_attention(flow_row: dict[str, Any], state: str, value_gap: float) -> tuple[str, float, str]:
    interdependencies = flow_row.get("interdependencies") or {}
    blocked = bool(interdependencies.get("blocked"))
    blocking_stage = str(interdependencies.get("blocking_stage") or "").strip()
    unblock_priority = _safe_float(interdependencies.get("unblock_priority_score"))
    score = round(
        unblock_priority
        + (12.0 if blocked else 0.0)
        + (_IDEA_CARD_STATE_ORDER.get("measured", 4) - _IDEA_CARD_STATE_ORDER.get(state, 0)) * 2.0
        + min(max(value_gap, 0.0) * 0.15, 20.0),
        4,
    )

    if blocked and (unblock_priority >= 25.0 or state in {"none", "spec"}):
        return "high", score, f"blocked:{blocking_stage or 'unknown'}"
    if blocked or unblock_priority >= 12.0 or (state in {"none", "spec"} and value_gap >= 20.0):
        return "medium", score, (f"blocked:{blocking_stage}" if blocked else "focus-upstream")
    if value_gap > 0.0:
        return "low", score, "improvement-opportunity"
    return "none", score, "healthy"


def _idea_cards_flow_index(include_internal_ideas: bool, runtime_window_seconds: int) -> dict[str, dict[str, Any]]:
    flow = build_spec_process_implementation_validation_flow(
        include_internal_ideas=include_internal_ideas,
        runtime_window_seconds=runtime_window_seconds,
        contributor_rows=[],
        contribution_rows=[],
        asset_rows=[],
        spec_registry_limit=500,
        lineage_link_limit=800,
        usage_event_limit=3000,
        commit_evidence_limit=2000,
        runtime_event_limit=3000,
        list_item_limit=8,
    )
    flow_items = flow.get("items") if isinstance(flow.get("items"), list) else []
    flow_by_idea: dict[str, dict[str, Any]] = {}
    for row in flow_items:
        if not isinstance(row, dict):
            continue
        idea_id = str(row.get("idea_id") or "").strip()
        if idea_id and idea_id not in flow_by_idea:
            flow_by_idea[idea_id] = row
    return flow_by_idea


def _idea_card_metrics(idea_model: Any, flow_row: dict[str, Any]) -> dict[str, Any]:
    manifestation_raw = getattr(idea_model, "manifestation_status", "none")
    manifestation_value = manifestation_raw.value if hasattr(manifestation_raw, "value") else str(manifestation_raw)
    flow_state = _idea_card_state(flow_row) if flow_row else "none"
    manifestation_state = _idea_card_state_from_manifestation(manifestation_value)
    state_value = manifestation_state if _IDEA_CARD_STATE_ORDER.get(manifestation_state, 0) > _IDEA_CARD_STATE_ORDER.get(flow_state, 0) else flow_state

    idea_signals = flow_row.get("idea_signals") if isinstance(flow_row, dict) else {}
    potential_value = _safe_float(getattr(idea_model, "potential_value", None), _safe_float(idea_signals.get("potential_value")))
    actual_value = _safe_float(getattr(idea_model, "actual_value", None), _safe_float(idea_signals.get("actual_value")))
    value_gap = round(max(_safe_float(idea_signals.get("value_gap")), max(potential_value - actual_value, 0.0)), 4)
    measured_contribution = _safe_float((flow_row.get("contributions") or {}).get("measured_value_total"))
    measured_value = round(max(measured_contribution, actual_value), 4)
    estimated_cost = max(_safe_float(getattr(idea_model, "estimated_cost", None), _safe_float(idea_signals.get("estimated_cost"))), 0.0)
    measured_roi = round((measured_value / estimated_cost), 4) if estimated_cost > 0 else round(measured_value, 4)
    if state_value != "measured" and measured_value > 0.0:
        state_value = "measured"

    attention_level, attention_score, attention_reason = _idea_card_attention(flow_row, state_value, value_gap)
    return {
        "manifestation_status": manifestation_value,
        "state": state_value,
        "state_icon": _IDEA_CARD_STATE_ICON.get(state_value, "sparkle"),
        "value_gap": value_gap,
        "measured_value": measured_value,
        "measured_roi": measured_roi,
        "attention_level": attention_level,
        "attention_score": attention_score,
        "attention_reason": attention_reason,
    }


def _idea_card_row_from_sources(
    idea_model: Any,
    flow_row: dict[str, Any],
    *,
    include_internal_ideas: bool,
    only_actionable: bool,
) -> dict[str, Any] | None:
    idea_id = str(getattr(idea_model, "id", "")).strip()
    if not idea_id:
        return None

    classification = flow_row.get("idea_classification") if isinstance(flow_row, dict) else {}
    if not isinstance(classification, dict):
        classification = {}
    interfaces = [item for item in getattr(idea_model, "interfaces", []) if isinstance(item, str)]
    inferred_internal = idea_service.is_internal_idea_id(idea_id, interfaces)
    internal = bool(classification.get("internal", inferred_internal))
    actionable = bool(classification.get("actionable", not internal))
    if (not include_internal_ideas and internal) or (only_actionable and not actionable):
        return None

    title = _friendly_card_title(
        str(getattr(idea_model, "name", "") or flow_row.get("idea_name") or idea_id),
        fallback_idea_id=idea_id,
    )
    spec_ids = [str(item).strip() for item in ((flow_row.get("spec") or {}).get("spec_ids") or []) if str(item).strip()]
    top_spec_id = spec_ids[0] if spec_ids else ""
    metrics = _idea_card_metrics(idea_model, flow_row)
    return {
        "id": idea_id,
        "idea_id": idea_id,
        "title": title,
        "subtitle": str(getattr(idea_model, "description", "") or "").strip(),
        "interfaces": interfaces,
        "manifestation_status": metrics["manifestation_status"],
        "spec_ids": spec_ids,
        "spec_count": _safe_int((flow_row.get("spec") or {}).get("count")),
        "implementation_ref_count": _safe_int((flow_row.get("implementation") or {}).get("lineage_link_count")),
        "state": metrics["state"],
        "state_icon": metrics["state_icon"],
        "attention_level": metrics["attention_level"],
        "attention_score": metrics["attention_score"],
        "attention_reason": metrics["attention_reason"],
        "blocked": bool((flow_row.get("interdependencies") or {}).get("blocked")),
        "blocking_stage": str((flow_row.get("interdependencies") or {}).get("blocking_stage") or "") or None,
        "value_gap": metrics["value_gap"],
        "measured_roi": metrics["measured_roi"],
        "measured_value": metrics["measured_value"],
        "actionable": actionable,
        "internal": internal,
        "links": {
            "web_detail_path": f"/ideas/{quote(idea_id, safe='')}",
            "api_detail_path": f"/api/ideas/{quote(idea_id, safe='')}",
            "web_usage_path": f"/usage?idea_id={quote(idea_id, safe='')}",
            "web_spec_path": f"/specs/{quote(top_spec_id, safe='')}" if top_spec_id else None,
        },
    }


def _idea_card_matches_filters(
    row: dict[str, Any],
    *,
    normalized_query: str,
    normalized_state: str,
    normalized_attention: str,
    min_roi_value: float | None,
    min_gap_value: float | None,
) -> bool:
    if normalized_query:
        haystack = " ".join(
            [
                str(row.get("idea_id") or ""),
                str(row.get("title") or ""),
                str(row.get("subtitle") or ""),
                str(row.get("manifestation_status") or ""),
                " ".join(str(item) for item in row.get("spec_ids", []) if isinstance(item, str)),
                " ".join(str(item) for item in row.get("interfaces", []) if isinstance(item, str)),
                str(row.get("attention_reason") or ""),
            ]
        ).lower()
        if normalized_query not in haystack:
            return False

    if normalized_state != "all" and str(row.get("state") or "") != normalized_state:
        return False
    if normalized_attention != "all" and str(row.get("attention_level") or "") != normalized_attention:
        return False
    if min_roi_value is not None and _safe_float(row.get("measured_roi")) < min_roi_value:
        return False
    if min_gap_value is not None and _safe_float(row.get("value_gap")) < min_gap_value:
        return False
    return True


def _sort_idea_card_rows(candidates: list[dict[str, Any]], normalized_sort: str) -> None:
    if normalized_sort == "name_asc":
        candidates.sort(key=lambda row: (str(row.get("title") or "").lower(), str(row.get("idea_id") or "")))
        return
    if normalized_sort == "roi_desc":
        candidates.sort(key=lambda row: (-_safe_float(row.get("measured_roi")), -_safe_float(row.get("value_gap")), str(row.get("title") or "").lower()))
        return
    if normalized_sort == "gap_desc":
        candidates.sort(key=lambda row: (-_safe_float(row.get("value_gap")), -_safe_float(row.get("measured_roi")), str(row.get("title") or "").lower()))
        return
    if normalized_sort == "state_desc":
        candidates.sort(key=lambda row: (-_IDEA_CARD_STATE_ORDER.get(str(row.get("state") or "none"), 0), -_safe_float(row.get("value_gap")), str(row.get("title") or "").lower()))
        return
    candidates.sort(
        key=lambda row: (
            -_IDEA_CARD_ATTENTION_ORDER.get(str(row.get("attention_level") or "none"), 0),
            -_safe_float(row.get("attention_score")),
            -_safe_float(row.get("value_gap")),
            -_safe_float(row.get("measured_roi")),
            str(row.get("title") or "").lower(),
        )
    )


def _idea_card_facet_counts(candidates: list[dict[str, Any]]) -> tuple[dict[str, int], dict[str, int]]:
    state_counts: dict[str, int] = {key: 0 for key in _IDEA_CARD_STATE_ORDER}
    attention_counts: dict[str, int] = {key: 0 for key in _IDEA_CARD_ATTENTION_ORDER}
    for row in candidates:
        state_key = str(row.get("state") or "none")
        attention_key = str(row.get("attention_level") or "none")
        state_counts[state_key] = state_counts.get(state_key, 0) + 1
        attention_counts[attention_key] = attention_counts.get(attention_key, 0) + 1
    return state_counts, attention_counts


def _build_idea_cards_payload(
    *,
    query_text: str,
    normalized_state: str,
    normalized_attention: str,
    normalized_sort: str,
    safe_offset: int,
    safe_limit: int,
    include_internal_ideas: bool,
    only_actionable: bool,
    min_roi_value: float | None,
    min_gap_value: float | None,
    bounded_runtime_window: int,
    filtered_total: int,
    returned: int,
    state_counts: dict[str, int],
    attention_counts: dict[str, int],
    next_cursor: str | None,
    has_more: bool,
    change_token: str | None,
    page_items: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "query": {
            "q": query_text,
            "state": normalized_state,
            "attention": normalized_attention,
            "sort": normalized_sort,
            "cursor": str(safe_offset),
            "limit": safe_limit,
            "include_internal_ideas": include_internal_ideas,
            "only_actionable": only_actionable,
            "min_roi": min_roi_value,
            "min_value_gap": min_gap_value,
            "runtime_window_seconds": bounded_runtime_window,
        },
        "summary": {
            "total": filtered_total,
            "returned": returned,
            "state_counts": state_counts,
            "attention_counts": attention_counts,
            "needs_attention": attention_counts.get("high", 0) + attention_counts.get("medium", 0),
        },
        "pagination": {
            "cursor": str(safe_offset),
            "next_cursor": next_cursor,
            "limit": safe_limit,
            "returned": returned,
            "has_more": has_more,
        },
        "change_token": change_token,
        "items": page_items,
    }


def build_idea_cards_feed(
    q: str = "",
    state: str = "all",
    attention: str = "all",
    sort: str = "attention_desc",
    cursor: str | None = None,
    limit: int = 50,
    include_internal_ideas: bool = True,
    only_actionable: bool = False,
    min_roi: float | None = None,
    min_value_gap: float | None = None,
    runtime_window_seconds: int = 86400,
) -> dict[str, Any]:
    query_text = str(q or "").strip()
    normalized_query = query_text.lower()
    normalized_state = _normalize_card_enum(state, {"all", "none", "spec", "implemented", "validated", "measured"}, "all")
    normalized_attention = _normalize_card_enum(attention, {"all", "none", "low", "medium", "high"}, "all")
    normalized_sort = _normalize_card_enum(sort, {"attention_desc", "roi_desc", "gap_desc", "name_asc", "state_desc"}, "attention_desc")
    safe_limit = max(1, min(int(limit), 200))
    try:
        safe_offset = max(0, int(str(cursor or "0").strip() or "0"))
    except ValueError:
        safe_offset = 0
    bounded_runtime_window = max(60, min(int(runtime_window_seconds), 60 * 60 * 24 * 30))
    min_roi_value = None if min_roi is None else _safe_float(min_roi)
    min_gap_value = None if min_value_gap is None else _safe_float(min_value_gap)

    cache_key = _cache_key("cards", normalized_query, normalized_state, normalized_attention, normalized_sort, safe_limit, safe_offset, include_internal_ideas, only_actionable, min_roi_value, min_gap_value, bounded_runtime_window, _inventory_environment_cache_key())
    cached = _read_inventory_cache("idea_cards", cache_key)
    if cached is not None:
        return cached

    flow_by_idea = _idea_cards_flow_index(include_internal_ideas, bounded_runtime_window)
    portfolio = idea_service.list_ideas(include_internal=True, limit=None, offset=0)

    candidates: list[dict[str, Any]] = []
    for idea_model in portfolio.ideas:
        row = _idea_card_row_from_sources(
            idea_model,
            flow_by_idea.get(str(idea_model.id).strip(), {}),
            include_internal_ideas=include_internal_ideas,
            only_actionable=only_actionable,
        )
        if row is None:
            continue
        if _idea_card_matches_filters(
            row,
            normalized_query=normalized_query,
            normalized_state=normalized_state,
            normalized_attention=normalized_attention,
            min_roi_value=min_roi_value,
            min_gap_value=min_gap_value,
        ):
            candidates.append(row)

    state_counts, attention_counts = _idea_card_facet_counts(candidates)
    _sort_idea_card_rows(candidates, normalized_sort)

    filtered_total = len(candidates)
    page_items = candidates[safe_offset:safe_offset + safe_limit]
    returned = len(page_items)
    has_more = (safe_offset + returned) < filtered_total
    next_cursor = str(safe_offset + returned) if has_more else None
    change_token_payload = build_idea_cards_change_token(include_internal_ideas=include_internal_ideas, runtime_window_seconds=bounded_runtime_window)

    payload = _build_idea_cards_payload(
        query_text=query_text,
        normalized_state=normalized_state,
        normalized_attention=normalized_attention,
        normalized_sort=normalized_sort,
        safe_offset=safe_offset,
        safe_limit=safe_limit,
        include_internal_ideas=include_internal_ideas,
        only_actionable=only_actionable,
        min_roi_value=min_roi_value,
        min_gap_value=min_gap_value,
        bounded_runtime_window=bounded_runtime_window,
        filtered_total=filtered_total,
        returned=returned,
        state_counts=state_counts,
        attention_counts=attention_counts,
        next_cursor=next_cursor,
        has_more=has_more,
        change_token=change_token_payload.get("token"),
        page_items=page_items,
    )
    _write_inventory_cache("idea_cards", cache_key, payload)
    return payload


def build_idea_cards_change_token(
    include_internal_ideas: bool = True,
    runtime_window_seconds: int = 86400,
) -> dict[str, Any]:
    runtime_payload = runtime_service.live_change_token(force_refresh=False)
    runtime_token = str(runtime_payload.get("token") or "")

    ideas = idea_service.list_ideas(include_internal=True, limit=None, offset=0).ideas
    idea_digest = hashlib.sha256()
    idea_count = 0
    for idea in sorted(ideas, key=lambda row: row.id):
        if (not include_internal_ideas) and idea_service.is_internal_idea_id(idea.id, idea.interfaces):
            continue
        idea_count += 1
        idea_digest.update(
            (
                f"{idea.id}|{idea.manifestation_status.value}|"
                f"{float(idea.actual_value):.4f}|{float(idea.potential_value):.4f}|"
                f"{float(idea.estimated_cost):.4f}|{float(idea.confidence):.4f}|"
                f"{len(idea.open_questions)};"
            ).encode("utf-8")
        )

    spec_summary = spec_registry_service.summary()
    latest_specs = spec_registry_service.list_specs(limit=1, offset=0)
    latest_spec = latest_specs[0].updated_at.isoformat() if latest_specs else None

    try:
        commit_checkpoint = commit_evidence_service.checkpoint()
    except Exception:
        commit_checkpoint = {}
    try:
        lineage_checkpoint = value_lineage_service.checkpoint()
    except Exception:
        lineage_checkpoint = {}

    components = {
        "runtime_token": runtime_token,
        "runtime_window_seconds": max(60, min(int(runtime_window_seconds), 60 * 60 * 24 * 30)),
        "idea_count": idea_count,
        "idea_digest": idea_digest.hexdigest()[:24],
        "spec_count": int(spec_summary.get("count") or 0),
        "spec_latest_updated_at": latest_spec,
        "commit_evidence": commit_checkpoint,
        "value_lineage": lineage_checkpoint,
        "include_internal_ideas": include_internal_ideas,
    }
    token_basis = json.dumps(components, sort_keys=True, default=str)
    token = hashlib.sha256(token_basis.encode("utf-8")).hexdigest()[:24]
    return {
        "token": token,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "components": components,
    }
