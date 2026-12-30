"""Tests for the story-protocol MCP tools.

Mirrors test_federation_tools.py (PR #1979) and test_cross_modal_tools.py
(PR #1960). The story-protocol tissue shipped across PRs #1931, #1934,
#1940, #1942, #1943, #1953. These seven MCP tools surface the
read-only query windows so any agent (Claude Desktop, Codex, Cursor,
A2A) can ask:

  - asset detail (asset_get)
  - content integrity (asset_verification)
  - IP registration state (ip_status)
  - per-asset evidence with applicable multiplier (evidence_for_asset)
  - aggregate render-event analytics (asset_analytics)

Write paths (asset registration, evidence submission)
are deliberately not exposed via MCP — those are state changes that
warrant explicit HTTP intent.

The tests assert the registration + dispatch contract — each tool joins TOOL_MAP and
dispatch routes to the documented REST path. Same monkeypatch
pattern as test_federation_tools.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REPO_ROOT = ROOT.parent
API_DIR = REPO_ROOT / "api"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for extra in (API_DIR, SCRIPTS_DIR):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from coherence_mcp_server import server as mcp_server  # noqa: E402


@pytest.fixture(autouse=True)
def advanced_profile(monkeypatch):
    monkeypatch.setitem(mcp_server._SETTINGS, "capability_profile", "advanced")


FIVE_STORY_PROTOCOL_TOOLS = {
    "coherence_asset_get",
    "coherence_asset_verification",
    "coherence_ip_status",
    "coherence_evidence_for_asset",
    "coherence_asset_analytics",
}


# ---------------------------------------------------------------------------
# Registration + dispatch contract
# ---------------------------------------------------------------------------


def test_all_seven_story_protocol_tools_are_registered() -> None:
    """All seven story-protocol tools join the MCP surface."""
    assert FIVE_STORY_PROTOCOL_TOOLS <= set(mcp_server.TOOL_MAP)


def test_asset_get_routes_to_assets_endpoint(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"id": "abc-123", "description": "an asset"}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_asset_get", {"asset_id": "abc-123"}
    )
    assert result["id"] == "abc-123"
    assert calls == [("/api/assets/abc-123", None)]


def test_asset_get_rejects_empty_asset_id() -> None:
    result = mcp_server.dispatch("coherence_asset_get", {})
    assert "error" in result
    assert "asset_id" in result["error"]


def test_asset_verification_routes_to_verification_endpoint(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"asset_id": "abc-123", "integrity": "verified"}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_asset_verification", {"asset_id": "abc-123"}
    )
    assert result["integrity"] == "verified"
    assert calls == [("/api/assets/abc-123/verification", None)]


def test_asset_verification_quotes_asset_id_with_special_chars(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"path": path}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    mcp_server.dispatch(
        "coherence_asset_verification", {"asset_id": "ns/with space"}
    )
    assert calls == [
        ("/api/assets/ns%2Fwith%20space/verification", None)
    ]


def test_asset_verification_rejects_empty_asset_id() -> None:
    result = mcp_server.dispatch("coherence_asset_verification", {})
    assert "error" in result


def test_ip_status_narrows_asset_payload(monkeypatch) -> None:
    """The IP-status tool reads /api/assets/{id} and narrows the payload
    to just the IP registration fields, giving callers a focused view."""
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {
            "id": "abc-123",
            "description": "irrelevant",
            "sp_ip_id": "sp:mock:abc-123",
            "ip_status": "registered",
            "ip_reason": None,
            "ipfs_cid": "Qm-noise",
        }

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_ip_status", {"asset_id": "abc-123"}
    )
    # Wraps /api/assets, narrows the response.
    assert calls == [("/api/assets/abc-123", None)]
    assert result == {
        "asset_id": "abc-123",
        "sp_ip_id": "sp:mock:abc-123",
        "ip_status": "registered",
        "ip_reason": None,
    }


def test_ip_status_propagates_upstream_error(monkeypatch) -> None:
    def fake_get(path: str, params: dict | None = None):
        return {"error": "404 Not Found"}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_ip_status", {"asset_id": "missing"}
    )
    assert "error" in result


def test_ip_status_rejects_empty_asset_id() -> None:
    result = mcp_server.dispatch("coherence_ip_status", {})
    assert "error" in result


def test_evidence_for_asset_routes_to_evidence_asset(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"asset_id": "abc-123", "submissions": [], "verifications": []}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_evidence_for_asset", {"asset_id": "abc-123"}
    )
    assert result["asset_id"] == "abc-123"
    assert calls == [("/api/evidence/asset/abc-123", None)]


def test_evidence_for_asset_rejects_empty_asset_id() -> None:
    result = mcp_server.dispatch("coherence_evidence_for_asset", {})
    assert "error" in result


def test_asset_analytics_routes_to_render_events_analytics(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"asset_id": "abc-123", "total_renders": 0}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_asset_analytics", {"asset_id": "abc-123"}
    )
    assert result["total_renders"] == 0
    assert calls == [("/api/render-events/analytics/abc-123", None)]


def test_asset_analytics_rejects_empty_asset_id() -> None:
    result = mcp_server.dispatch("coherence_asset_analytics", {})
    assert "error" in result
