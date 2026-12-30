from __future__ import annotations

from app.services import unified_db


def test_unified_database_url_comes_from_config_not_env(set_config, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///tmp/legacy-unified.db")
    set_config("database", "url", "postgresql://user:pass@example.test/coherence")

    assert unified_db.database_url() == "postgresql://user:pass@example.test/coherence"
