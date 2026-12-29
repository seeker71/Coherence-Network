"""Acceptance tests for spec: portfolio-governance-health (idea: portfolio-governance).

Covers done_when criteria:
  - GET /api/coherence returns score with signal breakdown
      (actual endpoint: GET /api/coherence/score)
  - GET /api/ideas/right-sizing returns health counts and suggestions
  - GET /api/workspaces/{id}/vitality returns 6 health signals
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app

BASE = "http://test"


def _uid(prefix: str = "pg") -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


def _reset_services() -> None:
    from app.services import cc_treasury_service, cc_oracle_service
    cc_treasury_service.reset_treasury()
    cc_oracle_service.reset_cache()


async def _create_idea(c: AsyncClient, idea_id: str | None = None) -> dict:
    iid = idea_id or _uid("idea")
    r = await c.post("/api/ideas", json={
        "id": iid,
        "name": f"Idea {iid}",
        "description": f"Portfolio governance test idea {iid}",
        "potential_value": 100.0,
        "estimated_cost": 10.0,
        "confidence": 0.8,
    })
    assert r.status_code == 201, r.text
    return r.json()


async def _create_workspace(c: AsyncClient, ws_id: str | None = None) -> dict:
    wid = ws_id or _uid("ws")
    r = await c.post("/api/workspaces", json={"id": wid, "name": f"Workspace {wid}"})
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------------------
# 1. GET /api/coherence/score returns score with signal breakdown
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_coherence_score_returns_signals():
    """Coherence score endpoint returns aggregate score and per-signal breakdown."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        r = await c.get("/api/coherence/score")
        assert r.status_code == 200, r.text
        body = r.json()
        assert "score" in body
        assert isinstance(body["score"], (int, float))
        assert 0.0 <= body["score"] <= 1.0
        assert "signals" in body
        assert isinstance(body["signals"], dict)
        assert body["total_signals"] > 0
        assert "computed_at" in body


# ---------------------------------------------------------------------------
# 2. GET /api/ideas/right-sizing returns health counts and suggestions
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_right_sizing_returns_health():
    """Right-sizing report returns portfolio health counts and suggestions."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        r = await c.get("/api/ideas/right-sizing")
        assert r.status_code == 200, r.text
        body = r.json()

        health = body["portfolio_health"]
        assert "total" in health
        assert "healthy" in health
        assert "too_large" in health
        assert "too_small" in health

        assert isinstance(body["suggestions"], list)
        assert "generated_at" in body


# ---------------------------------------------------------------------------
# 3. GET /api/workspaces/{id}/vitality returns 6 health signals
# ---------------------------------------------------------------------------
