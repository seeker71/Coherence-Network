from __future__ import annotations

from datetime import datetime, timezone

from starlette.datastructures import QueryParams

from app.models.runtime import RuntimeEvent, RuntimeEventCreate
from app.services import runtime_service
from app.services import idea_service


def test_query_summary_redacts_secret_bearing_values() -> None:
    from app import main as api_main

    count, samples, heavy = api_main._query_summary(
        QueryParams(
            [
                ("token", "private-household-value"),
                ("sheet_token", "private-sheet-value"),
                ("limit", "20"),
                ("q", "visible-search"),
            ]
        )
    )

    assert count == 4
    assert samples == [
        {"k": "token", "v": "[redacted]"},
        {"k": "sheet_token", "v": "[redacted]"},
        {"k": "limit", "v": "20"},
        {"k": "q", "v": "visible-search"},
    ]
    assert heavy == {"limit": "20"}


def test_startup_cache_warm_is_disabled_by_file_configuration(monkeypatch) -> None:
    from app import main as api_main

    monkeypatch.setattr(api_main, "get_bool", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        api_main.threading,
        "Thread",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("disabled cache warm must not start a thread")
        ),
    )

    assert api_main._start_startup_cache_warm() is False


def test_noisy_activity_runtime_events_flush_as_bucket_summary(monkeypatch):
    from app import main as api_main

    api_main._RUNTIME_AGGREGATE_BUCKETS.clear()
    monkeypatch.setattr(api_main, "_runtime_aggregate_bucket_seconds", lambda: 60)
    monkeypatch.setattr(api_main, "_runtime_aggregate_enabled", lambda: True)

    first = RuntimeEventCreate(
        source="api",
        endpoint="/api/agent/tasks/{task_id}/activity",
        raw_endpoint="/api/agent/tasks/task-a/activity",
        method="POST",
        status_code=201,
        runtime_ms=10.0,
        metadata={"req_id": "req-a"},
    )
    second = first.model_copy(update={"runtime_ms": 20.0})

    assert api_main._record_or_aggregate_runtime_event(first, now_ts=60.0) == []
    assert api_main._record_or_aggregate_runtime_event(second, now_ts=65.0) == []

    flushed = api_main._flush_due_runtime_aggregates(now_ts=120.0)
    api_main._RUNTIME_AGGREGATE_BUCKETS.clear()

    assert len(flushed) == 1
    summary = flushed[0]
    assert summary.endpoint == "/api/agent/tasks/{task_id}/activity"
    assert summary.runtime_ms == 15.0
    assert summary.metadata["tracking_kind"] == "api_route_request_aggregate"
    assert summary.metadata["event_count"] == 2
    assert summary.metadata["total_runtime_ms"] == 30.0


def test_endpoint_summary_weights_aggregate_runtime_events(monkeypatch):
    now = datetime.now(timezone.utc)
    rows = [
        RuntimeEvent(
            id="rt_aggregate",
            source="api",
            endpoint="/api/agent/tasks/{task_id}/activity",
            raw_endpoint="/api/agent/tasks/{task_id}/activity",
            method="POST",
            status_code=201,
            runtime_ms=15.0,
            idea_id="oss-interface-alignment",
            origin_idea_id="oss-interface-alignment",
            metadata={
                "tracking_kind": "api_route_request_aggregate",
                "event_count": 4,
                "total_runtime_ms": 60.0,
            },
            runtime_cost_estimate=0.01,
            recorded_at=now,
        )
    ]

    monkeypatch.setattr(runtime_service, "list_events", lambda **_: rows)
    monkeypatch.setattr(runtime_service, "resolve_origin_idea_id", lambda idea_id: idea_id)

    summary = runtime_service.summarize_by_endpoint(seconds=3600)[0]

    assert summary.event_count == 4
    assert summary.total_runtime_ms == 60.0
    assert summary.average_runtime_ms == 15.0
    assert summary.by_source == {"api": 4}
    assert summary.status_counts == {"201": 4}


def test_domain_discovery_defaults_off_in_test_mode(set_config):
    set_config("api", "testing", True)
    set_config("api", "test_context_id", "idea-domain-test")
    set_config("ideas", "sync_enable_domain_discovery", None)

    assert idea_service._should_discover_registry_domain_ideas() is False

    set_config("ideas", "sync_enable_domain_discovery", "true")
    assert idea_service._should_discover_registry_domain_ideas() is True


def test_no_idea_is_made_from_old_records_when_told_not_to(set_config, monkeypatch):
    monkeypatch.setattr(idea_service, "_tracked_idea_ids_from_store", lambda: ["idea-of-an-old-record"])
    monkeypatch.setitem(idea_service._TRACKED_IDEA_CACHE, "expires_at", 0.0)
    set_config("ideas", "sync_enable_domain_discovery", "true")
    assert [idea.id for idea in idea_service._ensure_tracked_idea_entries([])[0]] == ["idea-of-an-old-record"]

    set_config("ideas", "sync_enable_domain_discovery", "false")
    assert idea_service._ensure_tracked_idea_entries([]) == ([], False)
    assert idea_service._discover_registry_domain_idea_ids() == []
    assert idea_service.list_tracked_idea_ids() == ["idea-of-an-old-record"], "the metrics still know of it"
    monkeypatch.setitem(idea_service._TRACKED_IDEA_CACHE, "expires_at", 0.0)


def test_route_side_effects_follow_config_in_test_mode(set_config):
    from app.routers import agent_tasks_routes

    set_config("api", "testing", True)
    set_config("api", "test_context_id", "route-side-effects")
    set_config("agent_tasks", "route_side_effects_in_tests", False)
    assert agent_tasks_routes._route_side_effects_enabled_in_tests() is False

    set_config("agent_tasks", "route_side_effects_in_tests", True)
    assert agent_tasks_routes._route_side_effects_enabled_in_tests() is True


def test_runtime_events_cache_is_per_key_and_invalidates_by_endpoint_family(monkeypatch):
    # A single-entry cache cleared on every write made every reader refetch thousands of rows per
    # request (production's API spent a core on it, 2026-10-26). Now each (limit, since, source,
    # prefix) key is cached on its own, and a new event drops only the unfiltered lists and the lists
    # of its own endpoint family.
    from app.services import runtime_service
    from app.models.runtime import RuntimeEventCreate

    runtime_service._RUNTIME_EVENTS_CACHE.clear()
    reads = {"n": 0}
    real_read = runtime_service._read_store

    def counting_read():
        reads["n"] += 1
        return real_read()

    monkeypatch.setattr(runtime_service.runtime_event_store, "enabled", lambda: False)
    monkeypatch.setattr(runtime_service, "_read_store", counting_read)

    runtime_service.list_events(limit=20, source="api", endpoint_prefix="/api/hati/mesh/organs")
    runtime_service.list_events(limit=20, source="api", endpoint_prefix="/api/reactions")
    assert reads["n"] == 2
    runtime_service.list_events(limit=20, source="api", endpoint_prefix="/api/hati/mesh/organs")
    assert reads["n"] == 2, "a cached family is served without a store read"

    runtime_service.record_event(RuntimeEventCreate(
        source="api", endpoint="/api/reactions/recent", method="GET", status_code=200, runtime_ms=1.0,
    ))
    after_write = reads["n"]  # the file store reads to append; the DB store would not
    runtime_service.list_events(limit=20, source="api", endpoint_prefix="/api/hati/mesh/organs")
    assert reads["n"] == after_write, "an event in another family leaves this family's cache alone"
    runtime_service.list_events(limit=20, source="api", endpoint_prefix="/api/reactions")
    assert reads["n"] == after_write + 1, "the written family is read fresh"
    runtime_service._RUNTIME_EVENTS_CACHE.clear()


def test_runtime_event_store_trims_telemetry_past_retention(set_config, tmp_path):
    # Requests are kept for 72 hours. The store trims past that in bounded batches, and no
    # summary says it covers more than what is kept.
    from datetime import datetime, timedelta, timezone
    from app.services import runtime_event_store as store
    from app.models.runtime import RuntimeEvent

    set_config("runtime", "events_path", "")
    set_config("database_overrides", "runtime", f"sqlite:///{tmp_path / 'events.db'}")
    set_config("runtime", "events_retention_days", 3)
    store._ENGINE_CACHE.update({"url": "", "engine": None, "sessionmaker": None})
    store._SCHEMA_INITIALIZED = False
    assert store.enabled() and store.retention_days() == 3
    assert (store.kept_seconds(3600), store.kept_seconds(7 * 86400), store.kept_seconds(1)) == (3600, 3 * 86400, 60)
    now = datetime.now(timezone.utc)

    def event(suffix: str, when: datetime) -> RuntimeEvent:
        return RuntimeEvent(
            id=f"rt_{suffix}", source="api", endpoint="/api/ping", raw_endpoint="/api/ping", method="GET",
            status_code=200, runtime_ms=1.0, idea_id=None, origin_idea_id=None, metadata={},
            runtime_cost_estimate=0.0, recorded_at=when,
        )

    store.write_event(event("old", now - timedelta(hours=73)))
    store.write_event(event("edge", now - timedelta(hours=71)))
    store.write_event(event("new", now))
    assert store.trim_older_than(store.retention_days()) == 1
    assert sorted(e.id for e in store.list_events(limit=10)) == ["rt_edge", "rt_new"]
    assert store.trim_older_than(0) == 0, "retention 0 keeps everything"
    store._ENGINE_CACHE.update({"url": "", "engine": None, "sessionmaker": None})
    store._SCHEMA_INITIALIZED = False
