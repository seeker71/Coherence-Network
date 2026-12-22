"""No public answer carries a credential, and the server's config needs the admin key."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.redaction import redact_database_url, without_secrets
from app.main import app
from app.services import config_service, idea_graph_adapter, unified_db

ADMIN = {"X-Admin-Key": "dev-admin"}
STORED = {
    "auth": {"admin_key": "admin-1", "api_key": "api-1"},
    "database": {"url": "postgresql://app:pass-1@db:5432/app"},
    "vapid": {"private": "private-1", "public": "public-1"},
    "server": {"environment": "test", "enable_hsts": True},
}


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(STORED), encoding="utf-8")
    monkeypatch.setattr(config_service, "_CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_service, "_CONFIG_PATH", path)
    return path


def test_config_needs_the_admin_key(config_file) -> None:
    client = TestClient(app)
    before = config_file.read_text(encoding="utf-8")
    for headers in ({}, {"X-Admin-Key": "wrong"}, {"X-Api-Key": "dev-key"}):
        assert client.get("/api/config", headers=headers).status_code == 401
        answer = client.patch("/api/config", json={"updates": {"server": {}}}, headers=headers)
        assert answer.status_code == 401
    assert config_file.read_text(encoding="utf-8") == before


def test_config_is_shown_without_secrets_and_a_save_keeps_them(config_file) -> None:
    client = TestClient(app)
    shown = client.get("/api/config", headers=ADMIN)
    assert shown.json() == {
        "auth": {}, "database": {}, "vapid": {"public": "public-1"}, "server": STORED["server"],
    }
    updates = {**shown.json(), "server": {"environment": "development"}, "auth": {"admin_key": "mine"}}
    saved = client.patch("/api/config", json={"updates": updates}, headers=ADMIN)
    assert saved.status_code == 200 and "-1" not in saved.text.replace("public-1", "")
    stored = json.loads(config_file.read_text(encoding="utf-8"))
    assert stored == {**STORED, "server": {"environment": "development", "enable_hsts": True}}


@pytest.mark.parametrize(("url", "shown"), [
    ("postgresql://app:pass@db:5432/app", "postgresql://app:***@db:5432/app"),
    ("postgresql://app:p@ss/word@db/app", "postgresql://app:***@db/app"),
    ("postgresql+psycopg://:pass@db/app", "postgresql+psycopg://:***@db/app"),
    ("sqlite:///data/app.db", "sqlite:///data/app.db"),
    ("postgresql://db:5432/app", "postgresql://db:5432/app"),
    (None, ""),
])
def test_a_shown_url_has_no_password(url, shown) -> None:
    assert redact_database_url(url) == shown


def test_secrets_are_left_out_at_every_depth() -> None:
    assert without_secrets({"a": [{"bot_token": "t", "name": "n"}, "https://u:p@host"], "keystone": 1}) == {
        "a": [{"name": "n"}], "keystone": 1,
    }


def test_storage_info_has_no_password(monkeypatch) -> None:
    monkeypatch.setattr(idea_graph_adapter.graph_service, "count_nodes", lambda **_: {"total": 0})
    monkeypatch.setattr(unified_db, "database_url", lambda: STORED["database"]["url"])
    assert idea_graph_adapter.storage_info()["database_url"] == "postgresql://app:***@db:5432/app"
