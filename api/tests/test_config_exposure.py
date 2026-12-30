"""No answer built from the config file or a database URL carries a credential."""

from __future__ import annotations

import json

import pytest

from app.core.redaction import redact_database_url, without_secrets
from app.services import config_service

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


def test_config_is_read_without_secrets_and_a_save_keeps_them(config_file) -> None:
    shown = config_service.get_editable_config()
    assert shown == {
        "auth": {}, "database": {}, "vapid": {"public": "public-1"}, "server": STORED["server"],
    }
    updates = {**shown, "server": {"environment": "development"}, "auth": {"admin_key": "mine"}}
    saved = config_service.update_editable_config(updates)
    assert "-1" not in json.dumps(saved).replace("public-1", "")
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
