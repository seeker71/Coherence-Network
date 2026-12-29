"""Live marks, the stream that tells them, and the light rows and counts a task page reads."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import agent_task_store_service, live_marks_service, task_activity_service


@pytest.fixture(autouse=True)
def _look_every_time(monkeypatch):
    monkeypatch.setattr(live_marks_service, "LOOK_EVERY_SECONDS", 0.01)
    monkeypatch.setattr(live_marks_service, "_marks", {})
    monkeypatch.setattr(live_marks_service, "_open_streams", 0)


@pytest.fixture(params=["memory", "database"], autouse=True)
def _task_store(request, set_config, tmp_path):
    if request.param == "database":
        set_config("agent_tasks", "persist", True)
        set_config("agent_tasks", "use_db", True)
        set_config("agent_tasks", "database_url", f"sqlite:///{tmp_path / 'tasks.db'}")
    assert agent_task_store_service.enabled() == (request.param == "database")


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _marks(c: AsyncClient) -> dict[str, str]:
    await asyncio.sleep(0.02)
    r = await c.get("/api/live/marks", params={"topics": "tasks,activity"})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    return r.json()


async def _task(c: AsyncClient, **context) -> dict:
    r = await c.post(
        "/api/agent/tasks",
        json={"direction": f"Look  at\n{uuid4().hex} " + "word " * 100, "task_type": "impl", "context": context},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _next_marks(stream) -> dict[str, str]:
    async for event in stream:
        if event.startswith("data: "):
            return json.loads(event.removeprefix("data: "))
    raise AssertionError("the stream ended")


@pytest.mark.asyncio
async def test_a_mark_changes_with_its_own_topic_only():
    async with _client() as c:
        await _task(c)
        first = await _marks(c)
        await c.get("/api/agent/tasks")
        assert await _marks(c) == first

        task = await _task(c)
        created = await _marks(c)
        assert created["tasks"] != first["tasks"] and created["activity"] == first["activity"]

        assert (await c.patch(f"/api/agent/tasks/{task['id']}", json={"status": "running"})).status_code == 200
        assert (await _marks(c))["tasks"] != created["tasks"]

        before = await _marks(c)
        task_activity_service.log_activity(f"t-{uuid4().hex}", "executing", {})
        after = await _marks(c)
        assert after["activity"] != before["activity"] and after["tasks"] == before["tasks"]


@pytest.mark.asyncio
async def test_an_executing_task_that_went_stale_changes_the_mark(monkeypatch):
    task_activity_service.log_activity(f"t-{uuid4().hex}", "executing", {})
    before = task_activity_service.mark()
    monkeypatch.setattr(task_activity_service, "_ACTIVE_TTL_SECONDS", -1)
    assert task_activity_service.mark() != before


@pytest.mark.asyncio
async def test_unknown_or_no_topics_are_refused():
    async with _client() as c:
        for path in ("/api/live", "/api/live/marks"):
            for topics in ("secrets", " , "):
                assert (await c.get(path, params={"topics": topics})).status_code == 422


@pytest.mark.asyncio
async def test_a_topic_of_a_later_version_does_not_take_the_known_ones_away():
    async with _client() as c:
        assert set((await c.get("/api/live/marks", params={"topics": "tasks,later"})).json()) == {"tasks"}


@pytest.mark.asyncio
async def test_the_stream_tells_the_marks_now_and_when_they_change():
    stream = live_marks_service.open_stream(["activity"])
    now = await _next_marks(stream)
    waiting = asyncio.create_task(_next_marks(stream))
    await asyncio.sleep(0.05)
    assert not waiting.done()
    task_activity_service.log_activity(f"t-{uuid4().hex}", "executing", {})
    assert await asyncio.wait_for(waiting, 2) != now


@pytest.mark.asyncio
async def test_streams_are_limited_and_each_gives_its_place_back(monkeypatch):
    monkeypatch.setattr(live_marks_service, "MAX_STREAMS", 1)
    held = live_marks_service.open_stream(["activity"])
    async with _client() as c:
        full = await c.get("/api/live", params={"topics": "activity"})
        assert full.status_code == 204
        assert (await _marks(c))["activity"]

        reading = asyncio.create_task(_next_marks(held))
        await reading
        cancelled = asyncio.create_task(_next_marks(held))
        await asyncio.sleep(0.03)
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        held.close()
        assert live_marks_service._open_streams == 0

        monkeypatch.setattr(live_marks_service, "STREAM_SECONDS", 0.05)
        ended = await c.get("/api/live", params={"topics": "activity"})
        assert ended.status_code == 200 and ended.headers["content-type"].startswith("text/event-stream")
        assert ended.text.startswith("retry: 5000\n\ndata: {")
        assert live_marks_service._open_streams == 0


@pytest.mark.asyncio
async def test_a_topic_that_cannot_be_read_keeps_its_mark(monkeypatch):
    async with _client() as c:
        before = await _marks(c)

        def broken() -> str:
            raise RuntimeError("no database")

        monkeypatch.setitem(live_marks_service.TOPICS, "tasks", broken)
        assert (await _marks(c))["tasks"] == before["tasks"]


@pytest.mark.asyncio
async def test_rows_are_light_and_name_their_idea():
    async with _client() as c:
        idea = {"id": f"idea-{uuid4().hex[:8]}", "name": "A garden for all", "description": "d", "potential_value": 1,
                "estimated_cost": 1, "confidence": 0.5}
        assert (await c.post("/api/ideas", json=idea)).status_code == 201
        task = await _task(c, idea_id=idea["id"])
        r = (await c.get("/api/agent/tasks", params={"view": "row", "limit": 5})).json()
        row = next(t for t in r["tasks"] if t["id"] == task["id"])
        assert (row["idea_id"], row["idea_name"], row["status"]) == (idea["id"], idea["name"], "pending")
        assert "context" not in row and len(row["direction"]) <= 280 and row["direction"].startswith("Look at ")
        assert r["mark"] == (await _marks(c))["tasks"]
        full = (await c.get("/api/agent/tasks", params={"limit": 5})).json()
        assert full["total"] == r["total"] and full["tasks"][0]["context"] and "mark" not in full


@pytest.mark.asyncio
async def test_counts_agree_with_the_list_for_every_filter():
    async with _client() as c:
        await _task(c)
        for filters in ({}, {"task_type": "impl"}, {"task_type": "review"}, {"workspace_id": "coherence-network"},
                        {"workspace_id": "elsewhere"}, {"task_type": "impl", "workspace_id": "coherence-network"}):
            counts = (await c.get("/api/agent/tasks/count", params=filters)).json()
            listed = (await c.get("/api/agent/tasks", params={**filters, "limit": 1})).json()
            assert counts["total"] == listed["total"] == sum(counts["by_status"].values()), filters
