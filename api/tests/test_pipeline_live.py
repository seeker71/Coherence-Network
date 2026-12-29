"""What the pipeline page says is so: who is there, what ran, and when something last did."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.routers import task_activity_routes
from app.services import agent_task_store_service, federation_service, idea_service, live_marks_service, task_activity_service
from app.services.federation_service import FederationNodeRecord


@pytest.fixture(autouse=True)
def _empty_log(monkeypatch):
    for name, empty in {"_ACTIVITY_LOG": [], "_TASK_STREAMS": {}, "_ACTIVE_TASKS": {}, "_STARTED": {}}.items():
        monkeypatch.setattr(task_activity_service, name, empty)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _node(c: AsyncClient, **also) -> dict:
    node = {"node_id": uuid4().hex[:16], "hostname": f"{uuid4().hex[:8]}.local", "os_type": "linux", **also}
    assert (await c.post("/api/federation/nodes", json=node)).status_code == 201
    return node


async def _listed(c: AsyncClient, node: dict) -> dict:
    return next(n for n in (await c.get("/api/federation/nodes")).json() if n["node_id"] == node["node_id"])


def _last_seen(node: dict, ago: timedelta) -> None:
    with federation_service._session() as s:
        rec = s.query(FederationNodeRecord).filter_by(node_id=node["node_id"]).one()
        rec.last_seen_at = (datetime.now(timezone.utc) - ago).isoformat().replace("+00:00", "Z")


@pytest.mark.asyncio
async def test_a_node_is_offline_after_three_of_its_own_heartbeats_and_back_with_the_next():
    async with _client() as c:
        node = await _node(c, heartbeat_interval_ms=300_000)
        _last_seen(node, timedelta(minutes=14, seconds=50))
        assert (await _listed(c, node))["status"] == "online"
        before = federation_service.nodes_mark()
        _last_seen(node, timedelta(minutes=15, seconds=5))
        assert (await _listed(c, node))["status"] == "offline"
        stats = (await c.get("/api/federation/nodes/stats")).json()
        assert stats["nodes"][node["node_id"]]["status"] == "offline"
        assert federation_service.nodes_mark() != before

        beat = await c.post(f"/api/federation/nodes/{node['node_id']}/heartbeat", json={"status": "degraded"})
        assert beat.status_code == 200
        assert (await _listed(c, node))["status"] == "degraded"


@pytest.mark.parametrize(
    ("last_seen_at", "interval", "status"),
    [
        ("2026-01-01T00:00:00Z", 900_000, "online"),
        ("2026-01-01T00:00:00", 900_000, "online"),
        ("2025-12-31T23:14:59Z", 900_000, "offline"),
        ("2025-12-31T23:59:00Z", 0, "online"),
        ("2026-01-01T00:05:00Z", 900_000, "online"),
        ("", 900_000, "offline"),
        ("soon", 900_000, "offline"),
        (None, None, "offline"),
    ],
)
def test_the_status_of_a_node(last_seen_at, interval, status):
    rec = FederationNodeRecord(last_seen_at=last_seen_at, heartbeat_interval_ms=interval, status="online")
    assert federation_service.node_status(rec, {}, datetime(2026, 1, 1, tzinfo=timezone.utc)) == status


@pytest.mark.asyncio
async def test_a_node_silent_for_itself_is_here_while_its_worker_reports():
    async with _client() as c:
        node = await _node(c, heartbeat_interval_ms=300_000)
        _last_seen(node, timedelta(minutes=50))
        assert (await _listed(c, node))["status"] == "offline"
        before = federation_service.nodes_mark()
        said = {"event_type": "heartbeat", "node_id": node["node_id"]}
        assert (await c.post("/api/agent/tasks/long/activity", json=said)).status_code < 300
        listed = await _listed(c, node)
        assert listed["status"] == "online"
        assert datetime.fromisoformat(listed["last_seen_at"]) > datetime.now(timezone.utc) - timedelta(minutes=1)
        assert federation_service.nodes_mark() != before


@pytest.mark.asyncio
async def test_silence_alone_changes_the_mark_of_nodes(monkeypatch):
    async with _client() as c:
        await _node(c)
    before = federation_service.nodes_mark()
    assert federation_service.nodes_mark() == before
    monkeypatch.setattr(federation_service, "_MISSED_HEARTBEATS", -1)
    assert federation_service.nodes_mark() != before


@pytest.mark.asyncio
async def test_the_last_results_of_a_node_are_the_latest_ones():
    async with _client() as c:
        node = await _node(c)
        for event_type in ["failed"] * 5 + ["completed"] * 10:
            task_activity_service.log_activity(
                uuid4().hex, event_type, {"node_name": node["hostname"], "provider": "p"}
            )
        streak = (await _listed(c, node))["streak"]
    assert streak["last_10"] == ["ok"] * 10
    assert streak["by_provider"]["p"]["last_5"] == ["ok"] * 5
    assert streak["total_resolved"] == 15


def test_the_log_and_the_streams_of_its_tasks_keep_the_same_events(monkeypatch):
    monkeypatch.setattr(task_activity_service, "_MAX_ACTIVITY", 10)
    for n in range(35):
        task_activity_service.log_activity(f"task-{n % 7}", "progress", {"n": n})
    log = task_activity_service._ACTIVITY_LOG
    assert [e["data"]["n"] for e in log] == list(range(25, 35))
    streams = task_activity_service._TASK_STREAMS
    assert sorted(e["data"]["n"] for s in streams.values() for e in s) == list(range(25, 35))
    task_activity_service.log_activity("other", "progress", {})
    assert all(streams.values())


@pytest.fixture
def now(monkeypatch):
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    monkeypatch.setattr(task_activity_service, "datetime", Clock)
    return now


def test_a_task_took_as_long_as_since_it_was_first_heard_of(now):
    task_activity_service.log_activity("t", "claimed", {})
    now[0] += timedelta(seconds=60)
    task_activity_service.log_activity("t", "progress", {})
    assert task_activity_service.get_active_tasks()[0]["started_at"] == "2026-01-01T00:00:00+00:00"
    now[0] += timedelta(seconds=30)
    assert task_activity_service.log_activity("t", "completed", {})["data"]["duration_s"] == 90
    task_activity_service.log_activity("t", "claimed", {})
    assert task_activity_service.log_activity("t", "completed", {"duration_s": 7})["data"]["duration_s"] == 7
    assert not task_activity_service._STARTED


def _log(what: str, **data) -> dict:
    return task_activity_service.log_activity("t", what, data)


def test_a_worker_that_only_says_it_is_still_at_it_keeps_its_task(now):
    _log("claimed", node_name="here", task_type="impl")
    mark = task_activity_service.mark()
    for _ in range(40):
        now[0] += timedelta(seconds=30)
        _log("heartbeat")
    assert task_activity_service.mark() == mark
    [task] = task_activity_service.get_active_tasks()
    assert (task["node_name"], task["data"], task["started_at"][:16]) == ("here", {"task_type": "impl"}, "2026-01-01T00:00")
    assert _log("completed")["data"]["duration_s"] == 1200
    for late in ("heartbeat", "heartbeat", "progress", "output", "heartbeat"):
        _log(late)
        assert task_activity_service.get_active_tasks() == []
    items, total = task_activity_service.get_activity_page(limit=3, heartbeats=False)
    assert ([e["event_type"] for e in items], total) == (["output", "progress", "completed"], 4)


def test_a_task_is_known_again_by_what_its_worker_says_after_a_restart():
    _log("heartbeat")
    assert [t["task_id"] for t in task_activity_service.get_active_tasks()] == ["t"]


@pytest.mark.parametrize(("after", "what"), [(timedelta(minutes=5), "claimed"), (timedelta(days=1), "executing")])
def test_another_attempt_is_counted_from_its_own_start(now, after, what):
    _log("claimed", idea_id="old")
    now[0] += after
    _log(what)
    now[0] += timedelta(seconds=60)
    assert _log("completed")["data"]["duration_s"] == 60


@pytest.mark.asyncio
async def test_an_answer_carries_the_mark_it_stands_for(monkeypatch):
    monkeypatch.setattr(live_marks_service, "LOOK_EVERY_SECONDS", 0)
    async with _client() as c:
        for path, topic in {
            "/api/federation/nodes": "nodes",
            "/api/agent/tasks/count": "tasks",
            "/api/providers/stats": "tasks",
            "/api/agent/tasks/active": "activity",
            "/api/agent/tasks/activity": "activity",
        }.items():
            answer = await c.get(path)
            marks = (await c.get("/api/live/marks", params={"topics": topic})).json()
            assert answer.headers["x-live-mark"] == marks[topic], path


@pytest.mark.parametrize("persist", [False, True])
@pytest.mark.asyncio
async def test_what_changed_lately_and_when_the_last_did(persist, set_config, tmp_path, monkeypatch):
    if persist:
        set_config("agent_tasks", "persist", True)
        set_config("agent_tasks", "use_db", True)
        set_config("agent_tasks", "database_url", f"sqlite:///{tmp_path / 'tasks.db'}")
    assert agent_task_store_service.enabled() == persist
    async with _client() as c:

        async def count(**params) -> dict:
            r = await c.get("/api/agent/tasks/count", params=params)
            assert r.status_code == 200, r.text
            return r.json()

        before = await count(changed_within_hours=1)
        ids = []
        for _ in range(3):
            r = await c.post("/api/agent/tasks", json={"direction": "Look", "task_type": "impl"})
            ids.append(r.json()["id"])
        for one in (ids[0], ids[2], ids[1]):
            await asyncio.sleep(0.002)
            assert (await c.patch(f"/api/agent/tasks/{one}", json={"status": "running"})).status_code == 200

        now = await count(changed_within_hours=1)
        assert now["by_status"] == (plain := await count())["by_status"] and set(plain) == {"total", "by_status"}
        assert now["changed"]["running"] - before["changed"].get("running", 0) == 3

        rows = (await c.get("/api/agent/tasks", params={"view": "row", "order": "changed", "limit": 3})).json()
        assert [t["id"] for t in rows["tasks"]] == [ids[1], ids[2], ids[0]]
        assert datetime.fromisoformat(now["last_changed"]["running"]) == datetime.fromisoformat(
            rows["tasks"][0]["updated_at"].replace("Z", "+00:00")
        )
        waiting = await c.post("/api/agent/tasks", json={"direction": "Look", "task_type": "impl"})
        changed = (await c.get("/api/agent/tasks", params={"view": "row", "order": "changed", "limit": 100})).json()
        assert waiting.json()["id"] not in {t["id"] for t in changed["tasks"]}
        for hours in (0, 8761):
            assert (await c.get("/api/agent/tasks/count", params={"changed_within_hours": hours})).status_code == 422

        idea = {"id": f"idea-{uuid4().hex[:8]}", "name": "A solar oven"}
        monkeypatch.setattr(idea_service, "idea_names", lambda ids: {idea["id"]: idea["name"]} if idea["id"] in ids else {})
        made = await c.post(
            "/api/agent/tasks", json={"direction": "Look", "task_type": "impl", "context": {"idea_id": idea["id"]}}
        )
        for task_id in (made.json()["id"], "unknown"):
            await c.post(f"/api/agent/tasks/{task_id}/activity", json={"event_type": "progress"})
        for events in (
            (await c.get("/api/agent/tasks/active")).json(),
            (await c.get("/api/agent/tasks/activity")).json()["items"],
        ):
            about = {e["task_id"]: e["data"] for e in events}
            assert about[made.json()["id"]] == {"idea_id": idea["id"], "idea_name": idea["name"]}
            assert about["unknown"] == {}


@pytest.mark.asyncio
async def test_the_stream_of_a_task_goes_on_where_it_was_when_old_events_leave_the_log(monkeypatch):
    monkeypatch.setattr(task_activity_service, "_MAX_ACTIVITY", 3)
    pause = asyncio.sleep
    monkeypatch.setattr(task_activity_routes.asyncio, "sleep", lambda _: pause(0))
    _log("claimed", n=0)
    _log("progress", n=1)
    said = (await task_activity_routes.task_events_sse("t")).body_iterator
    heard = [json.loads((await anext(said))[6:])["data"]["n"] for _ in range(2)]
    for n in (2, 3):
        _log("progress", n=n)
    _log("completed", n=4)
    heard += [json.loads(line[6:]).get("data", {}).get("n") async for line in said]
    assert heard == [0, 1, 2, 3, 4, None]
