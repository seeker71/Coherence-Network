"""Executor normalization, availability, and scope-based defaults. Canonical list from config only; no aliasing."""

from __future__ import annotations

import re

from app.config_loader import get_str
from app.services.agent_routing.executor_routing_loader import get_executors as _loader_executors


def _canonical_executors() -> tuple[str, ...]:
    executors = _loader_executors()
    if executors:
        return executors
    raw = get_str("agent_executor", "executors")
    if not raw:
        return ()
    return tuple(s.strip().lower() for s in raw.split(",") if s.strip())


_CANONICAL_EXECUTOR_VALUES = _canonical_executors()
EXECUTOR_VALUES = _CANONICAL_EXECUTOR_VALUES

def normalize_executor(value: str | None, default: str = "claude") -> str:
    candidate = (value or "").strip().lower()
    if candidate in _CANONICAL_EXECUTOR_VALUES:
        return candidate
    return default


def executor_binary_name(executor: str) -> str:
    normalized = normalize_executor(executor, default=executor.strip().lower())
    if normalized == "cursor":
        return "agent"
    if normalized == "codex":
        configured = get_str("agent_executor", "codex_executable")
        if configured and str(configured).strip():
            return str(configured).strip()
        return "codex"
    if normalized == "gemini":
        configured = get_str("agent_executor", "gemini_executable")
        if configured and str(configured).strip():
            return str(configured).strip()
        return "gemini"
    if normalized == "openrouter":
        return "server-executor"
    return "claude"
