"""Pipeline pulse — where work stands in the idea→spec→impl→verify pipeline, and what holds it up.

What waits, runs or needs a decision is counted as it is now, over every task. What finished is
counted within the window that was asked for: a rate from last summer says nothing about today.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services import agent_service, idea_service, spec_registry_service

# These are always told of; other task types where there are any.
_PHASES = ("spec", "impl", "test", "review")
_LATER_PHASES = ("code-review", "merge", "deploy", "verify", "reflect", "heal")
_FAILED = ("failed", "timed_out")
_FINISHED = ("completed", *_FAILED)

_IDEAS_NAMED = 20
_DECISIONS_NAMED = 20
_PROMPT_CHARS = 300
# Fewer results than this are chance, not a rate.
_RATE_FROM = 5
_LOW_RATE = 0.5
_MOST = 0.7


def compute_pulse(window_days: int = 7, task_limit: int = 5000, workspace_id: str | None = None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=window_days)
    phases = _phases(agent_service.get_phase_counts(workspace_id=workspace_id, changed_since=since))
    finished = agent_service.list_changed_since(since, _FINISHED, limit=task_limit, workspace_id=workspace_id)
    decisions, decisions_count, _ = agent_service.list_tasks(
        status="needs_decision", limit=_DECISIONS_NAMED, offset=0, workspace_id=workspace_id, last_changed_first=True
    )
    ideas = _ideas(finished, workspace_id)
    names = idea_service.idea_names(
        {idea["idea_id"] for kind in ("advancing", "stuck", "full_cycle") for idea in ideas[kind]}
        | {_idea_of(task) for task in decisions}
    )
    for kind in ("advancing", "stuck", "full_cycle"):
        for idea in ideas[kind]:
            idea["idea_name"] = names.get(idea["idea_id"], idea["idea_id"])

    in_window = sum(phase["completed"] + phase["failed"] for phase in phases.values())
    return {
        "generated_at": now.isoformat(),
        "window_days": window_days,
        "task_count": in_window,
        "phase_stats": phases,
        "bottleneck": _bottleneck(phases, ideas, window_days),
        "balance": {phase: round(phases[phase]["total"] / in_window, 2) if in_window else 0.0 for phase in _PHASES},
        "ideas": ideas,
        "needs_decision": [_decision(task, names) for task in decisions],
        "needs_decision_count": decisions_count,
    }


def _phases(counts: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    of_type: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in counts:
        of_type[row["task_type"]][row["status"]] = row
    others = sorted(set(of_type) - set(_PHASES) - set(_LATER_PHASES))
    shown = [*_PHASES, *(phase for phase in (*_LATER_PHASES, *others) if phase in of_type)]
    return {phase: _phase(of_type.get(phase, {})) for phase in shown}


def _phase(by_status: dict[str, dict[str, Any]]) -> dict[str, Any]:
    def all_of(what: str, *statuses: str) -> int:
        return sum(by_status[status][what] for status in statuses if status in by_status)

    completed, failed = all_of("changed", "completed"), all_of("changed", *_FAILED)
    ends = [by_status[status]["last_changed"] for status in _FINISHED if status in by_status]
    return {
        "completed": completed,
        "failed": failed,
        "total": completed + failed,
        "success_rate": round(completed / (completed + failed), 2) if completed + failed else None,
        "pending": all_of("count", "pending"),
        "running": all_of("count", "running"),
        "needs_decision": all_of("count", "needs_decision"),
        "last_finished": max((at for at in ends if at), default=None),
    }


def _idea_of(task: dict[str, Any]) -> str:
    context = task.get("context")
    return str(context.get("idea_id") or "").strip() if isinstance(context, dict) else ""


def _ideas(finished: Iterable[dict[str, Any]], workspace_id: str | None) -> dict[str, Any]:
    completed: dict[str, set[str]] = defaultdict(set)
    failed: dict[str, set[str]] = defaultdict(set)
    for task in finished:
        if idea_id := _idea_of(task):
            (completed if task["status"] == "completed" else failed)[idea_id].add(task["task_type"])

    advancing = [
        {
            "idea_id": idea_id,
            "completed_phases": sorted(phases),
            "failed_phases": sorted(failed.get(idea_id, ())),
            "depth": len(phases),
        }
        for idea_id, phases in completed.items()
    ]
    advancing.sort(key=lambda idea: idea["depth"], reverse=True)
    stuck = [
        {"idea_id": idea_id, "failed_phases": sorted(phases)}
        for idea_id, phases in failed.items()
        if idea_id not in completed
    ]
    full_cycle = [{"idea_id": idea_id} for idea_id, phases in completed.items() if phases >= set(_PHASES)]

    portfolio = {
        idea.id
        for idea in idea_service.ideas_snapshot()
        if (not workspace_id or idea.workspace_id == workspace_id) and not idea_service.is_internal_idea_id(idea.id)
    }
    with_spec = {spec.idea_id for spec in spec_registry_service.list_specs(limit=1000)}
    return {
        "total_in_portfolio": len(portfolio),
        "without_spec": len(portfolio - with_spec),
        "with_activity": len(completed) + len(stuck),
        "advancing_count": len(advancing),
        "stuck_count": len(stuck),
        "full_cycle_count": len(full_cycle),
        "advancing": advancing[:_IDEAS_NAMED],
        "stuck": stuck[:_IDEAS_NAMED],
        "full_cycle": full_cycle[:_IDEAS_NAMED],
    }


def _decision(task: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    idea_id = _idea_of(task)
    context = task.get("context") if isinstance(task.get("context"), dict) else {}
    analysis = context.get("failure_analysis")
    analysis = analysis if isinstance(analysis, dict) else {}
    prompt = " ".join(str(task.get("decision_prompt") or "").split())
    changed_at = task.get("updated_at")
    return {
        "task_id": task["id"],
        "task_type": str(getattr(task["task_type"], "value", task["task_type"])),
        "idea_id": idea_id,
        "idea_name": names.get(idea_id, idea_id),
        "failure_type": analysis.get("failure_type", "unknown"),
        "reason": analysis.get("reason") or prompt[:100],
        "decision_prompt": prompt if len(prompt) <= _PROMPT_CHARS else f"{prompt[: _PROMPT_CHARS - 1].rstrip()}…",
        "updated_at": changed_at.isoformat() if isinstance(changed_at, datetime) else changed_at,
    }


def _bottleneck(phases: dict[str, dict[str, Any]], ideas: dict[str, Any], window_days: int) -> dict[str, Any]:
    """The first of these that is so; the one before keeps those after it from mattering."""
    waiting, running, undecided, finished = (
        sum(phase[what] for phase in phases.values()) for what in ("pending", "running", "needs_decision", "total")
    )
    if waiting and not running and not finished:
        return {
            "type": "stalled",
            "phase": None,
            "reason": f"{waiting} tasks are waiting, none is running, and none has finished in the last {window_days} days.",
            "recommendation": "Start a worker that takes tasks: python scripts/local_runner.py --loop",
        }
    if undecided > waiting + running + finished:
        return {
            "type": "decisions_waiting",
            "phase": None,
            "reason": f"{undecided} tasks are paused until someone decides how they go on.",
            "recommendation": "Decide the latest ones first: GET /api/agent/tasks?status=needs_decision",
        }
    rated = [(p["success_rate"], name) for name, p in phases.items() if p["total"] >= _RATE_FROM]
    rate, phase = min(rated, default=(1.0, ""))
    if rate < _LOW_RATE:
        return {
            "type": "phase_failing",
            "phase": phase,
            "reason": f"Only {rate:.0%} of the {phase} tasks of the last {window_days} days succeeded.",
            "recommendation": f"Look at what the latest failed {phase} tasks have in common before starting more of them.",
        }
    if ideas["without_spec"] > ideas["total_in_portfolio"] * _MOST:
        return {
            "type": "spec_starvation",
            "phase": "spec",
            "reason": f"{ideas['without_spec']} of {ideas['total_in_portfolio']} ideas have no spec in the registry.",
            "recommendation": "Create spec tasks for the ideas with the highest return: POST /api/inventory/gaps/bootstrap-specs?max_tasks=20",
        }
    return {"type": None, "phase": None, "reason": None, "recommendation": None}
