"""What visits leave behind is kept as long as request telemetry: a few days, then trimmed.

Requests, visits without a name and views without a contributor answer how the network is used now.
A visit or a view that belongs to a contributor is part of their story and stays.

Host bridge: the service in NUMS that now stores these visits and views has no work of its own between
requests yet. This module retires when that service trims what it stored.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import threading
import time

from sqlalchemy import func

from app.services import runtime_event_store, unified_db

logger = logging.getLogger("coherence.api.slow")

TRIM_EVERY_SECONDS = 6 * 60 * 60


def trim(days: int) -> dict[str, int]:
    """Remove what is older than ``days``; returns how many of each went."""
    from app.models.graph import Node
    from app.services.read_tracking_service import AssetViewEvent

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    unified_db.ensure_schema()
    with unified_db.session() as session:
        views = session.query(AssetViewEvent).filter(
            AssetViewEvent.contributor_id.is_(None), AssetViewEvent.created_at < cutoff.replace(tzinfo=None),
        ).delete(synchronize_session=False)
        visits = session.query(Node).filter(
            Node.type == "event",
            Node.id.like("anonymous-meeting:%"),
            Node.updated_at < cutoff,
            func.coalesce(Node.properties["folded_into_contributor_id"].as_string(), "") == "",
        ).delete(synchronize_session=False)
    return {"requests": runtime_event_store.trim_older_than(days), "visits": visits, "views": views}


def start() -> None:
    """Trim now and every few hours, beside the service."""
    days = runtime_event_store.retention_days()
    if days <= 0 or not runtime_event_store.enabled():
        return

    def run() -> None:
        while True:
            try:
                logger.info("visit_retention days=%s removed=%s", days, trim(days))
            except Exception:
                logger.warning("visit_retention failed; the next round tries again", exc_info=True)
            time.sleep(TRIM_EVERY_SECONDS)

    threading.Thread(target=run, name="visit-retention", daemon=True).start()
