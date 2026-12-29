"""Automation provider usage and capacity endpoints."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Query

from app.models.automation_usage import ProviderUsageSnapshot
from app.services import automation_usage_service

router = APIRouter()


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
