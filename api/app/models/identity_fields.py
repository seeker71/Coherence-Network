"""Request field types shared by the identity and key routes."""

from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator, StringConstraints

from app.services.identity_providers import SUPPORTED_PROVIDERS


def _on_one_line(value: str) -> str:
    if not value.isprintable():
        raise ValueError("must be printable characters on one line")
    return value


def _in_a_path(value: str) -> str:
    if "/" in value or value in (".", ".."):
        raise ValueError("cannot hold '/', because a name is part of web addresses")
    return value


def _supported(value: str) -> str:
    if value not in SUPPORTED_PROVIDERS:
        raise ValueError(f"unsupported provider '{value}'; see GET /api/identity/providers")
    return value


ContributorName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=80),
    AfterValidator(_on_one_line),
    AfterValidator(_in_a_path),
]
ProviderKey = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True), AfterValidator(_supported)
]
IdentityHandle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=256),
    AfterValidator(_on_one_line),
]
