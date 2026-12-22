"""Which outside identities (GitHub, Ethereum, email, ...) belong to which contributor.

A contributor links at most one identity per provider. A link is a claim until
it is proven: ``prove_identity`` is the way to a verified link, and a GitHub
sign-in the other one.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, ColumnElement, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.services import contributor_key_store, identity_proof_service
from app.services import unified_db as _udb
from app.services.identity_providers import get_provider_info
from app.services.unified_db import Base


# ---------------------------------------------------------------------------
# ORM model
# ---------------------------------------------------------------------------

class ContributorIdentityRecord(Base):
    __tablename__ = "contributor_identities"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    contributor_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    provider_id: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=True)
    avatar_url: Mapped[str] = mapped_column(String, nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _ensure_schema() -> None:
    _udb.ensure_schema()


@contextmanager
def _session() -> Session:
    with _udb.session() as s:
        yield s


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------

def _lock_links(session: Session, contributor_id: str, provider: str) -> list[ContributorIdentityRecord]:
    """The contributor's links of one provider, for this transaction alone to change.

    There is one at most, except where links were written before this lock existed.
    """
    _udb.lock_name(session, f"contributor-links:{contributor_id}")
    return (
        session.query(ContributorIdentityRecord)
        .filter_by(contributor_id=contributor_id, provider=provider)
        .order_by(ContributorIdentityRecord.verified.desc(), ContributorIdentityRecord.linked_at)
        .all()
    )


def _ignores_case(provider: str) -> bool:
    info = get_provider_info(provider)
    return info is not None and info.ignores_case


def is_same_identity(provider: str, one: str, other: str) -> bool:
    """Whether two spellings name one identity at this provider."""
    return one.lower() == other.lower() if _ignores_case(provider) else one == other


def _names_identity(provider: str, provider_id: str) -> ColumnElement[bool]:
    """``is_same_identity`` as a condition on stored rows."""
    if _ignores_case(provider):
        return func.lower(ContributorIdentityRecord.provider_id) == provider_id.lower()
    return ContributorIdentityRecord.provider_id == provider_id


def _as_dict(record: ContributorIdentityRecord) -> dict:
    return {
        "id": record.id,
        "contributor_id": record.contributor_id,
        "provider": record.provider,
        "provider_id": record.provider_id,
        "display_name": record.display_name,
        "avatar_url": record.avatar_url,
        "verified": record.verified,
        # The column holds UTC without saying so.
        "linked_at": record.linked_at.replace(tzinfo=timezone.utc).isoformat(),
        "metadata_json": record.metadata_json,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def link_identity(
    contributor_id: str,
    provider: str,
    provider_id: str,
    display_name: str | None = None,
    avatar_url: str | None = None,
    verified: bool = False,
    metadata: dict | None = None,
) -> dict:
    """Link an identity to a contributor and return the link.

    Linking the same identity again updates what is given and keeps the rest,
    its verification included. A different identity takes the place of the
    provider's earlier one and starts from what is given here alone.
    """
    _ensure_schema()
    with _session() as s:
        record = None
        for link in _lock_links(s, contributor_id, provider):
            if record is None and is_same_identity(provider, link.provider_id, provider_id):
                record = link
            else:
                s.delete(link)
        if record is None:
            record = ContributorIdentityRecord(
                id=f"cid_{uuid4().hex[:12]}",
                contributor_id=contributor_id,
                provider=provider,
                provider_id=provider_id,
                display_name=provider_id,
                verified=False,
                linked_at=datetime.now(timezone.utc),
                metadata_json="{}",
            )
            s.add(record)
        record.display_name = display_name or record.display_name
        record.avatar_url = avatar_url or record.avatar_url
        record.verified = verified or record.verified
        if metadata is not None:
            record.metadata_json = json.dumps(metadata)
        s.flush()
        return _as_dict(record)


def link_if_absent(
    contributor_id: str, provider: str, provider_id: str, display_name: str | None = None
) -> None:
    """Link an identity unless the contributor already links one of this provider."""
    if all(link["provider"] != provider for link in get_identities(contributor_id)):
        link_identity(contributor_id, provider, provider_id, display_name=display_name)


def prove_identity(
    contributor_id: str,
    provider: str,
    provider_id: str,
    *,
    purpose: identity_proof_service.Purpose,
    secret: str,
    proof: str,
) -> dict:
    """Check a proof and record the identity as verified. Raises when the proof does not hold."""
    identity_proof_service.check(contributor_id, provider, provider_id, purpose, secret, proof)
    return link_identity(contributor_id, provider, provider_id, verified=True)


def contributor_for(provider: str, provider_id: str) -> str:
    """The contributor to credit for work signed with an outside identity.

    Nothing here is proven, so an identity nobody links gets a name of its own,
    ``provider:provider_id``, and the links of a name that someone holds stay as they are.
    """
    known = find_contributor_by_identity(provider, provider_id)
    if known:
        return known
    contributor_id = f"{provider}:{provider_id}"
    if not contributor_key_store.is_held(contributor_id):
        link_if_absent(contributor_id, provider, provider_id)
    return contributor_id


def get_identities(contributor_id: str) -> list[dict]:
    """Return all linked identities for a contributor, the newest first."""
    _ensure_schema()
    with _session() as s:
        records = (
            s.query(ContributorIdentityRecord)
            .filter_by(contributor_id=contributor_id)
            .order_by(ContributorIdentityRecord.linked_at.desc())
            .all()
        )
        return [_as_dict(record) for record in records]


def find_contributor_by_identity(provider: str, provider_id: str) -> str | None:
    """Look up a contributor_id by provider+provider_id. Returns None if not found.

    When several contributors link the same identity, the one who proved it is
    returned, otherwise the one who linked it first.
    """
    _ensure_schema()
    with _session() as s:
        record = (
            s.query(ContributorIdentityRecord)
            .filter_by(provider=provider)
            .filter(_names_identity(provider, provider_id))
            .order_by(
                ContributorIdentityRecord.verified.desc(),
                ContributorIdentityRecord.linked_at,
            )
            .first()
        )
        return record.contributor_id if record else None


def unlink_identity(contributor_id: str, provider: str) -> bool:
    """Remove a linked identity. Returns True if something was deleted."""
    _ensure_schema()
    with _session() as s:
        links = _lock_links(s, contributor_id, provider)
        for link in links:
            s.delete(link)
        return bool(links)
