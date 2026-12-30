"""Tests for the cross-modal substrate MCP tools.

The cross-modal substrate (PR #1956, scripts/intern_modality_blueprints.py)
landed seven canonical recipe-shape Blueprints with per-modality twin
families inside the actual lattice. These three tools surface that unity
through the MCP layer so any agent (Claude Desktop, Codex, Cursor, A2A)
can ask "what other modalities carry the shape I am thinking about?"
without composing the Form query by hand.

The tests assert the each tool is registered and routes to the documented REST endpoint —
dispatch monkeypatches `api_get` and asserts the URL shape. This is
the unit-level contract that the MCP transport carries.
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


# ---------------------------------------------------------------------------
# Registration + dispatch contract
# ---------------------------------------------------------------------------


def test_cross_modal_tools_are_registered() -> None:
    """All three cross-modal tools join the MCP surface alongside the substrate cluster."""
    expected = {
        "coherence_cross_modal_twins",
        "coherence_canonical_families",
        "coherence_modality_for",
    }
    assert expected <= set(mcp_server.TOOL_MAP)


def test_cross_modal_twins_routes_to_api(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"path": path}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)

    result = mcp_server.dispatch(
        "coherence_cross_modal_twins", {"canonical_name": "R_Recovery"}
    )
    assert result == {"path": "/api/substrate/cross_modal_twins/R_Recovery"}
    assert calls == [("/api/substrate/cross_modal_twins/R_Recovery", None)]


def test_canonical_families_routes_to_api(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"families": [], "count": 0}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)

    result = mcp_server.dispatch("coherence_canonical_families", {})
    assert result == {"families": [], "count": 0}
    assert calls == [("/api/substrate/canonical_families", None)]


def test_modality_for_routes_to_api(monkeypatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    def fake_get(path: str, params: dict | None = None):
        calls.append((path, params))
        return {"path": path}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)

    result = mcp_server.dispatch(
        "coherence_modality_for", {"per_modality_name": "R_Re-coherence"}
    )
    assert result == {"path": "/api/substrate/modality_for/R_Re-coherence"}
    assert calls == [("/api/substrate/modality_for/R_Re-coherence", None)]


def test_cross_modal_twins_rejects_empty_canonical_name() -> None:
    result = mcp_server.dispatch("coherence_cross_modal_twins", {})
    assert "error" in result


def test_modality_for_rejects_empty_per_modality_name() -> None:
    result = mcp_server.dispatch("coherence_modality_for", {})
    assert "error" in result
