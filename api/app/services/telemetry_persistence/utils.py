"""Shared helpers for telemetry persistence (redaction, datetime, parsing)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.core.redaction import redact_database_url  # noqa: F401


def iso_or_none(value: datetime | None) -> str | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
