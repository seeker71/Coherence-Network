"""Tests for the federation pulse MCP tools.

Read-only windows any agent can ask: what is this instance breathing now
(self_pulse), and what have we observed from watched peers (peer_pulses)?
The tests assert that each tool is registered and routes to its REST path.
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


FEDERATION_TOOLS = {
    "coherence_federation_self_pulse",
    "coherence_federation_peer_pulses",
}


# ---------------------------------------------------------------------------
# Registration + dispatch contract
# ---------------------------------------------------------------------------


def test_federation_tools_are_registered() -> None:
    """The federation tools join the MCP surface."""
    assert FEDERATION_TOOLS <= set(mcp_server.TOOL_MAP)


def test_self_pulse_routes_to_pulse_self(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"overall": "breathing", "organs": [], "instance_id": "local"}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch("coherence_federation_self_pulse", {})
    assert result["overall"] == "breathing"
    assert calls == [("/api/pulse/self", None)]


def test_peer_pulses_routes_to_pulse_peers(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"instance_id": "local", "peers": [], "count": 0}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch("coherence_federation_peer_pulses", {})
    assert result == {"instance_id": "local", "peers": [], "count": 0}
    assert calls == [("/api/pulse/peers", None)]
