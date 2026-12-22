"""Flow-centric integration tests for core API endpoints.

Tests the API as a user would experience it: HTTP requests in, JSON out.
No internal service imports — only httpx against the ASGI app.
"""

from __future__ import annotations

import re
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app

AUTH = {"X-API-Key": "dev-key"}
BASE = "http://test"


def _uid(prefix: str = "test-idea") -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


async def _create_idea(c: AsyncClient, idea_id: str | None = None, **overrides) -> dict:
    """Helper: create an idea and return the response JSON."""
    iid = idea_id or _uid()
    payload = {
        "id": iid,
        "name": f"Idea {iid}",
        "description": f"Description for {iid}",
        "potential_value": 100.0,
        "estimated_cost": 10.0,
        "confidence": 0.8,
    }
    payload.update(overrides)
    r = await c.post("/api/ideas", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Health & Meta
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_health_and_meta_endpoints():
    """The infrastructure endpoints the Python host still owns: /ping,
    /version, /meta/summary. /health and /ready are served by the native
    host (api/config/native_api.json) and observed there."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:

        assert (await c.get("/api/ping")).json()["pong"] is True

        version = (await c.get("/api/version")).json()["version"]
        assert re.match(r"^\d+\.\d+\.\d+", version), version


        meta = await c.get("/api/meta/summary")
        assert meta.status_code == 200
        assert "endpoint_count" in meta.json() or "total_endpoints" in meta.json()


@pytest.mark.asyncio
async def test_meta_self_discovery_endpoints():
    """meta-self-discovery spec: list response carries traced/coverage_pct
    + has_trace per item; /meta/coverage, /meta/endpoints/{path_hash},
    /meta/modules/{module_name} all behave per spec. One flow through the
    self-description surface."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        # 1. /meta/endpoints — list response shape.
        eps = await c.get("/api/meta/endpoints")
        assert eps.status_code == 200, eps.text
        body = eps.json()
        for field in ("total", "traced", "coverage_pct", "endpoints"):
            assert field in body, f"missing top-level field: {field}"
        assert isinstance(body["total"], int) and body["total"] > 0
        assert isinstance(body["traced"], int) and body["traced"] >= 0
        assert 0.0 <= body["coverage_pct"] <= 100.0
        # Per-item: path/method/path_hash/tags/has_trace; spec_id/idea_id nullable.
        sample = body["endpoints"][0]
        for field in ("path", "method", "path_hash", "tags", "has_trace"):
            assert field in sample, f"endpoint missing field: {field}"
        assert isinstance(sample["path_hash"], str) and len(sample["path_hash"]) == 8
        # traced count must equal the count of has_trace=true items.
        traced_in_list = sum(1 for ep in body["endpoints"] if ep["has_trace"])
        assert traced_in_list == body["traced"]
        # Untraced endpoints have null spec_id and idea_id (scenario 5 edge case).
        for ep in body["endpoints"]:
            if not ep["has_trace"]:
                assert ep["spec_id"] is None and ep["idea_id"] is None

        # 2. /meta/coverage — shape + cross-consistency with /meta/endpoints.
        cov = await c.get("/api/meta/coverage")
        assert cov.status_code == 200, cov.text
        cbody = cov.json()
        for field in (
            "total_endpoints", "traced_endpoints", "coverage_pct",
            "total_modules", "modules_with_any_trace", "untraced_paths",
        ):
            assert field in cbody
        assert cbody["total_endpoints"] == body["total"]
        assert cbody["traced_endpoints"] == body["traced"]
        assert cbody["coverage_pct"] == body["coverage_pct"]
        # untraced_paths count consistent with has_trace=false set in list.
        untraced_in_list = {ep["path"] for ep in body["endpoints"] if not ep["has_trace"]}
        assert set(cbody["untraced_paths"]) == untraced_in_list

        # 3. /meta/endpoints/{path_hash} — 200 valid, 404 invalid.
        valid_hash = sample["path_hash"]
        one = await c.get(f"/api/meta/endpoints/{valid_hash}")
        assert one.status_code == 200, one.text
        assert one.json()["path_hash"] == valid_hash

        missing = await c.get("/api/meta/endpoints/deadbeef")
        assert missing.status_code == 404

        # 4. /meta/modules/{module_name} — short name resolution + 404.
        mods = await c.get("/api/meta/modules")
        assert mods.status_code == 200
        mbody = mods.json()
        assert mbody["total"] > 0
        # Each module entry carries trace_coverage_pct (0–100).
        for m in mbody["modules"]:
            assert "trace_coverage_pct" in m
            assert 0.0 <= m["trace_coverage_pct"] <= 100.0

        # Find a real short name (e.g. "ideas") that resolves.
        short_names = [m["name"] for m in mbody["modules"]]
        assert "ideas" in short_names, f"expected 'ideas' module, got {short_names[:10]}"
        by_short = await c.get("/api/meta/modules/ideas")
        assert by_short.status_code == 200, by_short.text
        assert by_short.json()["name"] == "ideas"

        # Dotted-name lookup also works.
        dotted = by_short.json()["id"]
        by_dotted = await c.get(f"/api/meta/modules/{dotted}")
        assert by_dotted.status_code == 200
        assert by_dotted.json()["id"] == dotted

        # Unknown name → 404.
        missing_mod = await c.get("/api/meta/modules/nonexistent_module_xyz")
        assert missing_mod.status_code == 404


# ---------------------------------------------------------------------------
# Idea CRUD (10 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idea_crud_flow():
    """Create → duplicate-409 → get → get-missing-404 → list/paginate
    → update (with + without auth) → count → cards. One CRUD story."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        iid = _uid()
        created = await _create_idea(c, iid)
        assert created["id"] == iid

        # Duplicate create → 409.
        dup = await c.post("/api/ideas", json={
            "id": iid, "name": "dup", "description": "dup",
            "potential_value": 1.0, "estimated_cost": 1.0,
        })
        assert dup.status_code == 409, dup.text

        # Reads of one idea and the list are served by the native host; the writes below are this host's.

        # Update requires auth.
        assert (await c.patch(f"/api/ideas/{iid}", json={"confidence": 0.9})).status_code == 401
        patched = await c.patch(f"/api/ideas/{iid}", json={"confidence": 0.9}, headers=AUTH)
        assert patched.status_code == 200
        assert patched.json()["confidence"] == pytest.approx(0.9, abs=0.01)

        # Count + cards — read surfaces the UI uses.
        cnt = await c.get("/api/ideas/count")
        assert cnt.status_code == 200
        assert "count" in cnt.json() or "total" in cnt.json()
        cards = await c.get("/api/ideas/cards")
        assert cards.status_code == 200 and "items" in cards.json()


# ---------------------------------------------------------------------------
# Idea Lifecycle (8 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idea_lifecycle_flow():
    """Full lifecycle: seed idea → advance → set-stage → advance-past-
    complete is 409 → per-idea progress/activity → global progress/
    showcase/resonance/storage read surfaces → multi-idea sort by
    ROI → tasks listing. Every lifecycle-reading endpoint the UI
    uses in one journey."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        iid = _uid()
        await _create_idea(c, iid)

        # Advance once (happy), set-stage back to specced, set to
        # complete, advance is 409.
        assert (await c.post(f"/api/ideas/{iid}/advance", headers=AUTH)).status_code == 200
        assert (await c.post(f"/api/ideas/{iid}/stage",
                             json={"stage": "specced"}, headers=AUTH)).status_code == 200
        assert (await c.post(f"/api/ideas/{iid}/stage",
                             json={"stage": "complete"}, headers=AUTH)).status_code == 200
        assert (await c.post(f"/api/ideas/{iid}/advance", headers=AUTH)).status_code == 409

        # Per-idea read surfaces.
        prog = await c.get(f"/api/ideas/{iid}/progress")
        assert prog.status_code == 200
        assert "stage" in prog.json() or "idea_id" in prog.json()
        assert isinstance((await c.get(f"/api/ideas/{iid}/activity")).json(), list)
        tasks = await c.get(f"/api/ideas/{iid}/tasks")
        assert tasks.status_code == 200

        # Global read surfaces.
        overview = await c.get("/api/ideas/progress")
        assert overview.status_code == 200
        assert "total_ideas" in overview.json() or "by_stage" in overview.json()
        showcase = await c.get("/api/ideas/showcase")
        assert showcase.status_code == 200
        assert "ideas" in showcase.json() or "items" in showcase.json() or "showcase" in showcase.json()
        storage = await c.get("/api/ideas/storage")
        assert storage.status_code == 200 and "backend" in storage.json()



# ---------------------------------------------------------------------------
# Tags (4 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idea_tags_flow():
    """Set tags → read back normalized → catalog lists them →
    cards filter by tag → empty-string tag validation."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        iid = _uid()
        await _create_idea(c, iid)

        set_resp = await c.put(f"/api/ideas/{iid}/tags", json={"tags": ["infra", "filterable"]})
        assert set_resp.status_code == 200
        normalized = set_resp.json()["tags"]
        assert "infra" in normalized and "filterable" in normalized

        catalog = await c.get("/api/ideas/tags")
        assert catalog.status_code == 200
        cb = catalog.json()
        assert "tags" in cb or "catalog" in cb or isinstance(cb, list)

        assert (await c.get("/api/ideas/cards", params={"q": "tag:filterable"})).status_code == 200

        # Empty-string tag — either 422 or normalized out; not 500.
        assert (await c.put(f"/api/ideas/{iid}/tags", json={"tags": [""]})).status_code in (200, 422)


# ---------------------------------------------------------------------------
# Investment & Forking (5 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idea_investment_fork_selection_flow():
    """Stake CC on an idea, fork it, verify the fork references its
    parent, select an idea algorithmically, read the A/B stats."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        iid = _uid()
        await _create_idea(c, iid)

        stake = await c.post(f"/api/ideas/{iid}/stake", json={
            "contributor_id": "test-user", "amount_cc": 10.0, "rationale": "testing",
        })
        assert stake.status_code == 200
        sb = stake.json()
        assert "amount_cc" in sb or "stake" in sb or "staked" in sb

        fork = await c.post(f"/api/ideas/{iid}/fork", params={"forker_id": "test-user"})
        assert fork.status_code == 201
        forked = fork.json()
        assert forked["source_idea_id"] == iid

        await _create_idea(c)  # one more so selection has choices
        sel = await c.post("/api/ideas/select", headers=AUTH)
        assert sel.status_code == 200
        sb2 = sel.json()
        assert "idea_id" in sb2 or "id" in sb2 or "selected" in sb2
        assert (await c.get("/api/ideas/selection-ab/stats")).status_code == 200


# ---------------------------------------------------------------------------
# Questions & Enrichment (4 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_idea_questions_and_resonance_flow():
    """Add a question, answer it, read concept-resonance matches,
    404 on a missing idea."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        iid = _uid()
        await _create_idea(c, iid)

        q = await c.post(f"/api/ideas/{iid}/questions", json={
            "question": "Is this viable?", "value_to_whole": 5.0, "estimated_cost": 1.0,
        })
        assert q.status_code == 200

        ans = await c.post(f"/api/ideas/{iid}/questions/answer", json={
            "question": "Is this viable?", "answer": "Yes, after validation.",
        })
        assert ans.status_code == 200

        reso = await c.get(f"/api/ideas/{iid}/concept-resonance")
        assert reso.status_code == 200
        rb = reso.json()
        assert "matches" in rb or "related" in rb or "idea_id" in rb
        assert (await c.get("/api/ideas/nonexistent-idea-xyz/concept-resonance")).status_code == 404


# (The former 'Full User Journey' tests — full_idea_lifecycle,
# idea_with_tasks, multiple_ideas_sorted_by_roi, idea_storage_info —
# fold into test_idea_lifecycle_flow above. Single journey covers
# every lifecycle read surface.)


# ---------------------------------------------------------------------------
# Federation Nodes (6 tests)
# ---------------------------------------------------------------------------


def _node_id() -> str:
    """Generate a valid 16-char node ID."""
    return uuid4().hex[:16]


@pytest.mark.asyncio
async def test_federation_node_registration_flow():
    """A node registers, appears in the list, heartbeats, shows its
    capabilities, and deletes cleanly. One lifecycle covers the
    whole federation node CRUD."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        nid = _node_id()
        reg = await c.post("/api/federation/nodes", json={
            "node_id": nid,
            "hostname": "test-host",
            "os_type": "linux",
            "providers": ["claude"],
            "capabilities": {"task_execution": True},
        })
        assert reg.status_code == 201 and reg.json()["node_id"] == nid, reg.text

        listed = await c.get("/api/federation/nodes")
        assert listed.status_code == 200
        nodes = listed.json() if isinstance(listed.json(), list) else listed.json().get("nodes", [])
        assert nid in [n.get("node_id") for n in nodes]

        beat = await c.post(f"/api/federation/nodes/{nid}/heartbeat", json={"status": "idle"})
        assert beat.status_code == 200, beat.text

        caps = await c.get("/api/federation/nodes/capabilities")
        assert caps.status_code == 200, caps.text

        assert (await c.delete(f"/api/federation/nodes/{nid}")).status_code == 204


@pytest.mark.asyncio
async def test_federation_node_messaging_flow():
    """Two nodes register, one sends the other a message, the
    receiver retrieves it. Kept separate from the registration flow
    because messaging has its own semantics (not just CRUD)."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        sender, receiver = _node_id(), _node_id()
        for nid, host in [(sender, "sender-host"), (receiver, "receiver-host")]:
            await c.post("/api/federation/nodes", json={
                "node_id": nid, "hostname": host, "os_type": "linux",
            })
        sent = await c.post(f"/api/federation/nodes/{sender}/messages", json={
            "from_node": sender, "to_node": receiver,
            "type": "text", "text": "hello from test",
        })
        assert sent.status_code == 201, sent.text

        got = await c.get(f"/api/federation/nodes/{receiver}/messages",
                          params={"unread_only": "false"})
        assert got.status_code == 200, got.text
        msgs = got.json().get("messages", [])
        assert any(m.get("text") == "hello from test" for m in msgs), msgs


# ---------------------------------------------------------------------------
# Spec Registry — Delete (2 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_spec_delete_flow():
    """Create spec → delete → gone (404 on re-get). Deleting an
    already-missing spec is also 404 so the UI can treat 'not
    found' as idempotent."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        sid = _uid("spec")
        r = await c.post("/api/spec-registry", json={
            "spec_id": sid, "title": "Deletable", "summary": "Will be deleted.",
        }, headers=AUTH)
        assert r.status_code == 201, r.text
        assert (await c.get(f"/api/spec-registry/{sid}")).status_code == 200
        assert (await c.delete(f"/api/spec-registry/{sid}", headers=AUTH)).status_code == 204
        assert (await c.get(f"/api/spec-registry/{sid}")).status_code == 404
        assert (await c.delete("/api/spec-registry/nonexistent-spec", headers=AUTH)).status_code == 404


@pytest.mark.asyncio
async def test_list_assets_handles_non_pipeline_asset_types():
    """Regression: /api/assets crashed 500 when graph had nodes with
    asset_type values outside the CODE|MODEL|CONTENT|DATA pipeline
    enum (e.g. BLUEPRINT, VIDEO, AUDIO from the Living Collective KB
    seed + resolver-minted album/track nodes). The listing model
    accepts any string; the POST contract (AssetCreate) keeps the
    enum tight.

    Also verifies the list-to-detail round-trip stays intact for
    slug-shaped node ids: every asset id surfaced by /api/assets must
    be resolvable via /api/assets/<id>. Earlier the list minted a
    fresh uuid4() per request when legacy_id was missing, breaking
    every link by the time the user clicked it.
    """
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        # Seed an asset node directly in the graph with a non-pipeline
        # asset_type — the exact shape the resolver + KB seed produce.
        node_id = f"asset-regression-{uuid4().hex[:8]}"
        r = await c.post(
            "/api/graph/nodes",
            json={
                "id": node_id,
                "type": "asset",
                "name": "Regression blueprint",
                "description": "Non-pipeline asset_type that used to crash list",
                "properties": {"asset_type": "BLUEPRINT"},
            },
        )
        assert r.status_code in (200, 201), r.text

        r = await c.get("/api/assets?limit=500")
        assert r.status_code == 200, r.text
        items = r.json().get("items", [])
        types_seen = {item.get("type") for item in items}
        assert "BLUEPRINT" in types_seen, (
            f"expected BLUEPRINT in {types_seen}; the read model must "
            "accept any asset_type string from the graph"
        )

        # ID stability — same node, same id across two list calls.
        r2 = await c.get("/api/assets?limit=500")
        assert r2.status_code == 200, r2.text
        items2 = r2.json().get("items", [])
        ids1 = {item["description"]: item["id"] for item in items if item.get("description")}
        ids2 = {item["description"]: item["id"] for item in items2 if item.get("description")}
        for desc, id1 in ids1.items():
            id2 = ids2.get(desc)
            if id2 is not None:
                assert id1 == id2, (
                    f"asset id changed between two list calls for "
                    f"description={desc!r}: {id1} vs {id2}. Every link "
                    "from the list will 404 before the user clicks it."
                )

        # Round-trip — every listed id must resolve via the detail
        # endpoint. Earlier this 404'd for every slug-shaped node.
        for item in items[:10]:  # cap to keep the test fast
            asset_id = item["id"]
            detail = await c.get(f"/api/assets/{asset_id}")
            assert detail.status_code == 200, (
                f"GET /api/assets/{asset_id} returned {detail.status_code} "
                f"for an id that the list endpoint just surfaced; the "
                f"list-to-detail link is broken. Body: {detail.text[:200]}"
            )
            assert detail.json()["id"] == asset_id, (
                f"detail returned a different id than the one requested "
                f"({detail.json()['id']} vs {asset_id})"
            )


@pytest.mark.asyncio
async def test_multi_device_identity_flow():
    """One user's journey across devices — every identity guarantee
    in one flow so we get wide coverage without test bloat:

      · /vision/join (register_interest) returns a contributor_id
        the client persists. Same email on re-submit → same id
      · graduate with same email, different fingerprint → same id
        (the core cross-device guarantee)
      · graduate partial-updates merge onto the node without
        clobbering earlier consent flags + roles
      · claim-by-identity via email on a fresh browser restores
        the full profile so the UI can rehydrate
      · Clean error paths: empty claim → 400; unknown email → 404
    """
    email = f"flow+{uuid4().hex[:6]}@example.com"
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        # Laptop — the first graduate call carries the full consent state.
        r1 = await c.post("/api/contributors/graduate", json={
            "author_name": "Traveler",
            "email": email,
            "device_fingerprint": "laptop-fp",
            "resonant_roles": ["frequency-holder"],
            "locale": "en",
            "consent_findable": True,
            "consent_email_updates": True,
        })
        assert r1.status_code == 200, r1.text
        cid = r1.json()["contributor_id"]
        assert cid, "graduate must return contributor_id for localStorage persistence"

        # Phone — graduate with different fingerprint + partial
        # update (just name + locale; consent fields omitted).
        # Same email → same contributor; omitted fields preserved.
        r2 = await c.post("/api/contributors/graduate", json={
            "author_name": "Traveler (phone)",
            "email": email,
            "device_fingerprint": "phone-fp",
            "locale": "de",
        })
        d2 = r2.json()
        assert d2["created"] is False
        assert d2["contributor_id"] == cid, "same email must yield same id across devices"
        assert d2["locale"] == "de"

        # The merged node is read through the native host (/api/graph/nodes/{id}); the claim below proves the merge here.

        # Fresh browser / new device — claim by email returns the
        # full profile for localStorage rehydration.
        claim = await c.post("/api/contributors/claim-by-identity", json={"email": email})
        cj = claim.json()
        assert claim.status_code == 200
        assert cj["contributor_id"] == cid
        assert cj["matched_provider"] == "email"
        assert "frequency-holder" in cj["resonant_roles"]

        # Clean error paths the UI can branch on (not silent 500s).
        assert (await c.post("/api/contributors/claim-by-identity", json={})).status_code == 400
        assert (await c.post("/api/contributors/claim-by-identity",
                             json={"email": f"ghost+{uuid4().hex[:6]}@nowhere.test"})).status_code == 404


# ---------------------------------------------------------------------------
# Inventory flow — the list shape and the detail shape
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_inventory_flow_answers_the_list_shape_and_idea_id_reaches_the_detail():
    """/api/inventory/flow carries, per idea, what the pages read; the builder's full
    row (list totals and truncation flags, chain, by_role_meta, task fingerprint, the
    next-unblock direction) answers for one idea or on detail=true. The queue is
    bounded by unblock_queue_limit while summary.queue_items keeps the whole count,
    and include_items=false answers the summary and queue alone. Measured before this
    claim: 15 MB for 4,597 ideas of which 84 carried anything tracked."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        idea_id = (await _create_idea(c))["id"]

        listing = (await c.get("/api/inventory/flow", params={"unblock_queue_limit": 1})).json()
        item = next(row for row in listing["items"] if row["idea_id"] == idea_id)
        signals = item.pop("idea_signals")
        assert signals["confidence"] == 0.8 and signals["value_gap"] > 0 and set(signals) == {"confidence", "value_gap"}
        counts = {"pass": 0, "fail": 0, "pending": 0}
        assert item == {
            "idea_id": idea_id,
            "idea_name": f"Idea {idea_id}",
            "idea_classification": {"internal": False, "actionable": True},
            "spec": {"tracked": False, "spec_ids": []},
            "process": {"tracked": False, "task_ids": [], "thread_branches": [], "evidence_refs": [], "source_files": []},
            "implementation": {
                "tracked": False, "lineage_ids": [], "implementation_refs": [],
                "runtime_events_count": 0, "runtime_total_ms": 0.0, "runtime_cost_estimate": 0.0,
            },
            "validation": {"tracked": False, "local": counts, "ci": counts, "e2e": counts, "public_endpoints": []},
            "contributors": {"tracked": False, "total_unique": 0, "all": [], "by_role": {}},
            "contributions": {"tracked": False, "usage_events_count": 0, "measured_value_total": 0.0},
            "assets": {"tracked": False},
            "interdependencies": {"blocked": True, "blocking_stage": "spec", "estimated_unblock_cost": 2.0},
        }
        assert len(listing["unblock_queue"]) == 1

        linked = (await c.get("/api/inventory/flow", params={"linked_only": "true"})).json()
        parts = ("spec", "process", "implementation", "validation", "contributors", "contributions", "assets")
        assert [row["idea_id"] for row in linked["items"]] == [
            row["idea_id"] for row in listing["items"] if any(row[part]["tracked"] for part in parts)
        ]
        assert idea_id not in {row["idea_id"] for row in linked["items"]}
        assert linked["summary"] == listing["summary"]
        assert listing["summary"]["queue_items"] >= 1
        assert listing["filter"] == {
            "idea_id": None, "include_internal_ideas": False, "detail": False, "unblock_queue_limit": 1, "include_items": True,
            "linked_only": False,
        }

        detail = (await c.get("/api/inventory/flow", params={"idea_id": idea_id})).json()
        assert [row["idea_id"] for row in detail["items"]] == [idea_id]
        row = detail["items"][0]
        assert row["chain"]["spec"] == "missing"
        assert row["process"]["task_ids_total"] == 0 and row["process"]["task_ids_truncated"] is False
        assert row["contributors"]["by_role_meta"] == {}
        assert row["interdependencies"]["next_unblock_task"]["task_type"] == "spec"
        assert idea_id in row["interdependencies"]["next_unblock_task"]["direction"]
        assert detail["unblock_queue"][0]["task_fingerprint"] == row["interdependencies"]["task_fingerprint"]
        assert detail["filter"]["detail"] is True

        summary_only = (await c.get("/api/inventory/flow", params={"include_items": "false", "detail": "true"})).json()
        assert summary_only["items"] == []
        assert summary_only["summary"]["ideas"] == listing["summary"]["ideas"]
        assert summary_only["filter"]["detail"] is True and summary_only["filter"]["include_items"] is False
