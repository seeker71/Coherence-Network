"""Deterministic agent routing and provider classification (reusable submodules)."""

from app.services.agent_routing.command_templates import (
    claude_command_template,
    codex_command_template,
    cursor_command_template,
    gemini_command_template,
    openrouter_command_template,
    resolve_codex_default_model,
)
from app.services.agent_routing.executor_config import EXECUTOR_VALUES, executor_binary_name, normalize_executor
from app.services.agent_routing.model_config import (
    enforce_openrouter_free_model,
    normalize_model_name,
)
from app.services.agent_routing.provider_classification import (
    classify_provider,
    is_paid_model,
)
from app.services.agent_routing.routing_config import (
    CLAUDE_CODE_MODEL_BY_TYPE,
    CURSOR_MODEL_BY_TYPE,
    GEMINI_MODEL_BY_TYPE,
    OPENCLAW_MODEL_BY_TYPE,
    ROUTING,
)

__all__ = [
    "ROUTING",
    "CURSOR_MODEL_BY_TYPE",
    "OPENCLAW_MODEL_BY_TYPE",
    "GEMINI_MODEL_BY_TYPE",
    "CLAUDE_CODE_MODEL_BY_TYPE",
    "EXECUTOR_VALUES",
    "normalize_executor",
    "executor_binary_name",
    "normalize_model_name",
    "enforce_openrouter_free_model",
    "cursor_command_template",
    "codex_command_template",
    "openrouter_command_template",
    "gemini_command_template",
    "claude_command_template",
    "resolve_codex_default_model",
    "classify_provider",
    "is_paid_model",
]
