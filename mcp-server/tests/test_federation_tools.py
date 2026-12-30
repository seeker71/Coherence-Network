"""Tests for the federation sovereign-instance MCP tools.

Mirrors what test_cross_modal_tools.py did for the cross-modal substrate
query surface (PR #1960). The federation tissue shipped in PRs #1974
(instance pulse), #1975 (substrate exchange), #1976 (capability
declarations), #1977 (value flow). These six MCP tools expose the
read-only query windows so any agent (Claude Desktop, Codex, Cursor,
A2A) can ask:

  - what is this instance breathing now? (self_pulse)
  - what have we observed from watched peers? (peer_pulses)
  - what does this instance claim it carries? (self_capabilities)
  - what do we attest about peer X? (substrate_alignment)
  - what is the structural inventory we hold? (substrate_canonicals)
  - who are the registered peers? (known_peers)

Write-paths (mirror-asset, read-attribution, settlement-share,
sign-capability) are deliberately not exposed via MCP — those are state
changes that warrant explicit HTTP-level intent.

The tests assert the registration + dispatch contract — the tool joins TOOL_MAP and
`dispatch` routes to the documented REST path. Same monkeypatch
pattern as test_cross_modal_tools.py.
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


SIX_FEDERATION_TOOLS = {
    "coherence_federation_self_pulse",
    "coherence_federation_peer_pulses",
    "coherence_federation_self_capabilities",
    "coherence_federation_substrate_alignment",
    "coherence_federation_substrate_canonicals",
    "coherence_federation_known_peers",
}


# ---------------------------------------------------------------------------
# Registration + dispatch contract
# ---------------------------------------------------------------------------


def test_all_six_federation_tools_are_registered() -> None:
    """All six federation tools join the MCP surface."""
    assert SIX_FEDERATION_TOOLS <= set(mcp_server.TOOL_MAP)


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


def test_self_capabilities_routes_to_capabilities_self(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"truth_source": "self", "instance_id": "local"}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch("coherence_federation_self_capabilities", {})
    assert result["truth_source"] == "self"
    assert calls == [("/api/federation/capabilities/self", None)]


def test_substrate_alignment_routes_to_attestations(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"peer_instance_id": "node-b", "attestations": [], "count": 0}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_federation_substrate_alignment", {"peer_id": "node-b"}
    )
    assert result["peer_instance_id"] == "node-b"
    assert calls == [
        ("/api/federation/substrate/attestations/node-b", None)
    ]


def test_substrate_alignment_quotes_peer_id_with_special_chars(monkeypatch) -> None:
    """Peer IDs with slashes / spaces must be URL-quoted on the way in."""
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"path": path}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    mcp_server.dispatch(
        "coherence_federation_substrate_alignment",
        {"peer_id": "ns/with slash"},
    )
    # urllib.parse.quote with safe='' encodes both '/' and ' '
    assert calls == [
        ("/api/federation/substrate/attestations/ns%2Fwith%20slash", None)
    ]


def test_substrate_alignment_rejects_empty_peer_id() -> None:
    result = mcp_server.dispatch(
        "coherence_federation_substrate_alignment", {}
    )
    assert "error" in result
    assert "peer_id" in result["error"]


def test_substrate_canonicals_routes_to_canonicals(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"instance_id": None, "canonicals": [], "count": 0}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch(
        "coherence_federation_substrate_canonicals", {}
    )
    assert "canonicals" in result
    assert calls == [("/api/federation/substrate/canonicals", None)]


def test_known_peers_routes_to_instances(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return []

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    result = mcp_server.dispatch("coherence_federation_known_peers", {})
    assert result == []
    assert calls == [("/api/federation/instances", None)]
