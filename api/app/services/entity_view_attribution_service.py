"""Attribution bridge for editable entity views.

Entity views are the mutable text surface behind concepts, ideas, assets,
specs, and contribution renderings. A human-authored view write points at a
contribution ledger record here.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

CONTENT_VIEW_TYPE = "content_view"


def record_view_attribution(
    *,
    entity_type: str,
    entity_id: str,
    view_id: str,
    lang: str,
    content_hash: str,
    author_id: str | None,
    author_type: str,
    content_title: str = "",
) -> str | None:
    """Record a content-view write in the contribution ledger.

    Returns the ledger contribution id, or None when the write has no author.
    """
    if not author_id:
        return None

    try:
        from app.services import contribution_ledger_service

        record = contribution_ledger_service.record_contribution(
            contributor_id=author_id,
            contribution_type=CONTENT_VIEW_TYPE,
            amount_cc=1.0,
            idea_id=entity_id if entity_type == "idea" else None,
            metadata={
                "entity_type": entity_type,
                "entity_id": entity_id,
                "view_id": view_id,
                "lang": lang,
                "content_hash": content_hash,
                "author_type": author_type,
                "content_title": content_title,
            },
        )
        return record["id"]
    except Exception as exc:  # pragma: no cover - attribution must not block writes
        log.warning(
            "entity_view_attribution: failed to record source for %s/%s view %s: %s",
            entity_type,
            entity_id,
            view_id,
            exc,
        )
        return None
