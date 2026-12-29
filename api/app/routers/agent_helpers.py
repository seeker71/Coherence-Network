"""Shared helpers for agent router and sub-routers. No routes."""

import re
from typing import Any

from fastapi import HTTPException

from app.models.agent import AgentTaskUpdate, TaskStatus
from app.services import agent_service

def task_status_value(task: dict[str, Any] | None) -> str:
    if not isinstance(task, dict):
        return ""
    task_status = task.get("status")
    return task_status.value if isinstance(task_status, TaskStatus) else str(task_status or "").strip().lower()


def task_status(task: dict[str, Any]) -> TaskStatus | None:
    raw = task.get("status")
    if isinstance(raw, TaskStatus):
        return raw
    if raw is None:
        return None
    try:
        return TaskStatus(str(raw))
    except ValueError:
        return None


def task_to_item(task: dict) -> dict:
    """Convert stored task to list item (no command/output).

    IMPORTANT: context MUST be included — it carries idea_id which is
    required for task-to-idea linkage. Without it, list_tasks_for_idea()
    returns empty results and ideas get falsely marked as validated.
    """
    ctx = task.get("context") if isinstance(task.get("context"), dict) else {}
    return {
        "id": task["id"],
        "direction": task["direction"],
        "task_type": task["task_type"],
        "status": task["status"],
        "model": task["model"],
        "context": ctx or None,
        "progress_pct": task.get("progress_pct"),
        "current_step": task.get("current_step"),
        "decision_prompt": task.get("decision_prompt"),
        "decision": task.get("decision"),
        "error_summary": task.get("error_summary"),    # DG-015 fix
        "error_category": task.get("error_category"),  # DG-015 fix
        "output_summary": task.get("output_summary"),
        "target_state": ctx.get("target_state"),
        "success_evidence": ctx.get("success_evidence"),
        "abort_evidence": ctx.get("abort_evidence"),
        "observation_window_sec": ctx.get("observation_window_sec"),
        "claimed_by": task.get("claimed_by"),
        "claimed_at": task.get("claimed_at"),
        "created_at": task["created_at"],
        "updated_at": task.get("updated_at"),
    }


ROW_DIRECTION_CHARS = 280


def task_idea_id(task: dict) -> str:
    ctx = task.get("context")
    return str(ctx.get("idea_id") or "").strip() if isinstance(ctx, dict) else ""


def task_to_row(task: dict, idea_names: dict[str, str]) -> dict:
    """Convert stored task to a row of a list view."""
    ctx = task.get("context") if isinstance(task.get("context"), dict) else {}
    idea_id = task_idea_id(task)
    words = " ".join(str(task["direction"]).split())
    if len(words) > ROW_DIRECTION_CHARS:
        words = words[: ROW_DIRECTION_CHARS - 1].rstrip() + "…"
    return {
        "id": task["id"],
        "direction": words,
        "task_type": task["task_type"],
        "status": task["status"],
        "idea_id": idea_id or None,
        "idea_name": str(ctx.get("idea_name") or "").strip() or idea_names.get(idea_id),
        "current_step": task.get("current_step"),
        "claimed_by": task.get("claimed_by"),
        "created_at": task["created_at"],
        "updated_at": task.get("updated_at"),
    }


def task_to_full(task: dict) -> dict:
    """Convert stored task to full response."""
    ctx = task.get("context") if isinstance(task.get("context"), dict) else {}
    return {
        "id": task["id"],
        "direction": task["direction"],
        "task_type": task["task_type"],
        "status": task["status"],
        "model": task["model"],
        "command": task["command"],
        "output": task.get("output"),
        "output_summary": task.get("output_summary"),
        "context": task.get("context"),
        "progress_pct": task.get("progress_pct"),
        "current_step": task.get("current_step"),
        "decision_prompt": task.get("decision_prompt"),
        "decision": task.get("decision"),
        "error_summary": task.get("error_summary"),    # DG-015 fix
        "error_category": task.get("error_category"),  # DG-015 fix
        "target_state": ctx.get("target_state"),
        "success_evidence": ctx.get("success_evidence"),
        "abort_evidence": ctx.get("abort_evidence"),
        "observation_window_sec": ctx.get("observation_window_sec"),
        "claimed_by": task.get("claimed_by"),
        "claimed_at": task.get("claimed_at"),
        "created_at": task["created_at"],
        "updated_at": task.get("updated_at"),
    }


def task_update_has_fields(data: AgentTaskUpdate) -> bool:
    keys = (
        "status",
        "output",
        "progress_pct",
        "current_step",
        "decision_prompt",
        "decision",
        "context",
        "worker_id",
        "error_category",    # DG-015 fix
        "error_summary",     # DG-015 fix
        "target_state",
        "success_evidence",
        "abort_evidence",
        "observation_window_sec",
    )
    return any(getattr(data, key) is not None for key in keys)


def target_state_context_patch(data: AgentTaskUpdate) -> dict:
    context_patch = dict(data.context) if isinstance(data.context, dict) else {}
    if data.target_state is not None:
        context_patch["target_state"] = data.target_state
    if data.success_evidence is not None:
        context_patch["success_evidence"] = data.success_evidence
    if data.abort_evidence is not None:
        context_patch["abort_evidence"] = data.abort_evidence
    if data.observation_window_sec is not None:
        context_patch["observation_window_sec"] = data.observation_window_sec
    return context_patch
