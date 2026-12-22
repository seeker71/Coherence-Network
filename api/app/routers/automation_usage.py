"""Automation provider usage and capacity endpoints."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.models.automation_usage import ProviderUsageSnapshot
from app.services import automation_usage_service

router = APIRouter()


class LocalCirculationIngest(BaseModel):
    """A laptop's subscription-circulation reading, pushed up to the collective body."""

    host: str = Field(min_length=1, max_length=120)
    snapshots: list[ProviderUsageSnapshot] = Field(default_factory=list)


@router.get("/automation/usage", summary="Get Automation Usage")
async def get_automation_usage(
    force_refresh: bool = Query(False),
    compact: bool = Query(False, description="Return a trimmed payload for lower-bandwidth clients"),
    include_raw: bool = Query(False, description="Include provider raw payload in compact mode"),
) -> dict:
    timeout_seconds = automation_usage_service.usage_endpoint_timeout_seconds()
    effective_timeout = max(timeout_seconds, 2.5)
    if force_refresh:
        cached_or_snapshot = automation_usage_service.latest_usage_overview_payload(
            compact=compact,
            include_raw=include_raw,
        )
        if isinstance(cached_or_snapshot, dict) and (cached_or_snapshot.get("providers") or cached_or_snapshot.get("tracked_providers")):
            payload = cached_or_snapshot
            if "meta" not in payload:
                payload = {
                    **payload,
                    "meta": {
                        "data_source": "cached_or_snapshot",
                        "fallback_reason": "force_refresh_deferred",
                        "fallbacks_used": ["force_refresh_deferred"],
                    },
                }
            return payload
    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(
                automation_usage_service.refresh_usage_overview_payload if force_refresh else automation_usage_service.cached_usage_overview_payload,
                **({} if force_refresh else {"force_refresh": False}),
                compact=compact,
                include_raw=include_raw,
            ),
            timeout=max(effective_timeout, 5.0) if force_refresh else effective_timeout,
        )
        if isinstance(payload, dict) and "meta" not in payload:
            payload = {**payload, "meta": {"data_source": "live_refresh" if force_refresh else "live_or_cache", "fallbacks_used": []}}
        return payload
    except TimeoutError:
        payload = automation_usage_service.usage_overview_payload_from_snapshots(
            compact=compact,
            include_raw=include_raw,
        )
        if isinstance(payload, dict):
            payload = {**payload, "meta": {"data_source": "snapshot_fallback", "fallback_reason": "timeout", "fallbacks_used": ["timeout"]}}
        return payload


@router.get("/automation/usage/snapshots", summary="Get Automation Usage Snapshots")
async def get_automation_usage_snapshots(limit: int = Query(200, ge=1, le=2000)) -> dict:
    rows = automation_usage_service.list_usage_snapshots(limit=limit)
    return {
        "count": len(rows),
        "snapshots": [row.model_dump(mode="json") for row in rows],
    }


@router.post(
    "/automation/usage/local-circulation",
    status_code=201,
    summary="Ingest Local Subscription Circulation",
)
async def ingest_local_circulation(body: LocalCirculationIngest) -> dict:
    """Receive a laptop's subscription circulation (from sense_subscription_circulation.py
    --push) and store it so the collective /usage surface can see it."""
    recorded = automation_usage_service.record_local_circulation_snapshots(
        body.snapshots, host=body.host
    )
    return {"recorded": recorded, "host": body.host}


@router.get("/automation/usage/local-circulation", summary="Get Local Subscription Circulation")
async def get_local_circulation(limit: int = Query(200, ge=1, le=2000)) -> dict:
    rows = automation_usage_service.latest_local_circulation_snapshots(limit=limit)
    return {
        "count": len(rows),
        "snapshots": [row.model_dump(mode="json") for row in rows],
    }


@router.get("/automation/usage/external-tools", summary="Get External Tool Usage Events")
async def get_external_tool_usage_events(
    limit: int = Query(200, ge=1, le=5000),
    provider: str = Query("", description="Optional provider filter (e.g. github-actions)"),
    tool_name: str = Query("", description="Optional tool filter (e.g. github-api, gh-cli)"),
) -> dict:
    rows = automation_usage_service.list_external_tool_usage_events(
        limit=limit,
        provider=provider,
        tool_name=tool_name,
    )
    return {"count": len(rows), "events": rows}


@router.get("/automation/usage/alerts", summary="Get Automation Usage Alerts")
async def get_automation_usage_alerts(
    threshold_ratio: float = Query(0.2, ge=0.0, le=1.0),
    force_refresh: bool = Query(False),
) -> dict:
    timeout_seconds = automation_usage_service.usage_endpoint_timeout_seconds(default=2.0)
    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(
                automation_usage_service.cached_usage_alerts_payload,
                threshold_ratio=threshold_ratio,
                force_refresh=force_refresh,
            ),
            timeout=timeout_seconds,
        )
        if isinstance(payload, dict) and "meta" not in payload:
            payload = {**payload, "meta": {"data_source": "live_or_cache", "fallbacks_used": []}}
        return payload
    except TimeoutError:
        payload = automation_usage_service.evaluate_usage_alerts(
            threshold_ratio=threshold_ratio,
            force_refresh=False,
        ).model_dump(mode="json")
        if isinstance(payload, dict):
            payload = {**payload, "meta": {"data_source": "snapshot_fallback", "fallback_reason": "timeout", "fallbacks_used": ["timeout"]}}
        return payload


@router.get("/automation/usage/subscription-estimator", summary="Get Subscription Upgrade Estimator")
async def get_subscription_upgrade_estimator() -> dict:
    report = automation_usage_service.estimate_subscription_upgrades()
    return report.model_dump(mode="json")


@router.get("/automation/usage/readiness", summary="Get Provider Readiness")
async def get_provider_readiness(
    required_providers: str = Query("", description="Comma-separated provider ids to require"),
    force_refresh: bool = Query(False),
) -> dict:
    requested = [item.strip().lower() for item in required_providers.split(",") if item.strip()]
    timeout_seconds = automation_usage_service.usage_endpoint_timeout_seconds()
    effective_timeout = max(timeout_seconds, 2.5)
    if force_refresh:
        cached_or_snapshot = automation_usage_service.latest_provider_readiness_payload(
            required_providers=requested or None,
        )
        if isinstance(cached_or_snapshot, dict) and cached_or_snapshot.get("providers"):
            payload = cached_or_snapshot
            if isinstance(payload, dict) and "meta" not in payload:
                payload = {
                    **payload,
                    "meta": {
                        "data_source": "cached_or_snapshot",
                        "fallback_reason": "force_refresh_deferred",
                        "fallbacks_used": ["force_refresh_deferred"],
                    },
                }
            return payload
    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(
                automation_usage_service.refresh_provider_readiness_payload if force_refresh else automation_usage_service.cached_provider_readiness_payload,
                **({"required_providers": requested or None} if force_refresh else {"required_providers": requested or None, "force_refresh": False}),
            ),
            timeout=max(effective_timeout, 5.0) if force_refresh else effective_timeout,
        )
        if isinstance(payload, dict) and "meta" not in payload:
            payload = {**payload, "meta": {"data_source": "live_refresh" if force_refresh else "live_or_cache", "fallbacks_used": []}}
        return payload
    except TimeoutError:
        payload = automation_usage_service.provider_readiness_report_from_snapshots(
            required_providers=requested or None,
        ).model_dump(mode="json")
        if isinstance(payload, dict):
            payload = {**payload, "meta": {"data_source": "snapshot_fallback", "fallback_reason": "timeout", "fallbacks_used": ["timeout"]}}
        return payload


@router.get("/automation/usage/daily-summary", summary="Get Automation Usage Daily Summary")
async def get_automation_usage_daily_summary(
    window_hours: int = Query(24, ge=1, le=24 * 30),
    top_n: int = Query(3, ge=1, le=20),
    force_refresh: bool = Query(False),
) -> dict:
    timeout_seconds = automation_usage_service.usage_endpoint_timeout_seconds(default=2.0)
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(
                automation_usage_service.cached_daily_system_summary_payload,
                window_hours=window_hours,
                top_n=top_n,
                force_refresh=force_refresh,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        try:
            cached_payload = await asyncio.wait_for(
                asyncio.to_thread(
                    automation_usage_service.daily_system_summary_cached_payload,
                    window_hours=window_hours,
                    top_n=top_n,
                ),
                timeout=timeout_seconds,
            )
        except TimeoutError:
            cached_payload = None
        if isinstance(cached_payload, dict):
            cached_payload = {**cached_payload, "meta": {"data_source": "cached_fallback", "fallback_reason": "timeout", "fallbacks_used": ["timeout"]}}
            return cached_payload
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "window_hours": int(window_hours),
            "meta": {"data_source": "empty_fallback", "fallback_reason": "timeout_no_cache", "fallbacks_used": ["timeout", "no_cache"]},
            "host_failure_observability_backfill": {
                "window_hours": int(window_hours),
                "host_failed_tasks": 0,
                "completion_events_backfilled": 0,
                "friction_events_backfilled": 0,
                "affected_task_ids": [],
                "error": "daily_summary_timeout",
            },
            "host_runner": {
                "window_hours": int(window_hours),
                "total_runs": 0,
                "failed_runs": 0,
                "completed_runs": 0,
                "running_runs": 0,
                "pending_runs": 0,
                "status_counts": {},
                "by_task_type": {},
            },
            "execution": {
                "tracked_runs": 0,
                "failed_runs": 0,
                "success_runs": 0,
                "coverage": {},
            },
            "tool_usage": {
                "worker_events": 0,
                "worker_failed_events": 0,
                "attention_worker_events": None,
                "attention_worker_failed_events": None,
                "attention_worker_event_gap": None,
                "attention_worker_failed_event_gap": None,
                "top_tools": [],
            },
            "friction": {
                "total_events": 0,
                "open_events": 0,
                "top_block_types": [],
                "top_stages": [],
                "entry_points": [],
            },
            "providers": [],
            "top_attention_areas": [],
            "tool_reliability_goal": {
                "target_success_rate": 0.75,
                "window_calls": 10,
                "target_successes": 8,
                "tracked_tools": 0,
                "tools_meeting_target": 0,
                "tools_below_target": 0,
                "rows": [],
            },
            "contract_gaps": [
                "daily summary timed out and no cached payload was available",
            ],
            "quality_awareness": {
                "status": "unavailable",
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "intent_focus": [],
                "summary": {
                    "severity": "medium",
                    "risk_score": 0,
                    "regression": False,
                    "regression_reasons": [],
                    "python_module_count": 0,
                    "runtime_file_count": 0,
                    "layer_violations": 0,
                    "large_modules": 0,
                    "very_large_modules": 0,
                    "long_functions": 0,
                    "placeholder_findings": 0,
                },
                "hotspots": [],
                "guidance": [],
                "recommended_tasks": [],
            },
        }


@router.post("/automation/usage/provider-validation/run", summary="Run Provider Validation Probes")
async def run_provider_validation_probes(
    required_providers: str = Query("", description="Comma-separated provider ids to probe"),
) -> dict:
    requested = [item.strip().lower() for item in required_providers.split(",") if item.strip()]
    report = automation_usage_service.run_provider_validation_probes(
        required_providers=requested or None,
    )
    return report


@router.post("/automation/usage/provider-heal/run", summary="Run Provider Auto Heal")
async def run_provider_auto_heal(
    required_providers: str = Query("", description="Comma-separated provider ids to heal"),
    max_rounds: int = Query(2, ge=1, le=6),
    runtime_window_seconds: int = Query(86400, ge=60, le=2592000),
    min_execution_events: int = Query(1, ge=1, le=10),
    enable_cli_installs: bool = Query(False, description="Attempt provider-specific CLI installers when binaries are missing"),
) -> dict:
    requested = [item.strip().lower() for item in required_providers.split(",") if item.strip()]
    report = automation_usage_service.run_provider_auto_heal(
        required_providers=requested or None,
        max_rounds=max_rounds,
        runtime_window_seconds=runtime_window_seconds,
        min_execution_events=min_execution_events,
        enable_cli_installs=enable_cli_installs,
    )
    return report


@router.get("/automation/usage/provider-validation", summary="Get Provider Validation Report")
async def get_provider_validation_report(
    required_providers: str = Query("", description="Comma-separated provider ids to validate"),
    runtime_window_seconds: int = Query(86400, ge=60, le=2592000),
    min_execution_events: int = Query(1, ge=1, le=50),
    force_refresh: bool = Query(False),
) -> dict:
    requested = [item.strip().lower() for item in required_providers.split(",") if item.strip()]
    timeout_seconds = automation_usage_service.usage_endpoint_timeout_seconds(default=2.0)
    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(
                automation_usage_service.cached_provider_validation_payload,
                required_providers=requested or None,
                runtime_window_seconds=runtime_window_seconds,
                min_execution_events=min_execution_events,
                force_refresh=force_refresh,
            ),
            timeout=timeout_seconds,
        )
        if isinstance(payload, dict) and "meta" not in payload:
            payload = {**payload, "meta": {"data_source": "live_or_cache", "fallbacks_used": []}}
        return payload
    except TimeoutError:
        payload = automation_usage_service.cached_provider_validation_payload(
            required_providers=requested or None,
            runtime_window_seconds=runtime_window_seconds,
            min_execution_events=min_execution_events,
            force_refresh=False,
        )
        if isinstance(payload, dict):
            payload = {**payload, "meta": {"data_source": "snapshot_fallback", "fallback_reason": "timeout", "fallbacks_used": ["timeout"]}}
        return payload
