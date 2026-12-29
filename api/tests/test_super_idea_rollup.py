"""Tests for super-idea rollup criteria (spec: super-idea-rollup-criteria).

Validates:
  R1: Each super-idea has a rollup_condition field in DB
  R2: validate_super_idea(idea_id) checks all children validated + rollup condition
  R3: Super-idea manifestation_status auto-updates when rollup criteria met
  R4: Dashboard shows rollup progress (children validated / total children)
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app

AUTH = {"X-API-Key": "dev-key"}
BASE = "http://test"


def _uid(prefix: str = "rollup") -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


async def _create_idea(c: AsyncClient, idea_id: str | None = None, **overrides) -> dict:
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
# R1: rollup_condition field stored and returned
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r1_rollup_condition_stored_on_create():
    """Super-idea created with rollup_condition has it persisted and returned."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        sid = _uid("super")
        parent = await _create_idea(
            c,
            idea_id=sid,
            idea_type="super",
            rollup_condition="All child specs pass parity tests",
        )
        assert parent["rollup_condition"] == "All child specs pass parity tests"

        # Verify GET returns the field too
        r = await c.get(f"/api/ideas/{sid}")
        assert r.status_code == 200
        assert r.json()["rollup_condition"] == "All child specs pass parity tests"


@pytest.mark.asyncio
async def test_r1_rollup_condition_defaults_to_none():
    """Ideas without rollup_condition default to null."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        idea = await _create_idea(c)
        assert idea.get("rollup_condition") is None


# ---------------------------------------------------------------------------
# idea-hierarchy-super-child spec — set_parent_idea two-sided invariant
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_set_parent_idea_reparents_both_sides():
    """Reparenting a child from one super to another keeps both sides consistent.

    Strange-minimal case: a single PATCH must (a) flip child's parent_idea_id,
    (b) remove the child from the OLD super's child_idea_ids, and
    (c) append the child to the NEW super's child_idea_ids — all in one call.
    Covers every branch of set_parent_idea (old-parent removal + new-parent add
    + target update) with the smallest portfolio that can fail any of them.
    """
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        super_a = _uid("super-a")
        super_b = _uid("super-b")
        child = _uid("child")

        await _create_idea(c, idea_id=super_a, idea_type="super")
        await _create_idea(c, idea_id=super_b, idea_type="super")
        await _create_idea(c, idea_id=child, idea_type="child")

        # Establish initial parent via PATCH → set_parent_idea(child, super_a).
        # This drives the new-parent-add branch from a clean state.
        r = await c.patch(
            f"/api/ideas/{child}",
            json={"parent_idea_id": super_a},
            headers=AUTH,
        )
        assert r.status_code == 200, r.text

        body_a = (await c.get(f"/api/ideas/{super_a}")).json()
        assert child in body_a["child_idea_ids"], (
            "set_parent_idea did not append child to new parent's child_idea_ids"
        )

        # Reparent: same call must remove from super_a AND add to super_b.
        r = await c.patch(
            f"/api/ideas/{child}",
            json={"parent_idea_id": super_b},
            headers=AUTH,
        )
        assert r.status_code == 200, r.text

        # Child's own pointer flipped.
        child_after = (await c.get(f"/api/ideas/{child}")).json()
        assert child_after["parent_idea_id"] == super_b

        # Old parent's child list no longer contains the child.
        super_a_after = (await c.get(f"/api/ideas/{super_a}")).json()
        assert child not in super_a_after["child_idea_ids"]

        # New parent's child list contains the child exactly once.
        super_b_after = (await c.get(f"/api/ideas/{super_b}")).json()
        assert super_b_after["child_idea_ids"].count(child) == 1


@pytest.mark.asyncio
async def test_create_idea_with_parent_forms_edge_immediately():
    """POST /api/ideas with parent_idea_id must form the two-sided edge in one
    breath — no follow-up PATCH required.

    Strange-minimal case: one parent, one child created via POST carrying
    parent_idea_id. With the bug, child.parent_idea_id is set but the parent's
    child_idea_ids stays empty (the reciprocal edge was deferred to PATCH).
    The single assertion that fails under the bug is the parent-side read.
    """
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        parent_id = _uid("parent-create")
        child_id = _uid("child-create")

        await _create_idea(c, idea_id=parent_id, idea_type="super")
        # No PATCH — the parent edge must land at POST time.
        await _create_idea(c, idea_id=child_id, parent_idea_id=parent_id, idea_type="child")

        # Child side: own pointer set.
        child_body = (await c.get(f"/api/ideas/{child_id}")).json()
        assert child_body["parent_idea_id"] == parent_id

        # Parent side: child appears in child_idea_ids without any PATCH.
        parent_body = (await c.get(f"/api/ideas/{parent_id}")).json()
        assert child_id in parent_body["child_idea_ids"], (
            "create_idea with parent_idea_id did not form the reciprocal edge; "
            "parent.child_idea_ids is missing the child"
        )


# ---------------------------------------------------------------------------
# idea-hierarchy-super-child spec — super-ideas excluded from pickup
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_super_idea_excluded_from_select_pickup():
    """select_idea must skip super-ideas even when the portfolio is rigged so a
    super-idea would otherwise dominate.

    Strange-minimal case: a portfolio of exactly one super + one standalone,
    with the super deliberately given a far higher potential_value (so its
    score dominates), called at temperature=0 (deterministic, always-top).
    If the SUPER filter is broken the super wins on every roll. With the
    filter intact the standalone is the only legal pick, no matter the seed.
    """
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        sid = _uid("super-dominant")
        standalone_id = _uid("standalone-quiet")

        # Super has overwhelming score — would be ranked #1 without the filter.
        await _create_idea(
            c, idea_id=sid, idea_type="super",
            potential_value=1_000_000.0, estimated_cost=1.0, confidence=0.99,
        )
        # Standalone has tiny score — would lose every softmax roll.
        await _create_idea(
            c, idea_id=standalone_id, idea_type="standalone",
            potential_value=1.0, estimated_cost=100.0, confidence=0.1,
        )

        # Deterministic pick (temperature=0 → always top of filtered list).
        r = await c.post(
            "/api/ideas/select?temperature=0&seed=42",
            headers=AUTH,
        )
        assert r.status_code == 200, r.text
        picked_id = r.json()["selected"]["id"]
        assert picked_id == standalone_id, (
            f"super-idea {sid} leaked through pickup filter; got {picked_id}"
        )
