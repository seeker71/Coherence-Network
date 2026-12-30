"""Pytest configuration and fixtures.

Prefer the real ``pytest-asyncio`` plugin when installed (CI/dev standard).
Fall back to a tiny built-in async runner in constrained environments where
that dependency is unavailable.
"""

from __future__ import annotations

import asyncio
import json
import inspect
import os
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_ENV_CONFIG_MAP: dict[str, str] = {
    "DATABASE_URL": "database.url",
}


def _base_config_snapshot() -> dict[str, Any]:
    from app import config_loader

    merged = config_loader._default_config()
    for config_path in config_loader._find_config_paths():
        if not config_path.exists():
            continue
        try:
            payload = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            merged = config_loader.merge_config(merged, payload)
    return merged


def _sync_env_override_into_config(env_name: str, raw_value: str | None) -> None:
    mapping = _ENV_CONFIG_MAP.get(env_name)
    if mapping is None:
        return

    from app import config_loader
    import app.services.config_service as cs_module

    section, key = mapping.split(".", 1)
    section_config = config_loader._CONFIG.setdefault(section, {})
    if not isinstance(section_config, dict):
        section_config = {}
        config_loader._CONFIG[section] = section_config

    if raw_value is None:
        baseline = _base_config_snapshot()
        baseline_section = baseline.get(section, {})
        if isinstance(baseline_section, dict) and key in baseline_section:
            section_config[key] = baseline_section[key]
        else:
            section_config.pop(key, None)
    else:
        section_config[key] = raw_value

    cs_module._CACHE = None


@pytest.fixture
def set_config() -> Any:
    """Set config values directly for tests without using ENV vars.
    
    Usage:
        def test_something(set_config):
            set_config("grocery", "sheet_id", "sheet-1")
    
    Overrides values in config_loader._CONFIG and config_service cache.
    """
    from app import config_loader
    import app.services.config_service as cs_module
    
    def _set(section: str, key: str, value: Any) -> None:
        # Set in config_loader
        if section not in config_loader._CONFIG:
            config_loader._CONFIG[section] = {}
        config_loader._CONFIG[section][key] = value
        
        # Set in config_service cache (initialized by autouse fixture)
        if cs_module._CACHE is not None:
            cs_module._CACHE[f"{section}_{key}"] = value

    return _set

# Mark environment as test BEFORE any app module imports — this disables
# rate limiting middleware and relaxes auth requirements for testing.
os.environ.setdefault("COHERENCE_ENV", "test")

_DB_ENV_VARS = (
    "DATABASE_URL",
)

if os.getenv("PYTEST_ALLOW_DATABASE_URL", "").strip().lower() not in {"1", "true", "yes", "on"}:
    for _env_key in _DB_ENV_VARS:
        # Wipe external DB URLs before importing application modules so
        # tests never try to connect to shared Postgres instances during
        # collection. Individual tests can still opt into a DB by setting
        # their own env vars via monkeypatch.
        os.environ.pop(_env_key, None)

try:  # prefer real plugin when available
    import pytest_asyncio as _pytest_asyncio  # noqa: F401
except ModuleNotFoundError:
    HAS_PYTEST_ASYNCIO = False
else:
    HAS_PYTEST_ASYNCIO = True


if HAS_PYTEST_ASYNCIO:
    pytest_plugins = ("pytest_asyncio",)
else:

    @pytest.fixture
    def event_loop() -> asyncio.AbstractEventLoop:
        """Provide event loop fixture compatible with async tests."""
        loop = asyncio.new_event_loop()
        try:
            yield loop
        finally:
            loop.close()

    def pytest_configure(config: pytest.Config) -> None:
        """Register asyncio marker when fallback runner is active."""
        config.addinivalue_line("markers", "asyncio: mark test to run in an asyncio event loop")

    @pytest.hookimpl(tryfirst=True)
    def pytest_pyfunc_call(pyfuncitem: pytest.Function) -> bool | None:
        """Execute async test functions when pytest-asyncio isn't installed."""
        test_func = pyfuncitem.obj
        if not inspect.iscoroutinefunction(test_func):
            return None

        loop = pyfuncitem.funcargs.get("event_loop")
        owns_loop = False
        if loop is None:
            loop = asyncio.new_event_loop()
            owns_loop = True

        try:
            kwargs = {name: pyfuncitem.funcargs[name] for name in pyfuncitem._fixtureinfo.argnames}
            loop.run_until_complete(test_func(**kwargs))
        finally:
            if owns_loop:
                loop.close()

        return True


@pytest.fixture(autouse=True)
def _reset_service_caches_between_tests(tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """Reset unified DB engine and service caches between tests.

    Each test gets a clean engine and a unique, isolated SQLite database
    in tmp_path through config_loader so state never leaks.
    """
    from app import config_loader
    import app.services.config_service as cs_module
    from app.services import unified_db

    db_file = tmp_path / "test_coherence.db"

    # Reset config to its baseline first, then apply per-test overrides to the
    # loaded config so later cache invalidations preserve those defaults.
    cs_module.reset_config_cache()
    config_loader._CONFIG.setdefault("database", {})["url"] = f"sqlite+pysqlite:///{db_file}"
    config_loader._CONFIG.setdefault("api", {})["testing"] = True
    config_loader._CONFIG.setdefault("api", {})["test_context_id"] = request.node.nodeid
    cs_module._CACHE = dict(cs_module.get_config())

    unified_db.reset_engine()
    unified_db.ensure_schema()


@pytest.fixture(autouse=True)
def _mirror_env_style_overrides_into_config(monkeypatch: pytest.MonkeyPatch) -> None:
    original_setenv = pytest.MonkeyPatch.setenv
    original_delenv = pytest.MonkeyPatch.delenv

    def _patched_setenv(self: pytest.MonkeyPatch, name: str, value: str, prepend: str | None = None) -> None:
        original_setenv(self, name, value, prepend=prepend)
        _sync_env_override_into_config(name, value)

    def _patched_delenv(self: pytest.MonkeyPatch, name: str, raising: bool = True) -> None:
        original_delenv(self, name, raising=raising)
        _sync_env_override_into_config(name, None)

    monkeypatch.setattr(pytest.MonkeyPatch, "setenv", _patched_setenv)
    monkeypatch.setattr(pytest.MonkeyPatch, "delenv", _patched_delenv)
