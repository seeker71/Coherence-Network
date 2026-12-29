"""API configuration loader — single source of truth.

Configuration precedence (deep-merged at load time):
  1. hard-coded defaults from `_default_config()`
  2. api/config/api.json              (checked-in dev defaults)
  3. ~/.coherence-network/config.json (deployment overlay)

No environment variables are read for application config. Production
containers mount `/root/.coherence-network/config.json` as a read-only
volume and put their real database URL, API keys, and environment
string there. Env vars are static at container start, fragmented across
compose + .env + shell, and opaque to the running body; config files
are versioned, deep-merged, discoverable on disk, and can be reloaded
with `reload_config()` without a rebuild. Prefer the config file.

Usage:
    from app.config_loader import api_config, database_url
    db_url = api_config("database", "url")
    api_key = api_config("auth", "api_key")
    db = database_url("agent_tasks")  # falls back to main DB
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_CONFIG: dict[str, Any] = {}
_LOADED = False


def _default_agent_config() -> dict[str, Any]:
    return {
        "agent_tasks": {
            "persist": True,
            "use_db": True,
            "path": None,
            "db_reload_ttl_seconds": 1800,
            "task_output_max_chars": 4000,
            "runtime_fallback_mode": "disabled",
            "runtime_fallback_limit": 100,
            "runtime_fallback_in_tests": False,
            "task_log_dir": "data/task_logs",
        },
        "agent_executor": {
            "default": "federation",
            "executors": [],
            "execute_token": None,
            "execute_token_allow_unauth": False,
            "escalate_failure_threshold": 1,
            "escalate_retry_threshold": 2,
        },
        "agent_providers": {
            "api_base_url": "https://api.coherencycoin.com",
            "web_ui_base_url": "https://coherencycoin.com",
        },
    }


def _default_runtime_config() -> dict[str, Any]:
    return {
        "automation_usage": {
            "endpoint_cache_max_workers": 4,
            "snapshots_path": None,
            "use_db": True,
            "purge_imported_files": True,
            "max_snapshots": 800,
        },
        "metrics": {
            "file_path": None,
            "use_db": None,
            "purge_legacy_file": True,
            "max_rows": 50000,
        },
        "pipeline": {
            "orphan_running_seconds": 1800,
            "stale_running_seconds": 1800,
            "monitor_max_age_seconds": 900,
            "status_report_max_age_seconds": 900,
            "pending_actionable_window_seconds": 86400,
        },
        "inventory": {
            "cache_ttl_seconds": 30.0,
            "timing_log_ms": 750.0,
            "timing_enabled": False,
            "project_root": None,
            "tracking_repository": None,
            "tracking_repository_ref": None,
        },
        "ideas": {
            "internal_idea_id_prefixes": None,
            "internal_idea_id_exact": None,
            "internal_idea_interface_tags": None,
            "sync_enable_domain_discovery": None,
            "sync_runtime_window_seconds": 86400,
            "sync_runtime_event_limit": 2000,
            "sync_contribution_limit": 3000,
        },
        "runtime": {
            "events_path": None,
            "idea_map_path": None,
            "agent_tasks_path": None,
            "endpoint_cache_ttl_seconds": 120.0,
            "endpoint_cache_max_workers": 4,
            "telemetry_enabled": True,
            "aggregate_noisy_routes": True,
            "aggregate_bucket_seconds": 60.0,
        },
        "friction": {
            "events_path": None,
            "use_db": None,
            "purge_imported_files": "1",
        },
        # TTL cache (app.core.ttl_cache)
        "cache": {"disabled": False},
        "monitor": {"issues_path": None},
        "github_actions": {"health_path": None},
    }


def _default_release_config() -> dict[str, Any]:
    return {
        "route_registry": {"canonical_routes_path": None},
        "commit_evidence": {"directory": None},
        "release_gates": {
            "branch_head_sha_timeout_seconds": 6.0,
            "branch_head_sha_cache_ttl_seconds": 45.0,
        },
        "deploy_logs_url": None,
        "deployed_sha": None,
        "github_token": None,
    }


def _default_ui_config() -> dict[str, Any]:
    return {
        "web": {
            "api_base_url": "https://api.coherencycoin.com",
            "local_api_base_url": "http://localhost:8000",
            "deployed_sha": None,
            "updated_at": None,
        },
        "live_updates": {
            "poll_ms": 120000,
            "router_refresh_every_ticks": 8,
            "global": False,
            "active_route_prefixes": ["/tasks", "/remote-ops", "/api-health", "/gates"],
            "router_refresh_skip_prefixes": ["/automation"],
        },
        "runtime_beacon": {
            "sample_rate": 0.2,
            "upstream_timeout_ms": 5000,
            "failure_threshold": 3,
            "cooldown_ms": 30000,
        },
        "health_proxy": {
            "failure_threshold": 2,
            "cooldown_ms": 30000,
        },
        "cli": {
            "provider": "cli",
            "active_task_id": None,
        },
    }


def _default_config() -> dict[str, Any]:
    config = {
        "api": {
            "slow_request_ms": 1500.0,
            "testing": False,
            "log_all_requests": False,
        },
        "database": {"url": "sqlite:///data/coherence.db"},
        "database_overrides": {},
        "auth": {"api_key": "dev-key", "admin_key": "dev-admin"},
        "cors": {
            "allowed_origins": [
                "https://coherencycoin.com",
                "https://www.coherencycoin.com",
                "http://localhost:3000",
                "http://localhost:3001",
            ]
        },
        "translator": {
            "backend": "libretranslate",
            "libretranslate_url": "http://libretranslate:5000",
            "libretranslate_key": None,
            "anthropic_api_key": None,
            "anthropic_api_url": "https://api.anthropic.com/v1/messages",
            "anthropic_model": "claude-haiku-4-5-20251001",
            "timeout_seconds": 120,
        },
        "news": {
            "sources_path": "config/news-sources.json",
            "cache_ttl_seconds": 900,
            "fetch_timeout_seconds": 15.0,
            "user_agent": "CoherenceNetwork/1.0",
        },
        "storage": {
            "graph_store_path": None,
            "idea_portfolio_path": None,
            "value_lineage_path": None,
        },
        "server": {
            "environment": "development",
            "enable_hsts": False,
            "startup_cache_warm_enabled": False,
            "forwarded_allow_ips": ["127.0.0.1", "172.16.0.0/12"],
        },
        "data_retention": {
            "backup_dir": "data/retention-backups",
        },
        "contributor_hygiene": {
            "test_email_domains": None,
            "plus_alias_domains": None,
            "email_alias_map": None,
        },
        "governance": {"min_approvals": 1},
        "federation": {
            "stats_window_days": 7,
            "bridge_token": None,
            "form_graph_store_path": "~/.coherence-network/federation-graph",
        },
        "github": {"token": None, "api_token": None},
    }
    for section_defaults in (
        _default_agent_config(),
        _default_runtime_config(),
        _default_release_config(),
        _default_ui_config(),
    ):
        config.update(section_defaults)
    return config


def merge_config(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if str(key).startswith("_"):
            continue
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = merge_config(existing, value)
        else:
            merged[key] = value
    return merged


def _repo_config_path() -> Path:
    app_dir = Path(__file__).resolve().parent
    api_dir = app_dir.parent
    return api_dir / "config" / "api.json"


def _user_config_path() -> Path:
    return Path.home() / ".coherence-network" / "config.json"


def _find_config_paths() -> list[Path]:
    return [_repo_config_path(), _user_config_path()]


def load_user_config() -> dict[str, Any]:
    path = _user_config_path()
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
        return payload if isinstance(payload, dict) else {}
    except Exception as exc:
        log.warning("Failed to load user config %s: %s", path, exc)
        return {}


def _load() -> dict[str, Any]:
    global _CONFIG, _LOADED
    if _LOADED:
        return _CONFIG

    defaults = _default_config()

    loaded_any = False
    for config_path in _find_config_paths():
        if not config_path.exists():
            continue
        try:
            with open(config_path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                defaults = merge_config(defaults, loaded)
            loaded_any = True
            log.info("API config loaded from %s", config_path)
        except Exception as e:
            log.warning("Failed to load %s: %s. Continuing with lower-precedence defaults.", config_path, e)

    if not loaded_any:
        log.info("No config file found in %s — using defaults", _find_config_paths())

    _CONFIG = defaults

    _LOADED = True
    return _CONFIG


def api_config(section: str, key: str, default: Any = None) -> Any:
    config = _load()
    return config.get(section, {}).get(key, default)


def full_config() -> dict[str, Any]:
    return _load()


def database_url(service: str | None = None) -> str:
    """Resolve the database URL for a domain, or the global default.

    Precedence:
      1. Per-service config override  (config.database_overrides.<service>)
      2. Global config                (config.database.url)
      3. Fallback                     (sqlite:///data/coherence.db)

    Production containers set `database.url` in the mounted overlay
    `/root/.coherence-network/config.json`. Dev uses the sqlite fallback
    (or overrides in their own user config).
    """
    config = _load()
    if service:
        override = config.get("database_overrides", {}).get(service)
        if override:
            return str(override)
    return str(config.get("database", {}).get("url", "sqlite:///data/coherence.db"))


def server_environment() -> str:
    """Resolve the server environment name.

    Reads `config.server.environment`, falling back to `"development"`.
    Production containers set this in the mounted config overlay.
    Callers that need a boolean use
    `app.services.config_service.is_production()`, which delegates here.
    """
    config = _load()
    return str(config.get("server", {}).get("environment", "development"))


def auth_api_key() -> str:
    """Resolve the shared API key used by `require_api_key`.

    Reads `config.auth.api_key`, falling back to `"dev-key"`. Production
    containers set the real key in the mounted config overlay.
    """
    config = _load()
    return str(config.get("auth", {}).get("api_key", "dev-key"))


def auth_admin_key() -> str:
    """Resolve the admin key used for destructive operations.

    Reads `config.auth.admin_key`, falling back to `"dev-admin"`.
    """
    config = _load()
    return str(config.get("auth", {}).get("admin_key", "dev-admin"))


def get_float(section: str, key: str, default: float = 0.0) -> float:
    """Read a float config value."""
    val = api_config(section, key, default)
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def get_int(section: str, key: str, default: int = 0) -> int:
    """Read an int config value."""
    val = api_config(section, key, default)
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def get_bool(section: str, key: str, default: bool = False) -> bool:
    """Read a bool config value."""
    val = api_config(section, key, default)
    if isinstance(val, bool):
        return val
    return str(val).lower().strip() in ("true", "1", "yes", "on")


def get_str(section: str, key: str, default: str = "") -> str:
    """Read a string config value."""
    val = api_config(section, key, default)
    return str(val) if val is not None else default


def get_list(section: str, key: str, default: list | None = None) -> list:
    """Read a list config value."""
    val = api_config(section, key, default or [])
    return val if isinstance(val, list) else default or []


def reload_config() -> None:
    global _LOADED
    _LOADED = False
    _load()


def set_config_value(section: str, key: str, value: Any) -> None:
    """Override one loaded config value without leaving the JSON config path."""
    config = _load()
    section_config = config.setdefault(section, {})
    if not isinstance(section_config, dict):
        section_config = {}
        config[section] = section_config
    section_config[key] = value
