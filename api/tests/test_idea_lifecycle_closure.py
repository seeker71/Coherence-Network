"""Tests for idea lifecycle closure (spec: idea-lifecycle-closure).

Validates:
  R3 — Review completion advances idea from reviewing to complete
"""

from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app

AUTH = {"X-API-Key": "dev-key"}
BASE = "http://test"


def _uid(prefix: str = "test-lc") -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


async def _create_idea(c: AsyncClient, idea_id: str | None = None, **overrides) -> dict:
    iid = idea_id or _uid()
    payload = {
        "id": iid,
        "name": f"Idea {iid}",
        "description": f"Test idea for lifecycle closure {iid}",
        "potential_value": 100.0,
        "estimated_cost": 10.0,
        "confidence": 0.8,
    }
    payload.update(overrides)
    r = await c.post("/api/ideas", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


# ── R3: Review completion advances idea from reviewing to complete ──────


@pytest.mark.asyncio
async def test_auto_advance_review_closes_idea():
    """When a review task completes, the idea should advance to complete+validated."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        iid = _uid("review-close")
        await _create_idea(c, idea_id=iid)

        # Advance to implementing stage first
        r = await c.patch(f"/api/ideas/{iid}", json={"stage": "implementing"}, headers=AUTH)
        assert r.status_code == 200

        # Now call auto_advance_for_task("review") — should go to reviewing, then complete
        from app.services import idea_service
        idea_service.auto_advance_for_task(iid, "review")

        # Verify the idea is now complete + validated
        r = await c.get(f"/api/ideas/{iid}")
        assert r.status_code == 200
        data = r.json()
        assert data["stage"] == "complete", f"Expected complete, got {data['stage']}"
        assert data["manifestation_status"] == "validated", f"Expected validated, got {data['manifestation_status']}"


# ── R6: Lifecycle endpoint ──────────────────────────────────────────────
