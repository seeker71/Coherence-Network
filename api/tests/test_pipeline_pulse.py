"""What the dashboard says is so: where work stands, what finished lately, and what holds it up."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import models
from app.services import agent_service, agent_task_store_service, idea_service, pipeline_pulse_service, spec_registry_service

NOW = datetime.now(timezone.utc)
_N = iter(range(10_000))


def _task(kind: str, status: str, *, days_ago: float | None = 1, idea: str = "", workspace: str | None = None, **also) -> str:
    task_id = f"task_pulse_{next(_N)}"
    changed = None if days_ago is None else NOW - timedelta(days=days_ago)
    agent_task_store_service.upsert_task(
        {
            "id": task_id, "direction": "d", "task_type": kind, "status": status, "model": "m", "command": "c",
            "context": {"idea_id": idea} if idea else {}, "created_at": NOW - timedelta(days=400), "updated_at": changed,
            "tier": "t", "workspace_id": workspace, **also,
        }
    )
    return task_id


@pytest.fixture(autouse=True)
def _own_tasks(monkeypatch, set_config, tmp_path):
    set_config("agent_tasks", "persist", True)
    set_config("agent_tasks", "use_db", True)
    monkeypatch.setattr(agent_task_store_service, "_database_url", lambda: f"sqlite:///{tmp_path / 'tasks.db'}")
    monkeypatch.setattr(agent_task_store_service, "enabled", lambda: True)
    monkeypatch.setattr(agent_task_store_service, "_SCHEMA_INITIALIZED", False)
    monkeypatch.setattr(idea_service, "ideas_snapshot", lambda: [])
    monkeypatch.setattr(spec_registry_service, "list_specs", lambda **_: [])


def _pulse(**query) -> dict:
    answer = TestClient(app).get("/api/pipeline/pulse", params=query)
    assert answer.status_code == 200
    return answer.json()


def test_what_waits_is_counted_now_and_what_finished_within_the_window():
    _task("spec", "completed", days_ago=1)
    _task("spec", "failed", days_ago=6.9)
    _task("spec", "timed_out", days_ago=7.1)
    _task("spec", "completed", days_ago=200)
    _task("spec", "pending", days_ago=None)
    _task("spec", "needs_decision", days_ago=300)
    _task("merge", "completed", days_ago=100)
    phases = _pulse()["phase_stats"]
    spec = phases["spec"]
    assert {key: spec[key] for key in ("completed", "failed", "total", "success_rate", "pending", "needs_decision")} == {
        "completed": 1, "failed": 1, "total": 2, "success_rate": 0.5, "pending": 1, "needs_decision": 1,
    }
    assert datetime.fromisoformat(spec["last_finished"]) == NOW - timedelta(days=1)
    assert list(phases) == ["spec", "impl", "test", "review", "merge"]
    assert phases["merge"]["success_rate"] is None and phases["merge"]["last_finished"]
    assert phases["impl"]["last_finished"] is None
    assert _pulse(window_days=90)["phase_stats"]["spec"]["total"] == 3


def test_ideas_are_those_whose_tasks_finished_within_the_window():
    for phase in ("spec", "impl", "test", "review"):
        _task(phase, "completed", idea="whole")
    _task("spec", "completed", idea="going")
    _task("impl", "failed", idea="going")
    _task("impl", "failed", idea="halted")
    _task("spec", "completed", days_ago=30, idea="last month")
    ideas = _pulse()["ideas"]
    assert [idea["idea_id"] for idea in ideas["advancing"]] == ["whole", "going"]
    assert ideas["advancing"][1]["failed_phases"] == ["impl"]
    assert [idea["idea_id"] for idea in ideas["stuck"]] == ["halted"]
    assert [idea["idea_id"] for idea in ideas["full_cycle"]] == ["whole"]
    assert (ideas["advancing_count"], ideas["stuck_count"], ideas["full_cycle_count"]) == (2, 1, 1)


def test_the_latest_decisions_are_named_and_all_are_counted():
    for day in range(1, 23):
        _task("impl", "needs_decision", days_ago=day, idea="one", decision_prompt=f"day {day}\n" + "why " * 200)
    pulse = _pulse()
    assert pulse["needs_decision_count"] == 22 and len(pulse["needs_decision"]) == 20
    first = pulse["needs_decision"][0]
    assert first["decision_prompt"].startswith("day 1 why") and len(first["decision_prompt"]) <= 300
    assert first["idea_id"] == first["idea_name"] == "one"


def test_only_the_tasks_of_the_workspace_that_was_asked_for():
    _task("impl", "pending", workspace="other")
    _task("impl", "pending", workspace=None)
    assert _pulse()["phase_stats"]["impl"]["pending"] == 2
    assert _pulse(workspace_id="other")["phase_stats"]["impl"]["pending"] == 1
    assert _pulse(workspace_id="coherence-network")["phase_stats"]["impl"]["pending"] == 1


def _phase(**counts) -> dict:
    return {"pending": 0, "running": 0, "needs_decision": 0, "total": 0, "success_rate": None, **counts}


@pytest.mark.parametrize(
    ("phase", "without_spec", "held_up_by"),
    [
        (_phase(pending=3, needs_decision=9), 9, "stalled"),
        (_phase(pending=3, running=1, needs_decision=9), 9, "decisions_waiting"),
        (_phase(pending=3, total=10, success_rate=0.2), 9, "phase_failing"),
        (_phase(pending=3, total=4, success_rate=0.0), 9, "spec_starvation"),
        (_phase(pending=3, total=10, success_rate=0.9), 5, None),
        (_phase(), 0, None),
    ],
)
def test_what_holds_the_work_up(phase, without_spec, held_up_by):
    ideas = {"without_spec": without_spec, "total_in_portfolio": 10}
    assert pipeline_pulse_service._bottleneck({"impl": phase}, ideas, 7)["type"] == held_up_by


def test_counts_are_the_same_with_and_without_a_database(monkeypatch):
    since = NOW - timedelta(days=7)
    for status, days in (("completed", 1), ("completed", 20), ("pending", None), ("failed", 2)):
        _task("impl", status, days_ago=days, idea="one")
    agent_service.list_tasks(limit=100)

    def answers():
        counts = sorted(agent_service.get_phase_counts(changed_since=since), key=lambda row: row["status"])
        return counts, agent_service.list_changed_since(since, ("completed", "failed"), limit=5)

    stored = answers()
    mine = {k: t for k, t in agent_service._store.items() if k.startswith("task_pulse_")}
    from app.services import agent_service_list

    monkeypatch.setattr(agent_service_list, "_store", {k: mine[k] for k in list(mine)[-4:]})
    monkeypatch.setattr(agent_service_list, "_ensure_store_loaded", lambda **_: None)
    monkeypatch.setattr(agent_task_store_service, "enabled", lambda: False)
    assert answers() == stored


def test_a_status_given_as_a_word_filters_too():
    _task("impl", "timed_out")
    _task("impl", "completed")
    tasks, total, _ = agent_service.list_tasks(status="timed_out", limit=10)
    assert total == 1 and tasks[0]["status"].value == "timed_out"


def test_the_records_of_learning_are_found_and_the_newest_comes_first():
    assert (models._EVIDENCE_DIR / "commit_evidence_2026-12-29_live_tasks.json").is_file()
    runs = TestClient(app).get("/api/models/learning-dashboard").json()["recent_proof_runs"]
    assert runs
    names = [path.name for path in models._newest_first(models._PROOF_LEDGER_DIR.glob("*.json"))]
    assert names == sorted(names, reverse=True)
