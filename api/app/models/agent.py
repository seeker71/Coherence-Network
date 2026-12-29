"""Agent orchestration models."""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class TaskType(str, Enum):
    SPEC = "spec"
    TEST = "test"
    IMPL = "impl"
    REVIEW = "review"
    HEAL = "heal"
    CODE_REVIEW = "code-review"
    MERGE = "merge"
    DEPLOY = "deploy"
    VERIFY = "verify"
    REFLECT = "reflect"


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    NEEDS_DECISION = "needs_decision"


class AgentTaskCreate(BaseModel):
    """Request body for creating a task. direction: strip leading/trailing whitespace before length check (spec 010)."""

    direction: str = Field(..., min_length=1, max_length=5000)
    task_type: TaskType
    context: Optional[Dict[str, Any]] = None
    target_state: Optional[str] = Field(default=None, min_length=1, max_length=600)
    success_evidence: Optional[List[str]] = None
    abort_evidence: Optional[List[str]] = None
    observation_window_sec: Optional[int] = Field(default=None, ge=1, le=604800)

    @field_validator("task_type", mode="before")
    @classmethod
    def task_type_must_be_enum(cls, v: object) -> TaskType:
        """Reject invalid task_type so POST returns 422 with detail array (spec 037, 009)."""
        if isinstance(v, TaskType):
            return v
        if isinstance(v, str) and v in (e.value for e in TaskType):
            return TaskType(v)
        raise ValueError(
            f"task_type must be one of {[e.value for e in TaskType]}; got {v!r}"
        )

    @field_validator("direction", mode="before")
    @classmethod
    def direction_strip(cls, v: object) -> object:
        """Strip leading/trailing whitespace before length validation; whitespace-only becomes empty → 422 (spec 010)."""
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("target_state", mode="before")
    @classmethod
    def target_state_strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("success_evidence", "abort_evidence", mode="before")
    @classmethod
    def normalize_evidence_list(cls, v: object) -> object:
        if v is None:
            return None
        if isinstance(v, str):
            cleaned = v.strip()
            return [cleaned] if cleaned else []
        if not isinstance(v, list):
            raise ValueError("evidence fields must be a list of strings")
        out: list[str] = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError("evidence fields must contain strings only")
            cleaned = item.strip()
            if cleaned:
                out.append(cleaned)
        return out


class AgentTaskUpsertActive(BaseModel):
    """Request body for upserting an externally running task session."""

    session_key: str = Field(..., min_length=1, max_length=200)
    direction: str = Field(..., min_length=1, max_length=5000)
    task_type: TaskType = TaskType.IMPL
    worker_id: Optional[str] = Field(default=None, min_length=1, max_length=200)
    context: Optional[Dict[str, Any]] = None

    @field_validator("session_key", mode="before")
    @classmethod
    def session_key_strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("direction", mode="before")
    @classmethod
    def direction_strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v


class AgentTaskUpdate(BaseModel):
    """Request body for updating task status. Supports progress and decision fields (spec 003)."""

    status: Optional[TaskStatus] = None
    output: Optional[str] = None
    progress_pct: Optional[int] = Field(None, ge=0, le=100)
    current_step: Optional[str] = None
    decision_prompt: Optional[str] = None
    decision: Optional[str] = None  # user reply; when present and status is needs_decision, set status→running
    context: Optional[Dict[str, Any]] = None
    error_summary: Optional[str] = Field(default=None, max_length=500)
    error_category: Optional[str] = None
    worker_id: Optional[str] = Field(default=None, min_length=1, max_length=200)
    target_state: Optional[str] = Field(default=None, min_length=1, max_length=600)
    success_evidence: Optional[List[str]] = None
    abort_evidence: Optional[List[str]] = None
    observation_window_sec: Optional[int] = Field(default=None, ge=1, le=604800)

    @field_validator("progress_pct", mode="before")
    @classmethod
    def progress_pct_int_only(cls, v: object) -> Optional[int]:
        """Reject string or other non-int (spec 002: PATCH invalid progress_pct type → 422)."""
        if v is None:
            return None
        if not isinstance(v, int):
            raise ValueError("progress_pct must be an integer")
        return v

    @field_validator("target_state", mode="before")
    @classmethod
    def update_target_state_strip(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("success_evidence", "abort_evidence", mode="before")
    @classmethod
    def update_normalize_evidence_list(cls, v: object) -> object:
        if v is None:
            return None
        if isinstance(v, str):
            cleaned = v.strip()
            return [cleaned] if cleaned else []
        if not isinstance(v, list):
            raise ValueError("evidence fields must be a list of strings")
        out: list[str] = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError("evidence fields must contain strings only")
            cleaned = item.strip()
            if cleaned:
                out.append(cleaned)
        return out


class AgentTask(BaseModel):
    """Agent task as returned by the API."""

    id: str
    direction: str
    task_type: TaskType
    status: TaskStatus
    model: str
    command: str
    output: Optional[str] = None
    context: Optional[Dict[str, Any]] = None
    error_summary: Optional[str] = None
    error_category: Optional[str] = None
    progress_pct: Optional[int] = None
    current_step: Optional[str] = None
    decision_prompt: Optional[str] = None
    decision: Optional[str] = None
    target_state: Optional[str] = None
    success_evidence: Optional[List[str]] = None
    abort_evidence: Optional[List[str]] = None
    observation_window_sec: Optional[int] = None
    claimed_by: Optional[str] = None
    claimed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class AgentTaskListItem(BaseModel):
    """Task in list response (no command/output)."""

    id: str
    direction: str
    task_type: TaskType
    status: TaskStatus
    model: str
    context: Optional[Dict[str, Any]] = None
    error_summary: Optional[str] = None
    error_category: Optional[str] = None
    progress_pct: Optional[int] = None
    current_step: Optional[str] = None
    decision_prompt: Optional[str] = None
    decision: Optional[str] = None
    target_state: Optional[str] = None
    success_evidence: Optional[List[str]] = None
    abort_evidence: Optional[List[str]] = None
    observation_window_sec: Optional[int] = None
    claimed_by: Optional[str] = None
    claimed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class ControlPlaneSource(BaseModel):
    """Normalized origin for tracker/API/backlog work."""

    kind: str
    external_id: Optional[str] = None
    url: Optional[str] = None


class ControlPlaneWorkspace(BaseModel):
    """Deterministic workspace identity for a control-plane task."""

    branch: Optional[str] = None
    path: Optional[str] = None
    key: Optional[str] = None


class ControlPlaneExecution(BaseModel):
    """Execution state independent of a specific runner implementation."""

    executor: Optional[str] = None
    model: Optional[str] = None
    claimed_by: Optional[str] = None
    claimed_at: Optional[datetime] = None
    attempts: int = 0
    max_attempts: int = 1
    next_retry_at: Optional[datetime] = None


class ControlPlaneFollowthroughBlocker(BaseModel):
    """A blocker that prevents orchestration from moving cleanly to new work."""

    kind: str
    url: Optional[str] = None
    command: Optional[str] = None
    owner: Optional[str] = None
    reason: Optional[str] = None


class ControlPlaneProof(BaseModel):
    """Proof state attached to task execution."""

    local_validation: str = "pending"
    evidence_file: Optional[str] = None
    pr_url: Optional[str] = None
    ci_status: str = "pending"
    deploy_status: str = "not_required"
    followthrough_status: str = "clear"
    followthrough_blockers: List[ControlPlaneFollowthroughBlocker] = Field(default_factory=list)


class ControlPlaneTask(BaseModel):
    """Symphony-aligned task shape used by Coherence orchestration."""

    id: str
    source: ControlPlaneSource
    title: str
    description: Optional[str] = None
    state: str
    priority: Optional[int] = None
    labels: List[str] = Field(default_factory=list)
    blocked_by: List[str] = Field(default_factory=list)
    task_type: str
    files_allowed: List[str] = Field(default_factory=list)
    done_when: List[str] = Field(default_factory=list)
    commands: List[str] = Field(default_factory=list)
    constraints: List[str] = Field(default_factory=list)
    workspace: ControlPlaneWorkspace = Field(default_factory=ControlPlaneWorkspace)
    execution: ControlPlaneExecution = Field(default_factory=ControlPlaneExecution)
    proof: ControlPlaneProof = Field(default_factory=ControlPlaneProof)


class AgentTaskRow(BaseModel):
    """A task as a list shows it: its first words and its idea, without the context."""

    id: str
    direction: str
    task_type: TaskType
    status: TaskStatus
    idea_id: Optional[str] = None
    idea_name: Optional[str] = None
    current_step: Optional[str] = None
    claimed_by: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class AgentTaskRows(BaseModel):
    """Rows with the total. mark is the live mark of tasks from before the rows were read."""

    tasks: List[AgentTaskRow]
    total: int
    mark: Optional[str] = None


class AgentTaskList(BaseModel):
    """List of tasks with total. meta reports fallbacks (e.g. runtime_fallback_backfill_count) for validation."""

    tasks: List[AgentTaskListItem]
    total: int
    meta: Optional[dict] = None


class RouteResponse(BaseModel):
    """Response from route-only endpoint."""

    task_type: str
    model: str
    command_template: str
    tier: str
    executor: Optional[str] = None  # canonical: claude, cursor, codex, gemini, openrouter
    provider: Optional[str] = None
    billing_provider: Optional[str] = None
    is_paid_provider: Optional[bool] = None


class TaskExecutionProvider(BaseModel):
    """Task execution provider available for agent tasks."""

    id: str


class TaskExecutionProviderList(BaseModel):
    """Available task execution providers."""

    providers: List[TaskExecutionProvider]


class NormalizedResponseCall(BaseModel):
    """Provider-agnostic Open Responses-compatible task call envelope."""

    task_id: str
    executor: str
    provider: str
    model: str
    request_schema: str = "open_responses_v1"
    input: List[Dict[str, Any]]


class AgentRunStateClaim(BaseModel):
    task_id: str = Field(..., min_length=1, max_length=200)
    run_id: str = Field(..., min_length=1, max_length=200)
    worker_id: str = Field(..., min_length=1, max_length=200)
    lease_seconds: int = Field(default=120, ge=15, le=3600)
    attempt: int = Field(default=1, ge=1, le=100000)
    branch: Optional[str] = Field(default=None, max_length=300)
    repo_path: Optional[str] = Field(default=None, max_length=2000)
    metadata: Optional[Dict[str, Any]] = None


class AgentRunStateUpdate(BaseModel):
    task_id: str = Field(..., min_length=1, max_length=200)
    run_id: str = Field(..., min_length=1, max_length=200)
    worker_id: str = Field(..., min_length=1, max_length=200)
    patch: Dict[str, Any] = Field(default_factory=dict)
    lease_seconds: Optional[int] = Field(default=None, ge=15, le=3600)
    require_owner: bool = True


class AgentRunStateHeartbeat(BaseModel):
    task_id: str = Field(..., min_length=1, max_length=200)
    run_id: str = Field(..., min_length=1, max_length=200)
    worker_id: str = Field(..., min_length=1, max_length=200)
    lease_seconds: int = Field(default=120, ge=15, le=3600)


class AgentRunStateSnapshot(BaseModel):
    claimed: bool
    task_id: str
    run_id: Optional[str] = None
    worker_id: Optional[str] = None
    status: Optional[str] = None
    attempt: Optional[int] = None
    branch: Optional[str] = None
    repo_path: Optional[str] = None
    head_sha: Optional[str] = None
    checkpoint_sha: Optional[str] = None
    failure_class: Optional[str] = None
    next_action: Optional[str] = None
    lease_expires_at: Optional[str] = None
    last_heartbeat_at: Optional[str] = None
    updated_at: Optional[str] = None
    detail: Optional[str] = None


class AgentRunnerHeartbeat(BaseModel):
    runner_id: str = Field(..., min_length=1, max_length=200)
    status: str = Field(default="idle", min_length=1, max_length=50)
    lease_seconds: int = Field(default=90, ge=10, le=3600)
    host: Optional[str] = Field(default=None, max_length=200)
    pid: Optional[int] = Field(default=None, ge=1, le=2_147_483_647)
    version: Optional[str] = Field(default=None, max_length=200)
    active_task_id: Optional[str] = Field(default=None, max_length=200)
    active_run_id: Optional[str] = Field(default=None, max_length=200)
    last_error: Optional[str] = Field(default=None, max_length=2000)
    capabilities: Optional[Dict[str, Any]] = None
    metadata: Optional[Dict[str, Any]] = None


class AgentRunnerSnapshot(BaseModel):
    runner_id: str
    status: str
    online: bool
    host: Optional[str] = None
    pid: Optional[int] = None
    version: Optional[str] = None
    active_task_id: Optional[str] = None
    active_run_id: Optional[str] = None
    last_error: Optional[str] = None
    lease_expires_at: Optional[str] = None
    last_seen_at: Optional[str] = None
    updated_at: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class AgentRunnerList(BaseModel):
    runners: List[AgentRunnerSnapshot]
    total: int
