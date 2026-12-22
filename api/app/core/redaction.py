"""What may leave the server of a value that can hold a credential."""

from __future__ import annotations

import re
from typing import Any

_SECRET_NAME = re.compile(r"(^|[_-])(key|keys|token|tokens|secret|secrets|password|private|credentials)$", re.I)
_URL_WITH_PASSWORD = re.compile(r"(\w[\w+.-]*://[^\s:/@]*):[^\s]*@")


def redact_database_url(url: str | None) -> str:
    """The URL with ``***`` in place of its password."""
    return _URL_WITH_PASSWORD.sub(r"\1:***@", str(url or "").strip())


def without_secrets(value: Any) -> Any:
    """A copy of a configuration without its secrets: named as one, or a URL that holds a password."""
    if isinstance(value, dict):
        return {
            name: without_secrets(item)
            for name, item in value.items()
            if not _SECRET_NAME.search(str(name)) and not _holds_password(item)
        }
    if isinstance(value, list):
        return [without_secrets(item) for item in value if not _holds_password(item)]
    return value


def _holds_password(value: Any) -> bool:
    return isinstance(value, str) and _URL_WITH_PASSWORD.search(value) is not None
