"""Filters of GET /api/contributions/ledger/{contributor_id}: auto_only and since."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import contribution_ledger_service

BASE = "http://test"


def _uid(prefix: str = "test") -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# Integration tests for ledger endpoint filters
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ledger_auto_only_filter():
    """GET /api/contributions/ledger/{id}?auto_only=true filters to auto-recorded entries."""
    cid = _uid("contrib")

    # Record one auto-recorded and one manual
    contribution_ledger_service.record_contribution(
        contributor_id=cid,
        contribution_type="code",
        amount_cc=5.0,
        metadata={"auto_recorded": True, "node_id": "test-node"},
    )
    contribution_ledger_service.record_contribution(
        contributor_id=cid,
        contribution_type="direction",
        amount_cc=2.0,
        metadata={"manual": True},
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        # Without filter: both entries
        r = await c.get(f"/api/contributions/ledger/{cid}")
        assert r.status_code == 200
        all_history = r.json()["history"]
        assert len(all_history) == 2

        # With auto_only: only the auto-recorded one
        r = await c.get(f"/api/contributions/ledger/{cid}?auto_only=true")
        assert r.status_code == 200
        filtered = r.json()["history"]
        assert len(filtered) == 1
        meta = json.loads(filtered[0]["metadata_json"])
        assert meta["auto_recorded"] is True


@pytest.mark.asyncio
async def test_ledger_since_filter():
    """GET /api/contributions/ledger/{id}?since=... filters by timestamp."""
    from app.services.contribution_ledger_service import (
        ContributionLedgerRecord, _ensure_schema, _session,
    )
    from uuid import uuid4 as _uuid4

    cid = _uid("contrib")
    _ensure_schema()

    # Insert an "old" record with an explicit past timestamp
    old_time = datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    # Use Z suffix which is URL-safe (no '+' that gets decoded as space)
    since_ts = "2026-01-01T00:00:00Z"

    with _session() as s:
        s.add(ContributionLedgerRecord(
            id=f"clr_{_uuid4().hex[:12]}",
            contributor_id=cid,
            contribution_type="code",
            idea_id=None,
            amount_cc=3.0,
            metadata_json=json.dumps({"batch": "old"}),
            recorded_at=old_time,
        ))

    # Record a "new" one at current time (always after since_ts in 2026)
    contribution_ledger_service.record_contribution(
        contributor_id=cid,
        contribution_type="docs",
        amount_cc=2.0,
        metadata={"batch": "new"},
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        # Without since: both
        r = await c.get(f"/api/contributions/ledger/{cid}")
        assert r.status_code == 200
        assert len(r.json()["history"]) == 2

        # With since: only the newer one
        r = await c.get(f"/api/contributions/ledger/{cid}", params={"since": since_ts})
        assert r.status_code == 200
        filtered = r.json()["history"]
        assert len(filtered) == 1
        meta = json.loads(filtered[0]["metadata_json"])
        assert meta["batch"] == "new"


@pytest.mark.asyncio
async def test_ledger_combined_filters():
    """Combined auto_only=true and since filters work together."""
    from app.services.contribution_ledger_service import (
        ContributionLedgerRecord, _ensure_schema, _session,
    )
    from uuid import uuid4 as _uuid4

    cid = _uid("contrib")
    _ensure_schema()

    old_time = datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    since_ts = "2026-01-01T00:00:00Z"

    # Insert old records with explicit past timestamp
    with _session() as s:
        s.add(ContributionLedgerRecord(
            id=f"clr_{_uuid4().hex[:12]}",
            contributor_id=cid,
            contribution_type="code",
            idea_id=None,
            amount_cc=1.0,
            metadata_json=json.dumps({"auto_recorded": True, "tag": "old_auto"}),
            recorded_at=old_time,
        ))
        s.add(ContributionLedgerRecord(
            id=f"clr_{_uuid4().hex[:12]}",
            contributor_id=cid,
            contribution_type="code",
            idea_id=None,
            amount_cc=1.0,
            metadata_json=json.dumps({"tag": "old_manual"}),
            recorded_at=old_time,
        ))

    # Record new entries at current time (2026+)
    contribution_ledger_service.record_contribution(
        contributor_id=cid, contribution_type="code", amount_cc=1.0,
        metadata={"auto_recorded": True, "tag": "new_auto"},
    )
    contribution_ledger_service.record_contribution(
        contributor_id=cid, contribution_type="code", amount_cc=1.0,
        metadata={"tag": "new_manual"},
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as c:
        r = await c.get(
            f"/api/contributions/ledger/{cid}",
            params={"auto_only": "true", "since": since_ts},
        )
        assert r.status_code == 200
        filtered = r.json()["history"]
        assert len(filtered) == 1
        meta = json.loads(filtered[0]["metadata_json"])
        assert meta["tag"] == "new_auto"
