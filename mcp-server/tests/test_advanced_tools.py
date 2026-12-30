from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from coherence_mcp_server import server as mcp_server

import pytest


@pytest.fixture(autouse=True)
def advanced_profile(monkeypatch):
    monkeypatch.setitem(mcp_server._SETTINGS, "capability_profile", "advanced")


def test_node_message_tools_route_to_federation_endpoints(monkeypatch) -> None:
    post_calls: list[tuple[str, dict]] = []
    get_calls: list[tuple[str, dict]] = []

    def fake_post(path: str, body: dict) -> dict:
        post_calls.append((path, body))
        return {"id": "msg_1"}

    def fake_get(path: str, params: dict | None = None) -> dict:
        get_calls.append((path, params or {}))
        return {"messages": []}

    monkeypatch.setattr(mcp_server, "api_post", fake_post)
    monkeypatch.setattr(mcp_server, "api_get", fake_get)

    assert mcp_server.dispatch(
        "coherence_node_message_send",
        {
            "from_node_id": "node-a",
            "to_node_id": "node-b",
            "type": "text",
            "text": "hello",
            "payload": {"mood": "kind"},
        },
    ) == {"id": "msg_1"}
    assert mcp_server.dispatch(
        "coherence_node_messages",
        {"node_id": "node-b", "unread_only": False, "limit": 10},
    ) == {"messages": []}

    assert post_calls == [
        (
            "/api/federation/nodes/node-a/messages",
            {
                "to_node": "node-b",
                "type": "text",
                "text": "hello",
                "payload": {"mood": "kind"},
            },
        )
    ]
    assert get_calls == [
        (
            "/api/federation/nodes/node-b/messages",
            {"since": None, "unread_only": False, "limit": 10},
        )
    ]


def test_link_concepts_writes_a_typed_edge(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(mcp_server, "api_post", lambda path, body: calls.append((path, body)) or {"id": "edge-1"})
    mcp_server.dispatch(
        "coherence_link_concepts", {"from_id": "lc-play", "relationship_type": "enables", "to_id": "lc-trust"},
    )
    assert calls == [("/api/edges", {"from_id": "lc-play", "to_id": "lc-trust", "type": "enables"})]


@pytest.mark.parametrize("entity_type,paths", [
    ("idea", ["/api/ideas/one", "/api/ideas/one/specs", "/api/agent/tasks"]),
    ("spec", ["/api/spec-registry/one", "/api/ideas/parent"]),
    ("task", ["/api/agent/tasks/one", "/api/agent/tasks/one/log", "/api/ideas/parent"]),
])
def test_trace_reads_only_answered_routes(entity_type, paths, monkeypatch) -> None:
    calls: list[str] = []

    def fake_get(path: str, params: dict | None = None) -> dict | list:
        calls.append(path)
        if path.endswith("/specs"):
            return [{"spec_id": "a-spec"}]
        return {"idea_id": "parent", "context": {"idea_id": "parent"}}

    monkeypatch.setattr(mcp_server, "api_get", fake_get)
    traced = mcp_server.dispatch("coherence_trace", {"entity_id": "one", "entity_type": entity_type})
    assert calls == paths
    if entity_type == "idea":
        assert traced["navigation"]["spec_files"] == ["specs/a-spec.md"]


def test_workspace_tasks_only_reads(monkeypatch) -> None:
    monkeypatch.setattr(mcp_server, "api_post", lambda *args: pytest.fail("nothing is seeded"))
    assert "error" in mcp_server.dispatch("coherence_workspace_tasks", {"workspace_id": "w", "action": "seed_pipeline"})
