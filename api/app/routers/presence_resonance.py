"""Presence ↔ vision-concept resonance threads.

Each presence (artist, sanctuary, gathering, venue) carries a
frequency spectrum — the words that describe what they make, where
they hold space, what they open. Each Living Collective concept
(ceremony, breath, nervous-system, attunement) carries its own
spectrum. Where they overlap, there is resonance, and the resonance
— made into a ``resonates-with`` edge — lets a visitor walking
either page cross the bridge into the other.

Separate from the cross-idea resonance kernel in ``resonance.py``
(which handles /api/resonance/* for the idea graph). These endpoints
live under /api/presences/{id}/resonances/* so the presence page can
own its own resonance shape without tangling with the idea kernel.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import attunement_scheduler, graph_service, resonance_service


router = APIRouter()


class ResolveQueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    limit: int = Field(default=12, ge=1, le=40)


class AttuneAllRequest(BaseModel):
    """Body for the cron-triggered POST /api/presences/attune-all.

    Both fields optional: a bare ``{}`` runs a full attune pass with
    edges written. ``limit`` exists for smoke runs; ``dry_run`` for a
    read-only "what would change" preview.
    """
    limit: int | None = Field(default=None, ge=1, le=10000)
    dry_run: bool = Field(default=False)


@router.post(
    "/resolve/query",
    summary="Resolve free-text into the graph that resonates — preview only",
)
async def resolve_query(body: ResolveQueryRequest) -> dict[str, Any]:
    """Given any text, return the concepts + presences whose spectrum
    overlaps it, plus the existing edges between them. Nothing is
    written; the visitor confirms what to integrate."""
    return resonance_service.resolve_query(body.query, limit=body.limit)


@router.post(
    "/presences/{presence_id}/resonances/attune",
    status_code=200,
    summary="Compute and write resonance edges from this presence to vision concepts",
)
async def attune(presence_id: str) -> dict[str, Any]:
    if not graph_service.get_node(presence_id):
        raise HTTPException(status_code=404, detail=f"Presence '{presence_id}' not found")
    return resonance_service.attune(presence_id)


@router.post(
    "/presences/attune-all",
    status_code=200,
    summary="Re-attune every presence so newly added concepts get woven in",
)
async def attune_all(body: AttuneAllRequest | None = None) -> dict[str, Any]:
    """Walk every presence-type node and re-run the attune step.

    Cron / scheduled-task endpoint. Idempotent: existing edges stay,
    new ones get added, stale ones get pruned. Per-presence errors
    are tolerated and surfaced in the ``errors`` list rather than
    aborting the run.

    No auth — this matches the existing admin-style endpoints in
    this router (the single-presence attune above also has none).
    Run from cron, the API surface stays the same.
    """
    payload = body or AttuneAllRequest()
    return attunement_scheduler.run_all(
        limit=payload.limit,
        dry_run=payload.dry_run,
    )


@router.get(
    "/concepts/{concept_id}/carried-by",
    summary="List the presences that resonate with (carry) this concept",
)
async def carried_by(concept_id: str) -> dict[str, Any]:
    """The reverse of /api/presences/{id}/resonances.

    A visitor reading the Ceremony concept sees the artists,
    sanctuaries, gatherings, and communities that carry its
    frequency — each one a doorway into their own presence page.
    Completes the bidirectional bridge of the resonance graph.
    """
    edges = graph_service.list_edges(
        to_id=concept_id, edge_type="resonates-with", limit=200,
    ).get("items", [])
    items: list[dict[str, Any]] = []
    for e in edges:
        presence = graph_service.get_node(e["from_id"])
        if not presence:
            continue
        props = e.get("properties") or {}
        items.append({
            "presence_id": presence["id"],
            "presence_name": presence.get("name") or presence["id"],
            "presence_type": presence.get("type", "contributor"),
            "image_url": presence.get("image_url"),
            "score": props.get("score", e.get("strength", 0.0)),
            "shared_tokens": props.get("shared_tokens", []),
            "method": props.get("method", "keyword-overlap"),
        })
    items.sort(key=lambda x: x.get("score") or 0.0, reverse=True)
    return {"items": items, "count": len(items)}


@router.get(
    "/presences/{presence_id}/resonances",
    summary="List the vision concepts this presence resonates with",
)
async def list_resonances(presence_id: str) -> dict[str, Any]:
    edges = graph_service.list_edges(
        from_id=presence_id, edge_type="resonates-with", limit=50,
    ).get("items", [])
    items: list[dict[str, Any]] = []
    for e in edges:
        concept = graph_service.get_node(e["to_id"])
        if not concept:
            continue
        props = e.get("properties") or {}
        # Each concept carries its own sacred frequency (hz); surfacing
        # it lets the client paint the chip in the concept's actual
        # colour rather than a single shared accent. Turns the row into
        # a literal frequency spectrum of the presence.
        sacred = concept.get("sacred_frequency")
        if isinstance(sacred, dict):
            hz_value = sacred.get("hz")
        else:
            hz_value = sacred
        items.append({
            "concept_id": concept["id"],
            "concept_name": concept.get("name") or concept["id"],
            "hz": hz_value if isinstance(hz_value, (int, float)) else None,
            "score": props.get("score", e.get("strength", 0.0)),
            "shared_tokens": props.get("shared_tokens", []),
            "method": props.get("method", "keyword-overlap"),
        })
    items.sort(key=lambda x: x.get("score") or 0.0, reverse=True)
    return {"items": items, "count": len(items)}
