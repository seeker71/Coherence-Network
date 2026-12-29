"""The task store is loaded by one caller at a time and stays readable while it is."""

from __future__ import annotations

import threading

import pytest

from app.services import agent_service_store as store, agent_task_store_service


def _task(task_id: str) -> dict:
    return {"id": task_id, "direction": "d", "command": "c", "model": "m", "task_type": "impl", "status": "pending"}


@pytest.fixture
def slow_load(monkeypatch: pytest.MonkeyPatch):
    """A database of tasks whose load waits until it is let go."""
    rows, loads, loading, release = ["a", "b"], [], threading.Event(), threading.Event()

    def load_tasks(*, include_output: bool = True, include_command: bool = True) -> list[dict]:
        loads.append(include_output)
        loading.set()
        release.wait(5)
        return [_task(row) for row in rows]

    monkeypatch.setattr(store, "_store", {})
    monkeypatch.setattr(store, "_store_loaded", False)
    monkeypatch.setattr(store, "_store_loaded_includes_output", False)
    monkeypatch.setattr(store, "_persistence_enabled", lambda: True)
    monkeypatch.setattr(store, "_db_store_reload_ttl_seconds", lambda: 60.0)
    monkeypatch.setattr(agent_task_store_service, "enabled", lambda: True)
    monkeypatch.setattr(agent_task_store_service, "load_tasks", load_tasks)
    return rows, loads, loading, release


def _start(count: int, **asked) -> list[threading.Thread]:
    threads = [threading.Thread(target=store._ensure_store_loaded, kwargs=asked) for _ in range(count)]
    for thread in threads:
        thread.start()
    return threads


def test_simultaneous_first_readers_share_one_load(slow_load) -> None:
    _, loads, loading, release = slow_load
    readers = _start(6)
    assert loading.wait(5)
    release.set()
    for reader in readers:
        reader.join(5)
    assert len(loads) == 1 and set(store._store) == {"a", "b"}


def test_an_expired_store_is_read_whole_while_it_is_loaded(slow_load, monkeypatch: pytest.MonkeyPatch) -> None:
    rows, loads, loading, release = slow_load
    release.set()
    store._ensure_store_loaded()
    release.clear()
    loading.clear()
    rows[:] = ["b", "c"]
    monkeypatch.setattr(store, "_store_loaded_at_monotonic", float("-inf"))
    (reloader,) = _start(1)
    assert loading.wait(5)
    store._ensure_store_loaded()
    assert set(store._store) == {"a", "b"}
    store._store["new"] = _task("new")
    release.set()
    reloader.join(5)
    assert set(store._store) == {"b", "c", "new"} and len(loads) == 2


def test_a_forced_load_begins_after_it_was_asked(slow_load) -> None:
    _, loads, loading, release = slow_load
    (first,) = _start(1)
    assert loading.wait(5)
    (forced,) = _start(1, force_reload=True)
    forced.join(0.2)
    release.set()
    first.join(5)
    forced.join(5)
    assert len(loads) == 2


def test_a_reader_of_outputs_loads_them_once(slow_load) -> None:
    _, loads, _, release = slow_load
    release.set()
    store._ensure_store_loaded()
    store._ensure_store_loaded(include_output=True)
    store._ensure_store_loaded(include_output=True)
    store._ensure_store_loaded()
    assert loads == [False, True]
