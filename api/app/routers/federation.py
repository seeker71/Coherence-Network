"""Federation API routes for cross-instance data exchange."""

from __future__ import annotations

import asyncio
import json
import logging
import queue
import threading
import time
from datetime import datetime, timezone
from functools import partial
from typing import Any

import anyio
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.middleware.traceability import traces_to

from app.models.federation import (
    AssetMirrorManifest,
    AssetMirrorRecord,
    CanonicalDiscoverResponse,
    CanonicalExchangeRequest,
    CanonicalExchangeResponse,
    CanonicalShapesListResponse,
    CapabilityAlignment,
    CapabilityManifest,
    ComputeFederatedSharesRequest,
    ComputeFederatedSharesResponse,
    FederatedInstance,
    FederatedPayload,
    FederatedReadAttestationListResponse,
    FleetCapabilitySummary,
    FederationNodeHeartbeatRequest,
    FederationNodeHeartbeatResponse,
    FederationNodeRegisterRequest,
    FederationNodeRegisterResponse,
    FederationStrategyEffectivenessReportRequest,
    FederationStrategyEffectivenessReportResponse,
    FederationStrategyListResponse,
    FederationSyncResult,
    MeasurementListResponse,
    MeasurementPushRequest,
    MeasurementPushResponse,
    ReadAttributionAck,
    ReadAttributionEnvelope,
    SettlementInboxListResponse,
    SettlementShareAck,
    SettlementShareEnvelope,
    SignedCapabilityManifest,
    VALID_STRATEGY_TYPES,
    FederatedAggregationRequest,
    FederatedAggregationResponse,
    FederatedAggregationListResponse,
)
from app.services import federation_peer_poll_service
from app.services import federation_service
from app.services import federation_substrate_service
from app.services import federation_value_flow_service
from app.services.federation_value_flow_service import SignatureRejection
from app.services.shared_read import shared_json
from app.services import openclaw_node_bridge_service
from app.services import native_federation_graph_service
from app.services import unified_db as _udb

router = APIRouter()
_NATIVE_FORM_LIMITER = anyio.CapacityLimiter(1)


async def _run_native_form(function: Any, /, *args: Any, **kwargs: Any) -> Any:
    """Wait outside AnyIO's shared worker pool for the one federation CPU lane."""
    call = partial(function, *args, **kwargs)
    return await anyio.to_thread.run_sync(call, limiter=_NATIVE_FORM_LIMITER)


@router.post("/federation/instances", response_model=FederatedInstance, status_code=201, summary="Register a remote Coherence instance")
async def register_instance(instance: FederatedInstance) -> FederatedInstance:
    """Register a remote Coherence instance."""
    return federation_service.register_instance(instance)


@router.get("/federation/instances", response_model=list[FederatedInstance], summary="List all registered remote instances")
async def list_instances() -> list[FederatedInstance]:
    """List all registered remote instances."""
    return federation_service.list_instances()


@router.get("/federation/instances/{instance_id}", response_model=FederatedInstance, summary="Get a single registered instance by ID")
async def get_instance(instance_id: str) -> FederatedInstance:
    """Get a single registered instance by ID."""
    found = federation_service.get_instance(instance_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Instance not found")
    return found


@router.post("/federation/sync", response_model=FederationSyncResult, summary="Receive a federated payload from a remote instance")
async def receive_payload(payload: FederatedPayload) -> FederationSyncResult:
    """Receive a federated payload from a remote instance."""
    return federation_service.receive_payload(payload)


@router.get("/federation/sync/history", summary="List past sync operations")
async def sync_history(limit: int = Query(200, ge=1, le=1000)) -> list[dict]:
    """List past sync operations."""
    return federation_service.list_sync_history(limit=limit)


# ---------------------------------------------------------------------------
# Node registration / heartbeat (Spec 132)
# ---------------------------------------------------------------------------

@router.post("/federation/nodes", response_model=FederationNodeRegisterResponse, summary="Register or update a federation node")
@traces_to(spec="132", idea="federation-node-identity", description="Register a federation node")
async def register_node(body: FederationNodeRegisterRequest):
    """Register or update a federation node."""
    from fastapi.responses import JSONResponse
    resp, created = federation_service.register_or_update_node(body)
    status_code = 201 if created else 200
    return JSONResponse(content=resp.model_dump(mode="json"), status_code=status_code)


@router.post("/federation/nodes/{node_id}/heartbeat", response_model=FederationNodeHeartbeatResponse, summary="Refresh liveness for a previously registered node")
async def heartbeat_node(
    node_id: str,
    body: FederationNodeHeartbeatRequest,
    refresh_capabilities: bool = Query(default=False),
):
    """Refresh liveness for a previously registered node."""
    capabilities_payload = None
    if body.capabilities is not None:
        capabilities_payload = (
            body.capabilities.model_dump(mode="json")
            if hasattr(body.capabilities, "model_dump")
            else body.capabilities
        )
    result = federation_service.heartbeat_node(
        node_id,
        status=body.status,
        capabilities=capabilities_payload,
        refresh_capabilities=refresh_capabilities,
        git_sha=body.git_sha,
        system_metrics=body.system_metrics,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Node not found")
    return result


@router.get("/federation/nodes", response_model=list[dict], summary="List all registered federation nodes")
async def list_nodes() -> Response:
    """List all registered federation nodes."""
    return await shared_json("nodes", "federation nodes", federation_service.list_nodes)


@router.get("/federation/nodes/count", summary="Count registered federation nodes (lightweight)")
async def count_nodes():
    """Return just the number of registered federation nodes.

    The home page shows a node-count stat; it used to fetch the full
    ``/federation/nodes`` list, which builds per-node streak aggregation the
    count doesn't need — the dominant cost of every uncached home render. This
    serves a single ``COUNT(*)`` so the most-visited page's data path stays cheap.
    Defined before the ``{node_id}`` routes so the literal path can't be shadowed.
    """
    return {"count": federation_service.count_nodes()}


@router.delete("/federation/nodes/{node_id}", status_code=204, summary="Remove a stale or duplicate federation node")
async def delete_node(node_id: str):
    """Remove a stale or duplicate federation node."""
    ok = federation_service.delete_node(node_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Node not found")
    return None


@router.get("/federation/nodes/capabilities", response_model=FleetCapabilitySummary, summary="Return aggregated fleet capability coverage")
async def get_fleet_capabilities():
    """Return aggregated fleet capability coverage."""
    return federation_service.get_fleet_capability_summary()


# ---------------------------------------------------------------------------
# Self-sovereign capability manifests
# ---------------------------------------------------------------------------
#
# Each instance speaks its own capabilities. These endpoints expose THIS
# instance's manifest, sign it, and align peer manifests against it — no
# instance is authoritative over others, no central registry coerces
# uniformity. The fleet emerges from each instance's self-declaration.

@router.get(
    "/federation/capabilities/self",
    response_model=CapabilityManifest,
    summary="Return this instance's self-declared capability manifest",
)
async def get_self_capabilities() -> CapabilityManifest:
    """Return this instance's self-declared capability manifest.

    Each field's source-of-truth is THIS instance — providers from its
    local model routing config, languages from its translator service,
    substrate canonicals from its modality shapes, economics from its CC
    service. Other instances may carry different shapes; that diversity
    is the point of federation.
    """
    return federation_service.get_self_capability_manifest()


@router.post(
    "/federation/capabilities/sign",
    response_model=SignedCapabilityManifest,
    summary="Sign this instance's capability manifest with its secret",
)
async def sign_self_capabilities() -> SignedCapabilityManifest:
    """Sign this instance's capability manifest.

    Uses the FEDERATION_INSTANCE_SECRET env var. Signature is HMAC-SHA256
    over the canonical-JSON dump of the manifest. Other instances verify
    against the secret they hold for this instance — verification proves
    "this came from this instance," it does NOT make this instance
    authoritative over peers.

    Returns 503 if no signing secret is configured. An instance may still
    share its manifest unsigned via GET /federation/capabilities/self —
    sovereignty includes the choice not to sign.
    """
    try:
        return federation_service.sign_capability_manifest()
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post(
    "/federation/capabilities/{instance_id}/verify",
    response_model=CapabilityAlignment,
    summary="Verify a peer's signed manifest and return capability alignment",
)
async def verify_peer_capabilities(
    instance_id: str,
    signed: SignedCapabilityManifest,
) -> CapabilityAlignment:
    """Verify a peer's signed manifest and align it with this instance.

    Returns capability alignment regardless of signature outcome — an
    unregistered peer (or registered without a known secret) yields
    `verified=false` with a clear note, not an error. Sovereignty: an
    instance may share capabilities openly without authentication
    overhead, and we honor that by reading rather than refusing.
    """
    if signed.manifest.instance_id != instance_id:
        raise HTTPException(
            status_code=422,
            detail=f"instance_id path '{instance_id}' does not match manifest '{signed.manifest.instance_id}'",
        )
    return federation_service.align_with_peer(signed)


# ---------------------------------------------------------------------------
# Aggregated node stats (Spec 133)
# ---------------------------------------------------------------------------

@router.get("/federation/nodes/stats", summary="Return aggregated provider stats across all federation nodes")
async def get_aggregated_node_stats(window_days: int | None = Query(default=None, ge=1, le=365)):
    """Return aggregated provider stats across all federation nodes."""
    return federation_service.get_aggregated_node_stats(window_days=window_days)


# ---------------------------------------------------------------------------
# Measurement summaries (Spec 131)
# ---------------------------------------------------------------------------

@router.post(
    "/federation/nodes/{node_id}/measurements",
    response_model=MeasurementPushResponse,
    status_code=201,
    summary="Accept a batch of measurement summaries from a node",
)
async def post_measurement_summaries(node_id: str, body: MeasurementPushRequest):
    """Accept a batch of measurement summaries from a node."""
    for sm in body.summaries:
        if sm.node_id != node_id:
            raise HTTPException(
                status_code=422,
                detail=f"node_id mismatch: path='{node_id}', summary='{sm.node_id}'",
            )
        if sm.sample_count != sm.successes + sm.failures:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"sample_count mismatch: sample_count={sm.sample_count} "
                    f"!= successes({sm.successes}) + failures({sm.failures})"
                ),
            )
    summaries_dicts = [s.model_dump(mode="json") for s in body.summaries]
    result = federation_service.store_measurement_summaries(node_id, summaries_dicts)
    return MeasurementPushResponse(
        stored=result["stored"],
        node_id=node_id,
        duplicates_skipped=result["duplicates_skipped"],
        duplicates_replaced=result["duplicates_replaced"],
    )


@router.get(
    "/federation/nodes/{node_id}/measurements",
    summary="Return stored measurement summaries for a node",
)
async def get_measurement_summaries(
    node_id: str,
    decision_point: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return stored measurement summaries for a node."""
    rows, total = federation_service.list_measurement_summaries(
        node_id=node_id,
        decision_point=decision_point,
        limit=limit,
        offset=offset,
    )
    return MeasurementListResponse(
        node_id=node_id,
        summaries=rows,
        total=total,
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# Strategy broadcasts (Spec 134)
# ---------------------------------------------------------------------------

@router.get(
    "/federation/strategies",
    response_model=FederationStrategyListResponse,
    summary="Return active (non-expired) federation strategy broadcasts",
)
async def get_strategies(
    strategy_type: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return active (non-expired) federation strategy broadcasts."""
    if strategy_type is not None and strategy_type not in VALID_STRATEGY_TYPES:
        raise HTTPException(
            status_code=422,
            detail=(
                "invalid strategy_type; expected one of: "
                "provider_recommendation, prompt_variant_winner, provider_warning"
            ),
        )
    rows, total = federation_service.list_active_strategies(
        strategy_type=strategy_type,
        limit=limit,
        offset=offset,
    )
    return FederationStrategyListResponse(
        strategies=rows,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/federation/strategies/compute", status_code=200, summary="Trigger computation of new strategy broadcasts from current data")
async def compute_strategies():
    """Trigger computation of new strategy broadcasts from current data."""
    new_strategies = federation_service.compute_and_store_strategies()
    return {"computed": len(new_strategies), "strategies": new_strategies}


@router.post(
    "/federation/strategies/{strategy_id}/effectiveness",
    response_model=FederationStrategyEffectivenessReportResponse,
    status_code=201,
    summary="Record whether acting on a strategy improved outcome metrics",
)
async def report_strategy_effectiveness(
    strategy_id: int,
    body: FederationStrategyEffectivenessReportRequest,
):
    """Record whether acting on a strategy improved outcome metrics."""
    try:
        report = federation_service.record_strategy_effectiveness(strategy_id=strategy_id, report=body)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FederationStrategyEffectivenessReportResponse(**report)


# ---------------------------------------------------------------------------
# Federated Instance Aggregation (Spec 143)
# ---------------------------------------------------------------------------

@router.post(
    "/federation/instances/{node_id}/aggregate",
    response_model=FederatedAggregationResponse,
    status_code=202,
    summary="Submit partner instance aggregation payload for trust-gated merge",
)
async def post_federated_aggregation(node_id: str, body: FederatedAggregationRequest):
    """Submit partner instance aggregation payload for trust-gated merge."""
    if body.envelope.node_id != node_id:
        raise HTTPException(status_code=422, detail="node_id mismatch between path and envelope")
    
    try:
        result = federation_service.ingest_federated_aggregation(node_id, body.model_dump(mode="json"))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
        
    if result.get("status") == "duplicate":
        from fastapi.responses import JSONResponse
        return JSONResponse(content=result, status_code=409)
        
    return result


@router.get("/federation/aggregates", response_model=FederatedAggregationListResponse, summary="Return merged federated aggregation results")
async def get_federated_aggregates(strategy_type: str | None = Query(None)):
    """Return merged federated aggregation results."""
    aggregates = federation_service.list_federated_aggregates(strategy_type=strategy_type)
    return {"aggregates": aggregates}


# ---------------------------------------------------------------------------
# Substrate canonical exchange — freedom-preserving federation at the
# substrate altitude. Each instance exposes its interned recipe-shape
# canonicals; peers discover structural alignment via content-addressing
# without forcing either side to merge.
# ---------------------------------------------------------------------------


@router.get(
    "/federation/substrate/canonicals",
    response_model=CanonicalShapesListResponse,
    summary="List this instance's interned canonical recipe-shapes (public read)",
)
async def list_substrate_canonicals() -> CanonicalShapesListResponse:
    """Expose THIS instance's canonical recipe-shape inventory.

    No auth required: canonicals are public structural shapes and the
    content-hash is computed deterministically from the (canonical_name,
    role_slots) declaration. Reading the inventory is reading public tissue.
    """
    federation_service._ensure_schema()
    with _udb.session() as session:
        return federation_substrate_service.local_canonicals(session)


@router.get(
    "/federation/substrate/canonicals/{name}/discover",
    response_model=CanonicalDiscoverResponse,
    summary="Lookup a single canonical on this instance — name + content_hash",
)
async def discover_substrate_canonical(name: str) -> CanonicalDiscoverResponse:
    """Single-shape discovery — does this instance carry `name`?

    Returns the content_hash even when not yet interned (the hash depends
    on the declaration), so a peer can compare structural intent.
    """
    federation_service._ensure_schema()
    with _udb.session() as session:
        return federation_substrate_service.discover_local_canonical(session, name)


@router.post(
    "/federation/substrate/exchange",
    response_model=CanonicalExchangeResponse,
    status_code=200,
    summary="Accept a peer's canonical inventory; record per-shape attestations",
)
async def exchange_substrate_canonicals(
    body: CanonicalExchangeRequest,
) -> CanonicalExchangeResponse:
    """Sovereign exchange — record what the peer carries, never import.

    Each peer-canonical lands as aligned / diverged / discovered in the
    federation-mirror table. Local recipe-shape cells are not modified —
    each instance keeps its lattice. Idempotent on
    (peer_instance_id, canonical_name).
    """
    federation_service._ensure_schema()
    with _udb.session() as session:
        return federation_substrate_service.exchange_with_peer(
            session,
            peer_instance_id=body.peer_instance_id,
            canonicals=body.canonicals,
        )


@router.get(
    "/federation/substrate/attestations/{peer_instance_id}",
    summary="Read attestations this instance holds about a peer",
)
async def list_substrate_attestations(peer_instance_id: str) -> dict:
    """Return all attestations this instance carries about `peer_instance_id`.

    A witness record — this instance's view of the peer at the moments
    exchanges happened. Not authoritative about the peer's current state.
    """
    federation_service._ensure_schema()
    with _udb.session() as session:
        attestations = federation_substrate_service.list_attestations_for_peer(
            session, peer_instance_id
        )
    return {
        "peer_instance_id": peer_instance_id,
        "attestations": [a.model_dump(mode="json") for a in attestations],
        "count": len(attestations),
    }


# ---------------------------------------------------------------------------
# Peer-poll job — the federation's heartbeat
# ---------------------------------------------------------------------------
#
# A manual trigger for the peer-poll service. Production runs this on a
# schedule (see scripts/federation_peer_poll.py for the cron-installable
# CLI); this endpoint exists so an operator can fire a poll out-of-band or
# integration tests can drive the loop. The endpoint reads from peers via
# their public read-only surfaces (pulse, capabilities, canonicals) and
# never writes to them — sovereignty is preserved on both sides.


@router.post(
    "/federation/peers/poll",
    summary="Trigger a peer-poll cycle — read each peer's pulse, manifest, canonicals",
)
async def trigger_peer_poll(
    instance_id: str | None = Query(
        default=None,
        description="Optional: poll only this peer. Default: all registered peers.",
    ),
) -> dict:
    """Manually trigger the peer-poll job for one peer or all peers.

    Internal-use: there is no auth layer on this endpoint at the API tier;
    production deployments should restrict it at the proxy layer or rely on
    the scheduled `scripts/federation_peer_poll.py` cron job. Each peer's
    poll is bounded and isolated — one failing peer does not break the rest.
    """
    if instance_id is not None:
        result = await federation_peer_poll_service.poll_peer(instance_id)
        return {
            "polled": 1,
            "results": {instance_id: result.to_dict()},
        }
    results = await federation_peer_poll_service.poll_all_peers()
    return {
        "polled": len(results),
        "results": {pid: r.to_dict() for pid, r in results.items()},
    }


@router.get(
    "/federation/peers/last-polled",
    summary="Per-peer freshest observation timestamp from poll cycles",
)
async def list_peer_last_polled() -> dict:
    """Return the most-recent successful poll timestamp for each peer.

    Used by the web /federation page to show "last polled" alongside each
    peer card. Values are ISO 8601 UTC; a peer that has never been
    successfully polled is absent from the map.
    """
    return federation_peer_poll_service.list_last_polled()


# ---------------------------------------------------------------------------
# Federated value flow — freedom-preserving CC distribution across instances
# ---------------------------------------------------------------------------
#
# Asset on instance A is mirrored to instance B. B serves a read; B sends A
# a signed read-attribution envelope. At settlement, A computes B's serving
# share and sends B a signed settlement envelope (B logs it in its inbox).
# Each instance is the source-of-truth for its own truths:
#   - A is authoritative for its assets (origin_asset_id, payment address).
#   - B is authoritative for its readers (reader_subject).
# Neither commands the other; attestations are exchanged, not commanded.


@router.post(
    "/federation/value/mirror-asset",
    response_model=AssetMirrorRecord,
    status_code=201,
    summary="Record that we are hosting an asset whose authority lives on another instance",
)
async def mirror_asset(manifest: AssetMirrorManifest) -> AssetMirrorRecord:
    """Record a federation mirror. Idempotent: re-mirroring updates origin fields.

    The mirror table is THIS instance's view of which of our assets actually
    live somewhere else's authority. Sovereignty: we choose to host; the
    origin instance remains authoritative for what the asset IS.
    """
    return federation_value_flow_service.mirror_asset(manifest)


@router.get(
    "/federation/value/mirrors",
    response_model=list[AssetMirrorRecord],
    summary="List federation mirrors (assets here whose authority lives elsewhere)",
)
async def list_mirrors(
    origin_instance_id: str | None = Query(default=None),
) -> list[AssetMirrorRecord]:
    """List mirrors, optionally filtered by origin instance."""
    return federation_value_flow_service.list_mirrors(origin_instance_id=origin_instance_id)


@router.post(
    "/federation/value/read-attribution",
    response_model=ReadAttributionAck,
    status_code=201,
    summary="Accept a signed read-attribution envelope from a serving instance",
)
async def receive_read_attribution(
    envelope: ReadAttributionEnvelope,
) -> ReadAttributionAck:
    """Accept an attribution envelope from a peer that served one of our assets.

    Verifies the signature against the secret we hold for the serving
    instance. On success: records the attestation and bridges the read
    into local read-tracking under a federated reader_id so settlement
    sees it. On signature failure: 401 with no record.

    Sovereignty: this instance is authoritative for the asset; the peer is
    authoritative for the reader. Federation is opt-in on both sides — an
    unregistered peer is refused (no shared secret = no verifiable claim).
    """
    try:
        return federation_value_flow_service.receive_read_attribution(envelope)
    except SignatureRejection as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@router.get(
    "/federation/value/read-attestations",
    response_model=FederatedReadAttestationListResponse,
    summary="List read attestations received from peers",
)
async def list_read_attestations(
    asset_origin_id: str | None = Query(default=None),
    reader_instance_id: str | None = Query(default=None),
    status: str | None = Query(
        default=None,
        description="Filter: received | verified | settled | rejected",
    ),
) -> FederatedReadAttestationListResponse:
    """List federated read attestations stored locally.

    Each attestation is one signed envelope received from a peer. The
    received-attestations table is our durable claim that the read
    happened — even if the peer goes offline later.
    """
    return federation_value_flow_service.list_read_attestations(
        asset_origin_id=asset_origin_id,
        reader_instance_id=reader_instance_id,
        status=status,
    )


@router.post(
    "/federation/value/settlement-share/compute",
    response_model=ComputeFederatedSharesResponse,
    summary="Compute per-peer settlement envelopes from federated read attestations",
)
async def compute_federated_shares(
    request: ComputeFederatedSharesRequest,
) -> ComputeFederatedSharesResponse:
    """Compute settlement envelopes for federated reads in the window.

    For each peer with attestations in [period_start, period_end), produce
    one signed envelope declaring the peer's serving share. Envelopes are
    stored in the outbox; transport to the peer is the caller's choice.
    Default serving share is 20%; an asset-owner may override per request.
    """
    return federation_value_flow_service.compute_federated_shares(request)


@router.get(
    "/federation/value/settlement-share/outbox",
    response_model=list[SettlementShareEnvelope],
    summary="List settlement envelopes we have computed for peers",
)
async def list_outbox(
    serving_instance_id: str | None = Query(default=None),
) -> list[SettlementShareEnvelope]:
    """Walk the outbox of envelopes WE signed for peers.

    Useful both for audit (what did we attest we owed?) and re-transport
    (peer didn't ack the first time → fetch and re-POST to the peer's
    `/api/federation/value/settlement-share` endpoint).
    """
    return federation_value_flow_service.list_outbox(
        serving_instance_id=serving_instance_id
    )


@router.post(
    "/federation/value/settlement-share",
    response_model=SettlementShareAck,
    status_code=201,
    summary="Accept a settlement envelope from a peer that owes us a serving fee",
)
async def receive_settlement_share(
    envelope: SettlementShareEnvelope,
) -> SettlementShareAck:
    """Accept a settlement envelope from a peer (we are the serving instance).

    Verifies the signature against the secret we hold for the origin.
    On success: logs into the inbox. On failure: 401 with no record.
    CC transfer itself is a downstream breath — the inbox is the durable
    claim that the peer attested to this share.
    """
    try:
        return federation_value_flow_service.receive_settlement_share(envelope)
    except SignatureRejection as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@router.get(
    "/federation/value/settlement-share/inbox",
    response_model=SettlementInboxListResponse,
    summary="List settlement envelopes received from peers (we are owed)",
)
async def list_inbox(
    origin_instance_id: str | None = Query(default=None),
) -> SettlementInboxListResponse:
    """Walk the inbox of envelopes peers signed and sent to us.

    Each entry is a peer's attestation that they owe us a serving fee for
    a period. The downstream CC settlement step reads from here.
    """
    return federation_value_flow_service.list_inbox(
        origin_instance_id=origin_instance_id
    )


# ---------------------------------------------------------------------------
# Node message bus — lightweight inter-node communication
# ---------------------------------------------------------------------------

_msg_log = logging.getLogger("coherence.node_messages")

_MAX_MESSAGES = 500


class NodeMessage(BaseModel):
    from_node: str
    to_node: str | None = None  # None = broadcast to all nodes
    type: str = "text"  # text, command, status_request, status_response
    payload: dict[str, Any] = {}
    text: str = ""


def _store_message(msg_dict: dict[str, Any]) -> dict[str, Any]:
    """Persist the native graph's message projection to PostgreSQL."""
    try:
        from app.services.federation_service import NodeMessageRecord
        from app.services import unified_db as _udb

        with _udb.session() as session:
            record = NodeMessageRecord(
                id=msg_dict["id"],
                from_node=msg_dict["from_node"],
                to_node=msg_dict.get("to_node"),
                type=msg_dict.get("type", "text"),
                text=msg_dict.get("text", ""),
                payload_json=json.dumps(msg_dict.get("payload", {})),
                timestamp=msg_dict["timestamp"],
                read_by_json="[]",
            )
            session.add(record)
            session.commit()
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"failed to persist message projection {msg_dict.get('id')}: {e}") from e
    return msg_dict


def _message_record_to_dict(rec) -> dict[str, Any]:
    read_by = json.loads(rec.read_by_json) if rec.read_by_json else []
    return {
        "id": rec.id,
        "from_node": rec.from_node,
        "to_node": rec.to_node,
        "type": rec.type,
        "text": rec.text,
        "payload": json.loads(rec.payload_json) if rec.payload_json else {},
        "timestamp": rec.timestamp,
        "read_by": read_by,
    }


def _query_messages(
    node_id: str,
    since: str | None = None,
    unread_only: bool = True,
    limit: int = 50,
    include_self: bool = False,
) -> list[dict[str, Any]]:
    """Traverse Form's graph, then load matching PostgreSQL projections."""
    try:
        from app.services.federation_service import NodeMessageRecord
        from app.services import unified_db as _udb
        ids = native_federation_graph_service.visible_ids(node_id)
        if not ids:
            return []
        with _udb.session() as session:
            q = session.query(NodeMessageRecord).filter(NodeMessageRecord.id.in_(ids))
            if not include_self:
                q = q.filter(NodeMessageRecord.from_node != node_id)
            if since:
                q = q.filter(NodeMessageRecord.timestamp > since)
            q = q.order_by(NodeMessageRecord.timestamp.desc()).limit(limit)

            results = []
            for rec in q.all():
                row = _message_record_to_dict(rec)
                if unread_only and node_id in row["read_by"]:
                    continue
                results.append(row)
            return results
    except RuntimeError:
        raise
    except Exception as e:
        _msg_log.warning("Failed to query messages for %s: %s", node_id, e)
        return []


def _get_message(message_id: str) -> dict[str, Any] | None:
    try:
        if not native_federation_graph_service.has(message_id):
            return None
        from app.services.federation_service import NodeMessageRecord
        from app.services import unified_db as _udb

        with _udb.session() as session:
            rec = session.query(NodeMessageRecord).filter(NodeMessageRecord.id == message_id).first()
            return _message_record_to_dict(rec) if rec else None
    except RuntimeError:
        raise
    except Exception as e:
        _msg_log.warning("Failed to get message %s: %s", message_id, e)
        return None


def _mark_messages_read(node_id: str, msg_ids: set[str]) -> None:
    """Mark messages as read by this node in PostgreSQL."""
    if not msg_ids:
        return
    try:
        from app.services.federation_service import NodeMessageRecord
        from app.services import unified_db as _udb

        with _udb.session() as session:
            records = (
                session.query(NodeMessageRecord)
                .filter(NodeMessageRecord.id.in_(msg_ids))
                .order_by(NodeMessageRecord.id)
                .with_for_update()
            )
            for rec in records:
                read_by = json.loads(rec.read_by_json) if rec.read_by_json else []
                if node_id not in read_by:
                    read_by.append(node_id)
                    rec.read_by_json = json.dumps(read_by)
            session.commit()
    except Exception as e:
        _msg_log.warning("Failed to mark messages read for %s: %s", node_id, e)


@router.post("/federation/nodes/{node_id}/messages", status_code=201, summary="Send a message from this node. Set to_node=null to broadcast")
async def send_message(node_id: str, body: NodeMessage):
    """Send a message from this node. Set to_node=null to broadcast."""
    timestamp = datetime.now(timezone.utc).isoformat()
    try:
        graph = await _run_native_form(
            native_federation_graph_service.offer,
            from_node=node_id, to_node=body.to_node, kind=body.type,
            text=body.text, payload=body.payload, timestamp=timestamp,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    msg = {
        "id": graph["message_id"],
        "from_node": node_id,
        "to_node": body.to_node,
        "type": body.type,
        "payload": body.payload,
        "text": body.text,
        "timestamp": timestamp,
        "read_by": [],
        "graph_ack": graph,
    }
    await run_in_threadpool(_store_message, msg)
    _msg_log.info("MSG %s → %s: [%s] %s", node_id, body.to_node or "ALL", body.type, body.text[:100])
    # Push to SSE subscribers
    _notify_sse_subscribers(body.to_node, msg)
    openclaw_node_bridge_service.notify_openclaw_bridge_subscribers(body.to_node, msg)
    return msg


@router.get("/federation/nodes/{node_id}/messages", summary="Get messages for this node (direct + broadcasts)")
async def get_messages(
    node_id: str,
    since: str | None = Query(None, description="ISO timestamp — only messages after this time"),
    unread_only: bool = Query(True, description="Only messages not yet read by this node"),
    limit: int = Query(50, ge=1, le=200),
    include_self: bool = Query(False, description="Include messages sent by this node"),
    mark_read: bool = Query(
        True,
        description="Mark returned messages as read. Set false for non-consuming observation.",
    ),
):
    """Get messages for this node; observation is consuming only when requested."""
    try:
        results = await _run_native_form(
            _query_messages,
            node_id,
            since=since,
            unread_only=unread_only,
            limit=limit,
            include_self=include_self,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if mark_read:
        msg_ids = {m["id"] for m in results}
        await run_in_threadpool(_mark_messages_read, node_id, msg_ids)

    return {"node_id": node_id, "messages": results, "count": len(results)}


@router.get("/federation/messages/{message_id}", summary="Read a federation node message by id")
async def get_message_by_id(message_id: str):
    """Read a federation node message by id."""
    try:
        msg = await _run_native_form(_get_message, message_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if msg is None:
        raise HTTPException(status_code=404, detail="Message not found")
    return msg


@router.post("/federation/broadcast", status_code=201, summary="Broadcast a message to all nodes")
async def broadcast_message(body: NodeMessage):
    """Broadcast a message to all nodes."""
    timestamp = datetime.now(timezone.utc).isoformat()
    try:
        graph = await _run_native_form(
            native_federation_graph_service.offer,
            from_node=body.from_node, to_node=None, kind=body.type,
            text=body.text, payload=body.payload, timestamp=timestamp,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    msg = {
        "id": graph["message_id"],
        "from_node": body.from_node,
        "to_node": None,
        "type": body.type,
        "payload": body.payload,
        "text": body.text,
        "timestamp": timestamp,
        "read_by": [],
        "graph_ack": graph,
    }
    await run_in_threadpool(_store_message, msg)
    _msg_log.info("BROADCAST from %s: [%s] %s", body.from_node, body.type, body.text[:100])
    # Notify SSE subscribers
    _notify_sse_subscribers(None, msg)
    openclaw_node_bridge_service.notify_openclaw_bridge_subscribers(None, msg)
    return msg


# ── SSE: real-time push notifications for connected nodes ────────────

# In-memory subscriber queues: node_id → list[queue.Queue]
_sse_subscribers: dict[str, list[queue.Queue]] = {}
_sse_lock = threading.Lock()


def _notify_sse_subscribers(target_node_id: str | None, event: dict) -> None:
    """Push an event to SSE subscribers. None = broadcast to all."""
    targets = []
    if target_node_id:
        targets = _sse_subscribers.get(target_node_id, [])
    else:
        # Broadcast to all subscribers
        for queues in _sse_subscribers.values():
            targets.extend(queues)

    for q in targets:
        try:
            q.put_nowait(event)
        except queue.Full:
            pass  # Drop if subscriber is too slow


@router.get("/federation/nodes/{node_id}/stream", summary="SSE stream for a node. Pushes: messages, deploys, task events, status changes")
async def node_event_stream(node_id: str):
    """SSE stream for a node. Pushes: messages, deploys, task events, status changes.

    Connect with:
      curl -N https://api.coherencycoin.com/api/federation/nodes/{node_id}/stream

    Events are JSON objects with 'event_type' and 'data' fields.
    The stream stays open until the client disconnects.
    """
    subscriber_queue: queue.Queue = queue.Queue(maxsize=100)

    with _sse_lock:
        if node_id not in _sse_subscribers:
            _sse_subscribers[node_id] = []
        _sse_subscribers[node_id].append(subscriber_queue)

    def event_generator():
        try:
            # Send initial connected event
            yield f"data: {json.dumps({'event_type': 'connected', 'node_id': node_id})}\n\n"

            deadline = time.time() + 2.0
            delivered_ids: set[str] = set()
            delivered_any = False
            while time.time() < deadline:
                try:
                    event = subscriber_queue.get(timeout=0.1)
                    event_id = str(event.get("id") or "")
                    if event_id:
                        delivered_ids.add(event_id)
                    delivered_any = True
                    yield f"data: {json.dumps(event)}\n\n"
                    while True:
                        event = subscriber_queue.get_nowait()
                        event_id = str(event.get("id") or "")
                        if event_id:
                            delivered_ids.add(event_id)
                        yield f"data: {json.dumps(event)}\n\n"
                    break
                except queue.Empty:
                    unread = _query_messages(node_id, unread_only=True, limit=50)
                    fresh = [msg for msg in unread if str(msg.get("id") or "") not in delivered_ids]
                    if fresh:
                        msg_ids = {str(msg.get("id") or "") for msg in fresh if str(msg.get("id") or "")}
                        if msg_ids:
                            _mark_messages_read(node_id, msg_ids)
                        delivered_any = True
                        for msg in fresh:
                            event_id = str(msg.get("id") or "")
                            if event_id:
                                delivered_ids.add(event_id)
                            yield f"data: {json.dumps(msg)}\n\n"
                        break
            if not delivered_any:
                yield ": keepalive\n\n"
        finally:
            # Clean up subscriber
            with _sse_lock:
                if node_id in _sse_subscribers:
                    try:
                        _sse_subscribers[node_id].remove(subscriber_queue)
                    except ValueError:
                        pass
                    if not _sse_subscribers[node_id]:
                        del _sse_subscribers[node_id]

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Diagnostic pub/sub channel ──────────────────────────────────────

# Separate from message SSE — diagnostic events are high-frequency and
# only delivered to subscribers who explicitly opt in.
_diag_subscribers: dict[str, list[asyncio.Queue]] = {}  # node_id → queues
_diag_lock = asyncio.Lock()


@router.post("/federation/nodes/{node_id}/diag", status_code=201, summary="Publish a diagnostic event from a node. High-frequency, ephemeral")
async def publish_diagnostic(node_id: str, body: dict = {}):
    """Publish a diagnostic event from a node. High-frequency, ephemeral.

    Events are NOT persisted — only delivered to active subscribers.
    """
    event = {
        "node_id": node_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **body,
    }

    # Push to subscribers of this specific node
    for q in _diag_subscribers.get(node_id, []):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass

    # Also push to wildcard subscribers (listening to all nodes)
    for q in _diag_subscribers.get("*", []):
        try:
            q.put_nowait(event)
        except asyncio.QueueFull:
            pass

    return {"ok": True}


@router.get("/federation/nodes/{node_id}/diag/stream", summary="SSE stream for diagnostic events from a node. Use node_id='*' for all nodes")
async def subscribe_diagnostics(node_id: str):
    """SSE stream for diagnostic events from a node. Use node_id='*' for all nodes.

    Connect: curl -N https://api.coherencycoin.com/api/federation/nodes/*/diag/stream
    """
    queue: asyncio.Queue = asyncio.Queue(maxsize=500)

    async with _diag_lock:
        if node_id not in _diag_subscribers:
            _diag_subscribers[node_id] = []
        _diag_subscribers[node_id].append(queue)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'event_type': 'subscribed', 'node_id': node_id})}\n\n"

            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            async with _diag_lock:
                if node_id in _diag_subscribers:
                    try:
                        _diag_subscribers[node_id].remove(queue)
                    except ValueError:
                        pass
                    if not _diag_subscribers[node_id]:
                        del _diag_subscribers[node_id]

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Cross-instance identity recognition — recognize the same person on a peer
# ---------------------------------------------------------------------------


class IdentityRecognitionEnvelope(BaseModel):
    """A peer telling us: contributor X on my instance shares pubkey Y.

    We do not defer to the peer's claim about who their contributor is —
    we record that THEIR contributor X carries pubkey Y, and link it to
    OUR local contributor only if we also have a contributor with that
    pubkey. Sovereignty stays on both sides; the pubkey is the shared
    thread.
    """

    peer_instance_id: str
    peer_contributor_id: str
    public_key_hex: str


class IdentityAlias(BaseModel):
    peer_instance_id: str
    peer_contributor_id: str
    public_key_hex: str
    recognized_at: str | None
    signature_verified: bool


class IdentityAliasListResponse(BaseModel):
    contributor_id: str
    aliases: list[IdentityAlias]


class IdentityPerPeerCount(BaseModel):
    peer_instance_id: str
    count: int


class IdentityRecognitionSummary(BaseModel):
    """Fleet-level identity counts (no individual identities exposed)."""

    local_contributors_with_pubkey: int
    cross_instance_recognitions: int
    per_peer_counts: list[IdentityPerPeerCount]


@router.get(
    "/federation/identity/recognition-summary",
    response_model=IdentityRecognitionSummary,
    summary="Fleet-level aggregate counts of pubkey claims + cross-instance recognitions",
)
async def get_identity_recognition_summary() -> IdentityRecognitionSummary:
    """Aggregate identity counts for the federation overview.

    Returns how many local contributors have claimed pubkeys, how many
    cross-instance recognitions this instance carries, and a per-peer
    breakdown of recognized shared contributors. No individual
    contributor identities are exposed — that surface lives at
    /api/federation/identity/aliases/{contributor_id}.
    """
    from app.services import cross_instance_identity_service

    summary = cross_instance_identity_service.recognition_summary()
    return IdentityRecognitionSummary(
        local_contributors_with_pubkey=summary["local_contributors_with_pubkey"],
        cross_instance_recognitions=summary["cross_instance_recognitions"],
        per_peer_counts=[
            IdentityPerPeerCount(**c) for c in summary["per_peer_counts"]
        ],
    )


@router.post("/federation/identity/recognize", summary="Receive a cross-instance identity envelope")
async def recognize_identity(body: IdentityRecognitionEnvelope) -> dict:
    """Record a peer's recognition envelope if the pubkey matches a local claim.

    If no local contributor has claimed the shared pubkey, we record
    nothing — we never speculate about who a peer's contributor is on
    our side. When the pubkey matches, we link the peer's contributor
    to ours as a cross-instance alias.
    """
    from app.services import cross_instance_identity_service

    return cross_instance_identity_service.recognize_peer_identity(
        peer_instance_id=body.peer_instance_id,
        peer_contributor_id=body.peer_contributor_id,
        public_key_hex=body.public_key_hex,
    )


@router.get(
    "/federation/identity/aliases/{contributor_id}",
    response_model=IdentityAliasListResponse,
    summary="List known cross-instance aliases for a local contributor",
)
async def list_identity_aliases(contributor_id: str) -> IdentityAliasListResponse:
    """All peers + their contributor_ids that share a pubkey with this local one."""
    from app.services import cross_instance_identity_service

    aliases = cross_instance_identity_service.list_aliases(contributor_id)
    return IdentityAliasListResponse(
        contributor_id=contributor_id,
        aliases=[IdentityAlias(**a) for a in aliases],
    )
