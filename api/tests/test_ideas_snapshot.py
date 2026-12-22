"""Readers share one snapshot of the ideas; writers change copies and store only what they changed."""

from __future__ import annotations

import threading
import time
from uuid import uuid4

import pytest

from app.services import idea_graph_adapter, idea_service, inventory_service


@pytest.fixture
def idea() -> str:
    idea_id = f"snapshot-{uuid4().hex[:8]}"
    idea_service.create_idea(
        idea_id=idea_id, name=idea_id, description="d", potential_value=30.0, estimated_cost=5.0, confidence=0.5,
    )
    return idea_id


def _expire() -> None:
    idea_service._IDEAS_CACHE["expires_at"] = 0.0


def test_readers_leave_the_shared_ideas_as_they_are(idea: str) -> None:
    shared = idea_service.ideas_snapshot()
    before = [i.model_dump() for i in shared]

    idea_service.get_idea(idea).name = "changed by its reader"
    idea_service.list_ideas().ideas[0].tags.append("changed by its reader")
    for read in (
        idea_service.count_ideas,
        idea_service.compute_progress_dashboard,
        idea_service.list_showcase_ideas,
        idea_service.compute_governance_health,
        lambda: idea_service.list_children_of(idea),
        lambda: idea_service.get_rollup_progress(idea),
        lambda: idea_service.select_idea(),
        lambda: idea_service.get_idea_activity(idea),
        lambda: inventory_service.build_spec_process_implementation_validation_flow(idea_id=idea),
    ):
        read()

    assert idea_service.ideas_snapshot() is shared
    assert [i.model_dump() for i in shared] == before


def test_a_write_stores_only_what_it_changed(idea: str, monkeypatch: pytest.MonkeyPatch) -> None:
    saved: list[str] = []
    save = idea_graph_adapter.save_single_idea
    monkeypatch.setattr(
        idea_graph_adapter, "save_single_idea", lambda i, position=0: (saved.append(i.id), save(i, position))
    )
    idea_service._read_ideas(persist_ensures=True)
    saved.clear()

    idea_service.create_idea(
        idea_id=f"{idea}-b", name="b", description="d", potential_value=1.0, estimated_cost=1.0, confidence=0.5,
    )
    assert saved == [f"{idea}-b"]

    saved.clear()
    idea_service.update_ideas_batch([{"idea_id": idea, "actual_value": 7.0}])
    assert saved == [idea]
    idea_service._invalidate_ideas_cache()
    assert idea_service.get_idea(idea).actual_value == 7.0


def test_one_caller_reloads_while_the_others_read_on(idea: str, monkeypatch: pytest.MonkeyPatch) -> None:
    loads, loading, release = [], threading.Event(), threading.Event()
    load = idea_graph_adapter.load_ideas

    def slow_load():
        loads.append(1)
        loading.set()
        release.wait(5)
        return load()

    expired = idea_service.ideas_snapshot()
    monkeypatch.setattr(idea_graph_adapter, "load_ideas", slow_load)
    _expire()
    reloader = threading.Thread(target=idea_service.ideas_snapshot)
    reloader.start()
    assert loading.wait(5)
    started = time.monotonic()
    assert idea_service.ideas_snapshot() is expired
    assert time.monotonic() - started < 1
    release.set()
    reloader.join()
    assert len(loads) == 1
    assert idea_service.ideas_snapshot() is not expired


def test_a_reload_that_a_write_overtook_is_not_kept(idea: str, monkeypatch: pytest.MonkeyPatch) -> None:
    load = idea_graph_adapter.load_ideas

    def overtaken():
        ideas = load()
        idea_service._invalidate_ideas_cache()
        return ideas

    monkeypatch.setattr(idea_graph_adapter, "load_ideas", overtaken)
    _expire()
    idea_service.ideas_snapshot()
    assert idea_service._cached_ideas() == (None, False)


def test_a_write_during_a_reload_keeps_what_changed_since(idea: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import graph_service

    loading, release, load = threading.Event(), threading.Event(), idea_graph_adapter.load_ideas

    def slow_load():
        ideas = load()
        loading.set()
        release.wait(5)
        return ideas

    idea_service.ideas_snapshot()
    _expire()
    graph_service.update_node(idea, properties={"confidence": 0.25})
    monkeypatch.setattr(idea_graph_adapter, "load_ideas", slow_load)
    reader = threading.Thread(target=idea_service.count_ideas)
    reader.start()
    assert loading.wait(5)
    writer = threading.Thread(target=idea_service.update_idea, args=(idea,), kwargs={"actual_value": 2.0})
    writer.start()
    idea_service._write_ideas([idea_graph_adapter._node_to_idea({"id": f"{idea}-new", "name": "new"})])
    release.set()
    reader.join(5)
    writer.join(5)
    stored = idea_service.get_idea(idea)
    assert (stored.confidence, stored.actual_value) == (0.25, 2.0)
    assert idea_service.get_idea(f"{idea}-new") is not None


def test_what_a_reader_completed_is_stored_for_the_next_who_persists(idea: str) -> None:
    from app.services import graph_service

    made = f"{idea}-graph"
    graph_service.create_node(id=made, type="idea", name=made, description="d", properties={})
    idea_service._invalidate_ideas_cache()
    idea_service.count_ideas()
    assert not graph_service.get_node(made).get("open_questions")
    idea_service.list_ideas()
    assert graph_service.get_node(made)["open_questions"]


def test_a_cache_key_does_not_hold_the_database_url() -> None:
    from app.services import unified_db

    assert unified_db.database_url() not in inventory_service._inventory_environment_cache_key()
