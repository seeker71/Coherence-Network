"""Shared scaffolding for the transmuted kernel-served /api/utils endpoints.

The endpoint bodies live as Form recipes, not Python functions (see the
``kernel_*`` sibling modules). This module holds what every family shares:
the single ``/utils`` ``APIRouter`` the families decorate, the module logger,
and the query parser. Splitting the endpoints across focused
modules keeps each one small; sharing one router object keeps every route at
its exact ``/api/utils/...`` path with a single ``include_router`` call in
``app.main``.

Each endpoint executes on c-bootstrapped fkwu through ``serve_via_kernel``.
The Python functions preserve the compatibility API contract while fkwu and
the application-owned Form recipes carry runtime authority.
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.services.form_kernel_bridge import (
    active_runtime,
    kernel_available,
    kernel_bin_path,
    serve_via_kernel,
)

__all__ = [
    "Annotated",
    "APIRouter",
    "BaseModel",
    "ConfigDict",
    "Field",
    "HTTPException",
    "Query",
    "active_runtime",
    "kernel_available",
    "kernel_bin_path",
    "logger",
    "router",
    "serve_via_kernel",
    "_parse_values",
]

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/utils", tags=["utils"])


def _parse_values(values: str) -> list[int]:
    """Parse the comma-separated query param into a list of ints."""
    if not values.strip():
        return []
    out: list[int] = []
    for part in values.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError as e:
            raise HTTPException(
                status_code=400,
                detail=f"invalid integer in values: {part!r}",
            ) from e
    return out
