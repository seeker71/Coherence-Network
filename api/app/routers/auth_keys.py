"""Per-contributor API key management.

Implements: identity-driven-onboarding

Who may hold a key for a name is decided in
`app.services.contributor_registration_service`, and storage lives in
`app.services.contributor_key_store` — this router is a thin HTTP layer
over both. Legacy callers that imported
`verify_contributor_key` from here still work: it now delegates to the
store.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from app.deps.identity import (
    Attribution,
    get_attribution,
    require_self,
    require_verified_contributor,
)
from app.middleware.auth import require_admin_key
from app.middleware.traceability import traces_to
from app.models.identity_fields import ContributorName, IdentityHandle, ProviderKey
from app.services import (
    contributor_identity_service,
    contributor_key_store,
    contributor_registration_service,
    identity_proof_service,
)

router = APIRouter()


class KeyRequest(BaseModel):
    contributor_id: ContributorName
    provider: ProviderKey = "name"  # an identity to link, so others can find the contributor
    provider_id: IdentityHandle | None = None  # its handle; the name itself when left out
    label: str | None = None  # optional user-friendly label


class KeyResponse(BaseModel):
    api_key: str
    contributor_id: str
    created_at: str
    scopes: list[str]
    label: str | None = None


class KeyListItem(BaseModel):
    id: str
    contributor_id: str
    label: str | None
    fingerprint: str
    provider: str | None
    scopes: list[str]
    created_at: str
    last_used_at: str | None
    revoked_at: str | None


class KeyListResponse(BaseModel):
    keys: list[KeyListItem]


def verify_contributor_key(api_key: str) -> dict | None:
    """Backward-compatible wrapper kept for legacy imports.

    Returns a dict shaped like the old in-memory store so existing callers
    keep working. Prefer `contributor_key_store.verify(...)` in new code.
    """
    row = contributor_key_store.verify(api_key)
    if row is None:
        return None
    return {
        "contributor_id": row.contributor_id,
        "provider": row.provider,
        "provider_id": row.provider_id,
        "created_at": row.created_at,
        "scopes": list(row.scopes),
        "label": row.label,
    }


def _register(
    request: Request, admin_key: str | None, contributor_id: str, **details: str | None
) -> contributor_key_store.KeyMinted:
    """Give a key to anyone for a free name, and to its holder or an operator for a held one."""
    attribution = get_attribution(request)
    holder = attribution.source == "verified" and attribution.contributor_id == contributor_id
    if admin_key is not None:
        require_admin_key(admin_key)
    try:
        return contributor_registration_service.register_key(
            contributor_id, trusted=holder or admin_key is not None, **details
        )
    except contributor_key_store.NameHeld:
        raise HTTPException(
            409,
            f"The name '{contributor_id}' already has a key. Send that key to get another one, "
            "choose a different name, or, if the key is lost, prove a linked identity: "
            "POST /api/auth/verify/challenge, then POST /api/auth/keys/recover.",
        )


def _key_response(minted: contributor_key_store.KeyMinted) -> KeyResponse:
    return KeyResponse(
        api_key=minted.raw_key,
        contributor_id=minted.row.contributor_id,
        created_at=minted.row.created_at,
        scopes=list(minted.row.scopes),
        label=minted.row.label,
    )


@router.post("/auth/keys", status_code=201, summary="Generate a personal API key for a contributor")
@traces_to(spec="identity-driven-onboarding", idea="identity-driven-onboarding")
def generate_api_key(
    body: KeyRequest,
    request: Request,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> KeyResponse:
    """Generate a personal API key for a contributor.

    A name nobody holds gets one at once, with nothing to prove. For a name
    that already has a key, send that key along.
    The key is returned once — store it securely. The server only keeps the hash.
    """
    return _key_response(
        _register(
            request, x_admin_key, body.contributor_id,
            provider=body.provider, provider_id=body.provider_id, label=body.label,
        )
    )


class VerifyChallenge(BaseModel):
    contributor_id: ContributorName
    provider: ProviderKey
    challenge: str | None = None  # accepted from earlier callers; the server makes its own


class VerifyProof(BaseModel):
    contributor_id: ContributorName
    provider: ProviderKey
    provider_id: IdentityHandle
    proof: str  # a gist address, or a wallet's signature of the challenge text


class RecoverRequest(VerifyProof):
    label: str | None = None


@contextmanager
def proof_errors(rejected: int = 400) -> Iterator[None]:
    """Answer the proof service's refusals as HTTP errors."""
    try:
        yield
    except identity_proof_service.ProofRejected as exc:
        raise HTTPException(rejected, str(exc)) from exc
    except identity_proof_service.ProofUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/auth/verify/challenge", summary="Create a verification challenge for an identity provider")
@traces_to(spec="identity-driven-onboarding", idea="identity-driven-onboarding")
def create_verification_challenge(body: VerifyChallenge) -> dict:
    """Create a verification challenge for an identity provider.

    GitHub: publish the text in a public gist of the claimed account.
    Ethereum, Solana: sign the text with the claimed address.
    Other providers have no check yet and are refused.
    """
    with proof_errors(rejected=422):
        token = identity_proof_service.issue(body.contributor_id, body.provider)

    text = identity_proof_service.challenge_text(body.contributor_id, token)
    if body.provider == "github":
        instructions = (
            f"Create a public GitHub gist with this text on a line of its own:\n"
            f"  {text}\n"
            f"Then submit the gist URL as proof."
        )
    else:
        instructions = (
            f"Sign exactly this message with your wallet:\n"
            f"  {text}\n"
            f"Then submit the signature as proof."
        )

    return {
        "challenge": token,
        "message": text,
        "instructions": instructions,
        "expires_in": "1 hour",
    }


@router.post("/auth/verify/proof", summary="Submit proof of identity ownership. Marks the identity as verified")
@traces_to(spec="identity-driven-onboarding", idea="identity-driven-onboarding")
def submit_verification_proof(body: VerifyProof, request: Request) -> dict:
    """Check a proof of identity ownership and record the identity as verified when it holds.

    Needs the contributor's own API key: the proof shows who holds the identity,
    the key shows whose name it is linked to.
    """
    require_self(request, body.contributor_id)
    with proof_errors():
        identity_proof_service.check(
            body.contributor_id, body.provider, body.provider_id, body.proof
        )
    contributor_identity_service.verify_identity(
        body.contributor_id, body.provider, body.provider_id
    )
    return {
        "verified": True,
        "contributor_id": body.contributor_id,
        "provider": body.provider,
        "provider_id": body.provider_id,
    }


@router.post("/auth/keys/recover", status_code=201, summary="Get a new key by proving a linked identity")
@traces_to(spec="identity-driven-onboarding", idea="identity-driven-onboarding")
def recover_api_key(body: RecoverRequest) -> KeyResponse:
    """Replace a lost key. The proof is for an identity already linked to the name."""
    try:
        with proof_errors():
            minted = contributor_registration_service.recover_key(
                body.contributor_id, body.provider, body.provider_id, body.proof, label=body.label
            )
    except contributor_registration_service.IdentityNotLinked:
        raise HTTPException(
            403, f"That identity is not linked to '{body.contributor_id}', so it cannot recover its key"
        )
    return _key_response(minted)


class OnboardRequest(BaseModel):
    name: ContributorName
    provider: ProviderKey = "name"
    provider_id: IdentityHandle | None = None
    display_name: str | None = None


@router.post("/onboard", status_code=201, summary="One-shot onboarding: create contributor + link identity + generate API key")
@traces_to(spec="identity-driven-onboarding", idea="identity-driven-onboarding")
def onboard_contributor(
    body: OnboardRequest,
    request: Request,
    x_admin_key: str | None = Header(None, alias="X-Admin-Key"),
) -> dict:
    """One-shot onboarding: create contributor + link identity + generate API key.

    A name is all it takes. This is the primary entry point for `coh setup`.
    Returns the API key — save it to ~/.coherence-network/keys.json.
    """
    minted = _register(
        request, x_admin_key, body.name,
        provider=body.provider, provider_id=body.provider_id, display_name=body.display_name,
    )
    return {
        "contributor_id": minted.row.contributor_id,
        "api_key": minted.raw_key,
        "provider": minted.row.provider,
        "provider_id": minted.row.provider_id,
        "created_at": minted.row.created_at,
        "scopes": list(minted.row.scopes),
        "message": f"Welcome to Coherence Network, {body.name}! Key saved — run: coh status",
    }


@router.get("/auth/whoami", summary="Check who the current API key belongs to")
def whoami(
    request: Request,
    x_api_key: str | None = Header(None, alias="X-API-Key"),
    api_key_query: str | None = None,
):
    """Check who the current API key belongs to.

    Prefers the attribution already extracted by the attribution
    middleware (from Authorization: Bearer cc_* or X-Contributor-Id).
    Falls back to the legacy X-API-Key flow for compatibility.
    """
    # Prefer the middleware's already-extracted attribution.
    att: Attribution = get_attribution(request)
    if att.contributor_id:
        return {
            "authenticated": att.source == "verified",
            "contributor_id": att.contributor_id,
            "source": att.source,
            "scopes": list(att.scopes),
        }

    # Legacy compatibility: callers sending X-API-Key (or ?api_key_query=).
    key = x_api_key or api_key_query
    if not key:
        return {"authenticated": False, "message": "No API key provided. Run: coh setup"}

    info = verify_contributor_key(key)
    if info:
        return {"authenticated": True, **info}

    # Check if it's the system dev-key
    from app.middleware.auth import _API_KEY
    if key == _API_KEY:
        return {"authenticated": True, "contributor_id": "system", "scopes": ["admin"]}

    return {"authenticated": False, "message": "Invalid API key"}


@router.get("/auth/keys", response_model=KeyListResponse, summary="List this contributor's API keys")
def list_keys(
    att: Attribution = Depends(require_verified_contributor),
    include_revoked: bool = False,
) -> KeyListResponse:
    """List keys minted for the verified contributor.

    Requires a verified `Authorization: Bearer cc_*` — a claimed
    `X-Contributor-Id` header is not sufficient for this endpoint, because
    listing keys is a self-administration action that must prove ownership.
    Raw keys are never returned, only metadata.
    """
    assert att.contributor_id is not None  # guaranteed by require_verified_contributor
    rows = contributor_key_store.list_for(att.contributor_id, include_revoked=include_revoked)
    return KeyListResponse(
        keys=[
            KeyListItem(
                id=r.id,
                contributor_id=r.contributor_id,
                label=r.label,
                fingerprint=r.fingerprint,
                provider=r.provider,
                scopes=list(r.scopes),
                created_at=r.created_at,
                last_used_at=r.last_used_at,
                revoked_at=r.revoked_at,
            )
            for r in rows
        ],
    )


@router.delete("/auth/keys/{key_id}", status_code=204, summary="Revoke one of this contributor's keys")
def revoke_key(
    key_id: str,
    att: Attribution = Depends(require_verified_contributor),
) -> None:
    """Revoke an owned API key. Requires a different verified key to act."""
    assert att.contributor_id is not None
    existing = contributor_key_store.get_by_id(key_id)
    if existing is None:
        raise HTTPException(404, "key not found")
    if existing.contributor_id != att.contributor_id:
        # Don't leak whether the key exists for another contributor.
        raise HTTPException(404, "key not found")
    if not contributor_key_store.revoke(key_id, owner_contributor_id=att.contributor_id):
        raise HTTPException(409, "key already revoked")
    return None
