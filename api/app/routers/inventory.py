"""Unified system inventory routes."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import JSONResponse, Response

from app.adapters.graph_store import GraphStore
from app.config_loader import get_bool
from app.core.ttl_cache import ttl_cached
from app.services import commit_evidence_registry_service
from app.services import inventory_service
from app.services import pipeline_pulse_service
from app.services import route_registry_service
from app.services.shared_read import shared_json

logger = logging.getLogger(__name__)

router = APIRouter()


def get_store(request: Request) -> GraphStore:
    return request.app.state.graph_store


@router.get("/inventory/system-lineage", summary="System Lineage Inventory")
async def system_lineage_inventory(
    runtime_window_seconds: int = Query(3600, ge=60, le=2592000),
    lineage_link_limit: int = Query(300, ge=1, le=1000),
    usage_event_limit: int = Query(1000, ge=1, le=5000),
    runtime_event_limit: int = Query(2000, ge=1, le=5000),
) -> dict:
    return inventory_service.build_system_lineage_inventory(
        runtime_window_seconds=runtime_window_seconds,
        lineage_link_limit=lineage_link_limit,
        usage_event_limit=usage_event_limit,
        runtime_event_limit=runtime_event_limit,
    )


@router.get("/inventory/routes/canonical", summary="Canonical Routes")
async def canonical_routes() -> dict:
    return route_registry_service.get_canonical_routes()


@router.get("/pipeline/pulse", response_model=dict, summary="Where work stands in the pipeline, and what holds it up")
async def pipeline_pulse(
    window_days: int = Query(7, ge=1, le=90, description="How far back what finished is counted"),
    task_limit: int = Query(5000, ge=10, le=5000, description="How many of the tasks that finished are looked at for their ideas"),
    workspace_id: str | None = Query(None, description="Only the tasks and ideas of this workspace"),
) -> Response:
    """Where work stands in the pipeline, and what holds it up."""

    def read() -> dict:
        return pipeline_pulse_service.compute_pulse(
            window_days=window_days, task_limit=task_limit, workspace_id=workspace_id
        )

    return await shared_json("tasks", ("pipeline pulse", window_days, task_limit, workspace_id), read)


def _build_flow_compat_rows(
    contributor_limit: int,
    asset_limit: int,
    contribution_limit: int,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Fetch + shape the contributor/asset/contribution rows for flow aggregation.

    Extracted so `spec_process_implementation_validation_flow` can memoize
    the expensive aggregation separately from the request handling.
    """
    from app.services import graph_service as _gs

    def _compat_row(node: dict) -> dict:
        row = dict(node)
        if row.get("legacy_id"):
            row["id"] = row["legacy_id"]
        return row

    def _compat_edge(edge_dict: dict) -> dict:
        row = dict(edge_dict)
        props = row.pop("properties", {}) or {}
        row.update(props)
        if props.get("contribution_id"):
            row["id"] = props["contribution_id"]
        return row

    contributor_rows = [
        _compat_row(n)
        for n in _gs.list_nodes(type="contributor", limit=contributor_limit).get("items", [])
    ]
    asset_rows = [
        _compat_row(n)
        for n in _gs.list_nodes(type="asset", limit=asset_limit).get("items", [])
    ]
    contribution_rows = [
        _compat_edge(edge)
        for edge in _gs.list_edges(
            edge_type="contribution", limit=contribution_limit
        ).get("items", [])
    ]
    return contributor_rows, asset_rows, contribution_rows


@ttl_cached(ttl_seconds=30.0, max_entries=64)
def _cached_flow(
    idea_id: str | None,
    include_internal_ideas: bool,
    runtime_window_seconds: int,
    contributor_limit: int,
    contribution_limit: int,
    asset_limit: int,
    spec_limit: int,
    lineage_link_limit: int,
    usage_event_limit: int,
    commit_evidence_limit: int,
    runtime_event_limit: int,
    list_item_limit: int,
    detail: bool = False,
    unblock_queue_limit: int | None = inventory_service.FLOW_UNBLOCK_QUEUE_DEFAULT_LIMIT,
    include_items: bool = True,
    linked_only: bool = False,
) -> dict:
    """Memoized flow aggregation, projected to the shape the caller asked for.

    Cached at 30 s TTL per unique argument tuple. The query parameters
    mean the key space is technically huge, but in practice clients call
    this endpoint with the defaults 99% of the time, so the hot path is
    a single cache entry. The projection (inventory_service.project_flow_payload)
    runs once per miss and is cached with the aggregation.

    Bypass the cache by exporting `COHERENCE_TTL_CACHE_DISABLED=1`
    (tests do this via the autouse conftest fixture reset).
    """
    contributor_rows, asset_rows, contribution_rows = _build_flow_compat_rows(
        contributor_limit, asset_limit, contribution_limit
    )
    payload = inventory_service.build_spec_process_implementation_validation_flow(
        idea_id=idea_id,
        include_internal_ideas=include_internal_ideas,
        runtime_window_seconds=runtime_window_seconds,
        contributor_rows=contributor_rows,
        contribution_rows=contribution_rows,
        asset_rows=asset_rows,
        spec_registry_limit=spec_limit,
        lineage_link_limit=lineage_link_limit,
        usage_event_limit=usage_event_limit,
        commit_evidence_limit=commit_evidence_limit,
        runtime_event_limit=runtime_event_limit,
        list_item_limit=list_item_limit,
    )
    return inventory_service.project_flow_payload(
        payload,
        detail=detail,
        unblock_queue_limit=unblock_queue_limit,
        include_items=include_items,
        linked_only=linked_only,
    )


@router.get("/inventory/flow", summary="Spec Process Implementation Validation Flow")
def spec_process_implementation_validation_flow(
    request: Request,
    idea_id: str | None = Query(default=None, description="One idea, answered in the detail shape unless detail=false."),
    include_internal_ideas: bool = Query(False),
    runtime_window_seconds: int = Query(86400, ge=60, le=2592000),
    contributor_limit: int = Query(120, ge=1, le=10000),
    contribution_limit: int = Query(300, ge=1, le=20000),
    asset_limit: int = Query(120, ge=1, le=10000),
    spec_limit: int = Query(160, ge=1, le=2000),
    lineage_link_limit: int = Query(180, ge=1, le=1000),
    usage_event_limit: int = Query(350, ge=1, le=5000),
    commit_evidence_limit: int = Query(200, ge=1, le=3000),
    runtime_event_limit: int = Query(600, ge=1, le=5000),
    list_item_limit: int = Query(12, ge=1, le=200),
    detail: bool | None = Query(
        default=None,
        description=(
            "true answers every item in the builder's full shape (list totals and truncation flags, "
            "chain, by_role_meta, task fingerprint and next-unblock direction); false the list shape "
            "the pages read. Unset: the detail shape for idea_id=, the list shape otherwise."
        ),
    ),
    unblock_queue_limit: int = Query(
        inventory_service.FLOW_UNBLOCK_QUEUE_DEFAULT_LIMIT,
        ge=1,
        le=10000,
        description="Rows of the unblock queue carried; summary.queue_items stays the whole count.",
    ),
    include_items: bool = Query(True, description="false answers the summary and queue without items."),
    linked_only: bool = Query(
        False, description="true answers only the ideas with a spec, work, proof, contributor or asset linked."
    ),
) -> JSONResponse:
    # The payload is JSON-shaped already (the inventory cache clones it by JSON round-trip);
    # handing it to the response directly skips FastAPI's encoder walk, measured at 0.9 s
    # over the 4,597-item payload on every cache hit.
    payload = _cached_flow(
        idea_id=idea_id,
        include_internal_ideas=include_internal_ideas,
        runtime_window_seconds=runtime_window_seconds,
        contributor_limit=contributor_limit,
        contribution_limit=contribution_limit,
        asset_limit=asset_limit,
        spec_limit=spec_limit,
        lineage_link_limit=lineage_link_limit,
        usage_event_limit=usage_event_limit,
        commit_evidence_limit=commit_evidence_limit,
        runtime_event_limit=runtime_event_limit,
        list_item_limit=list_item_limit,
        detail=bool(idea_id) if detail is None else detail,
        unblock_queue_limit=unblock_queue_limit,
        include_items=include_items,
        linked_only=linked_only,
    )
    return JSONResponse(content=payload)


@router.get("/inventory/commit-evidence", summary="Commit Evidence Inventory")
async def commit_evidence_inventory(
    limit: int = Query(50, ge=1, le=500),
) -> dict:
    return inventory_service.build_commit_evidence_inventory(limit=limit)


@router.post("/inventory/commit-evidence", summary="Accept a batch of commit records from external tools")
async def post_commit_evidence(
    body: dict = Body(...),
) -> dict:
    """Accept a batch of commit records from external tools."""
    commits = body.get("commits")
    if not isinstance(commits, list):
        return {"stored": 0, "duplicates_skipped": 0, "error": "commits must be a list"}

    stored = 0
    duplicates_skipped = 0
    for entry in commits:
        if not isinstance(entry, dict):
            continue
        payload = {
            "date": entry.get("date", ""),
            "commit_scope": entry.get("message", ""),
            "change_files": [],
            "idea_ids": [],
            "spec_ids": [],
            "task_ids": [],
            "thread_branch": "",
            "sha": entry.get("sha", ""),
            "author": entry.get("author", ""),
            "message": entry.get("message", ""),
        }
        source_key = f"git-commit:{entry.get('sha', '')}"
        changed = commit_evidence_registry_service.upsert_record(
            payload, source_file=source_key
        )
        if changed:
            stored += 1
        else:
            duplicates_skipped += 1

    return {"stored": stored, "duplicates_skipped": duplicates_skipped}
