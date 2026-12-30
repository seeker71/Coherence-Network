"""Registers the graph tables on the unified Base.

Import this module before calling unified_db.ensure_schema().
"""

from __future__ import annotations

from app.db.base import Base  # noqa: F401
from app.models.graph import Edge, Node, NodeRevision  # noqa: F401
