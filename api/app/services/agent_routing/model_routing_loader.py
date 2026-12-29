"""Load strong/fast tiers, task-type→tier, openrouter model per task type, and fallback chains from config."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from app.models.agent import TaskType

logger = logging.getLogger(__name__)

_CACHE: dict[str, Any] | None = None

_TIER_STRONG = "strong"
_TIER_FAST = "fast"


def _config_path() -> Path:
    env_value = os.environ.get("MODEL_ROUTING_CONFIG_PATH", "").strip()
    if env_value:
        return Path(env_value)
    for base in [
        Path(__file__).resolve().parents[3] / "config" / "model_routing.json",
        Path(__file__).resolve().parents[2] / "config" / "model_routing.json",
    ]:
        if base.exists():
            return base
    return Path(__file__).resolve().parents[2] / "config" / "model_routing.json"


def _load() -> dict[str, Any]:
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    path = _config_path()
    if not path.exists():
        _CACHE = _empty_cache()
        return _CACHE
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        logger.warning("Model routing config load failed", exc_info=True)
        _CACHE = _empty_cache()
        return _CACHE
    if not isinstance(data, dict):
        _CACHE = _empty_cache()
        return _CACHE
    # Support legacy key "routing" for backward compatibility
    openrouter_by_type = data.get("openrouter_models_by_task_type") or data.get("routing") or {}
    tiers = data.get("tiers_by_executor") if isinstance(data.get("tiers_by_executor"), dict) else {}
    task_type_tier = data.get("task_type_tier") if isinstance(data.get("task_type_tier"), dict) else {}
    fallback_chains = data.get("fallback_chains") if isinstance(data.get("fallback_chains"), dict) else {}
    _CACHE = {
        "openrouter_free_model": data.get("openrouter_free_model") or "openrouter/free",
        "auto_execute_default_model": (data.get("auto_execute_default_model") or "").strip() or None,
        "roi_spec_cheap_model": (data.get("roi_spec_cheap_model") or "").strip() or None,
        "default_models_by_executor": data.get("default_models_by_executor") if isinstance(data.get("default_models_by_executor"), dict) else {},
        "openrouter_models_by_task_type": openrouter_by_type if isinstance(openrouter_by_type, dict) else {},
        "tiers_by_executor": tiers,
        "task_type_tier": task_type_tier,
        "fallback_chains": fallback_chains,
    }
    return _CACHE


def _empty_cache() -> dict[str, Any]:
    return {
        "openrouter_free_model": "openrouter/free",
        "auto_execute_default_model": None,
        "roi_spec_cheap_model": None,
        "default_models_by_executor": {},
        "openrouter_models_by_task_type": {},
        "tiers_by_executor": {},
        "task_type_tier": {},
        "fallback_chains": {},
    }


def reset_model_routing_cache() -> None:
    global _CACHE
    _CACHE = None


def get_openrouter_free_model() -> str:
    return str((_load().get("openrouter_free_model") or "openrouter/free")).strip()


def get_model_for_executor(executor: str, kind: str = "default") -> str:
    """kind: 'default' (fast), 'review' (strong), 'strong', or 'fast'. Prefers tiers_by_executor when present."""
    tiers = _load().get("tiers_by_executor") or {}
    exec_tiers = tiers.get(executor) if isinstance(tiers.get(executor), dict) else {}
    if exec_tiers:
        if kind == "review" or kind == _TIER_STRONG:
            out = exec_tiers.get(_TIER_STRONG) or exec_tiers.get("review") or exec_tiers.get("fast") or ""
        else:
            out = exec_tiers.get(_TIER_FAST) or exec_tiers.get("default") or exec_tiers.get("strong") or ""
        if out:
            return str(out).strip()
    by_exec = _load().get("default_models_by_executor") or {}
    exec_models = by_exec.get(executor) if isinstance(by_exec.get(executor), dict) else {}
    return str(exec_models.get(kind) or exec_models.get("default") or "").strip()


def get_task_type_tier(task_type: TaskType) -> str:
    """Resolve task type to tier: 'strong' or 'fast' (from config task_type_tier)."""
    key = task_type.value if hasattr(task_type, "value") else str(task_type)
    tier = (_load().get("task_type_tier") or {}).get(key)
    if tier in (_TIER_STRONG, _TIER_FAST):
        return tier
    # Default: spec/impl/test/review/heal → strong (must produce real output)
    # Only status/heal-check tasks use fast tier
    if key in ("spec", "impl", "test", "review", "heal", "code-review"):
        return _TIER_STRONG
    return _TIER_FAST


def get_model_for_executor_and_task_type(executor: str, task_type: TaskType) -> str:
    """Resolve executor + task type to model id using task_type_tier and tiers_by_executor."""
    if executor == "openrouter":
        return get_openrouter_model_for_task_type(task_type)
    tier = get_task_type_tier(task_type)
    tiers = _load().get("tiers_by_executor") or {}
    exec_tiers = tiers.get(executor) if isinstance(tiers.get(executor), dict) else {}
    model = (exec_tiers or {}).get(tier) or exec_tiers.get("default") or ""
    if model:
        return str(model).strip()
    # Fallback to kind-based: default = impl tier (fast), review = review tier (strong)
    kind = "review" if tier == _TIER_STRONG else "default"
    return get_model_for_executor(executor, kind)


# ── Provider model validation ──────────────────────────────────


# Each provider's model prefix or known model names.
# A provider can ONLY run models from its own catalog.
_PROVIDER_MODEL_PREFIXES: dict[str, list[str]] = {
    "claude": ["claude-"],
    "codex": ["gpt-", "o1-", "o3-", "codex-"],
    "cursor": ["auto", "cursor-"],
    "gemini": ["gemini-"],
    "openrouter": ["openrouter/"],
    # opencode runs Ollama Cloud models; CLI expects "ollama/<model>" refs
    "opencode": ["ollama/"],
    # pi is openclaw's embedded coding agent — also runs Ollama Cloud models
    "pi": ["ollama/"],
}


def validate_model_for_executor(executor: str, model: str) -> bool:
    """Check if a model belongs to the executor's catalog.

    Returns True if the model is valid for this executor, False if it's
    a cross-provider model that this executor cannot run.
    """
    normalized_exec = executor.lower().strip()
    normalized_model = model.lower().strip()
    if not normalized_model:
        return True  # Empty model = use provider default

    prefixes = _PROVIDER_MODEL_PREFIXES.get(normalized_exec)
    if prefixes is None:
        return True  # Unknown executor — allow anything

    return any(normalized_model.startswith(prefix) for prefix in prefixes)


def get_openrouter_model_for_task_type(task_type: TaskType) -> str:
    """Model to use when executor is openrouter. Only this executor uses this table."""
    key = task_type.value if hasattr(task_type, "value") else str(task_type)
    by_type = _load().get("openrouter_models_by_task_type") or {}
    return str(by_type.get(key) or "openrouter/free").strip()


# ── Measurement recording & data-driven suggestion ─────────────────
