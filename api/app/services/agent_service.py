"""Agent orchestration: routing and task tracking (facade).

Public API and store re-exports for backward compatibility.
Implementation lives in agent_service_*.py modules.
"""

from typing import Any

from app.models.agent import TaskType
from app.services import agent_routing_service as routing_service
from app.services.agent_invitation import build_agent_invitation

# Re-export routing for tests and consumers
ROUTING = routing_service.ROUTING

# Store state (tests touch these)
from app.services.agent_service_store import (
    ACTIVE_TASK_STATUSES,
    TaskClaimConflictError,
    _store,
    _store_loaded,
    _store_loaded_at_monotonic,
    _store_loaded_includes_output,
    _store_loaded_path,
    _store_loaded_test_context,
    clear_store,
    _now,
)

# Executor / integration
from app.services.agent_service_executor import AGENT_BY_TASK_TYPE, GUARD_AGENTS_BY_TASK_TYPE

# CRUD
from app.services.agent_service_crud import create_task, get_task, update_task

# List / counts
from app.services.agent_service_list import (
    get_attention_tasks,
    get_phase_counts,
    get_review_summary,
    get_task_count,
    list_changed_since,
    task_idea_ids,
    list_tasks,
    list_tasks_for_idea,
)

# Completion / idea_id
from app.services.agent_service_completion_tracking import resolve_runtime_idea_id_for_task

# Active task
from app.services.agent_service_active_task import active_tasks_by_fingerprint, find_active_task_by_fingerprint

# Pipeline status
from app.services.agent_service_pipeline_status import get_pipeline_status


def get_agent_invitation() -> dict[str, Any]:
    """Return the shared invitation for AI agents entering the network."""
    return build_agent_invitation(_now().isoformat())

def get_usage_summary() -> dict[str, Any]:
    """Per-model usage derived from tasks (for /usage and API)."""
    from app.services.agent_service_usage_visibility import get_usage_summary as _get_usage_summary
    return _get_usage_summary()


def get_visibility_summary() -> dict[str, Any]:
    """Combined pipeline + usage visibility with remaining tracking gap."""
    from app.services.agent_service_usage_visibility import get_visibility_summary as _get_visibility_summary
    return _get_visibility_summary()
