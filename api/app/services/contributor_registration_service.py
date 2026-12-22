"""Who may hold a key for a contributor name, and how a first key is given.

Anyone gets a key for a free name at once, with nothing to prove. The first key
holds the name: later keys for it go to someone who already has one, to an
operator, or to someone who proves an identity linked to that name. A name stays
held when its keys are revoked, so revoking a leaked key does not free the name.
"""

from __future__ import annotations

import logging

from app.services import (
    contributor_identity_service,
    contributor_key_store,
    contributor_service,
    graph_service,
)
from app.services.contributor_key_store import KeyMinted

logger = logging.getLogger(__name__)


class IdentityNotLinked(Exception):
    """The proven identity is not one linked to the contributor name."""


def register_key(
    contributor_id: str,
    *,
    provider: str = "name",
    provider_id: str | None = None,
    display_name: str | None = None,
    label: str | None = None,
    trusted: bool = False,
) -> KeyMinted:
    """Give a key for a name and record who it belongs to.

    ``trusted`` says the caller already holds the name or is an operator.
    Raises ``contributor_key_store.NameHeld`` when someone else holds it.
    """
    minted = contributor_key_store.mint(
        contributor_id,
        label=label,
        provider=provider,
        provider_id=provider_id or contributor_id,
        only_first=not trusted,
    )
    # The key is shown once and now holds the name, so it is returned even when
    # the records beside it fail; the holder can link the identity again.
    try:
        _record_contributor(contributor_id)
        if provider_id:
            contributor_identity_service.link_identity(
                contributor_id, provider, provider_id, display_name=display_name
            )
        contributor_identity_service.link_if_absent(
            contributor_id, "name", contributor_id, display_name=display_name
        )
    except Exception:
        logger.exception("contributor records incomplete for a new key contributor=%s", contributor_id)
    return minted


def recover_key(
    contributor_id: str,
    provider: str,
    provider_id: str,
    *,
    secret: str,
    proof: str,
    label: str | None = None,
) -> KeyMinted:
    """Give a new key to someone who lost theirs and proves an identity linked to the name."""
    linked = any(
        link["provider"] == provider
        and contributor_identity_service.is_same_identity(provider, link["provider_id"], provider_id)
        for link in contributor_identity_service.get_identities(contributor_id)
    )
    if not linked:
        raise IdentityNotLinked
    contributor_identity_service.prove_identity(
        contributor_id, provider, provider_id, purpose="recover", secret=secret, proof=proof
    )
    return contributor_key_store.mint(
        contributor_id, label=label, provider=provider, provider_id=provider_id
    )


def _record_contributor(contributor_id: str) -> None:
    # By id: a contributor with the same display name can be someone else.
    if graph_service.get_node(f"contributor:{contributor_id}") is None:
        contributor_service.create_contributor(name=contributor_id)
