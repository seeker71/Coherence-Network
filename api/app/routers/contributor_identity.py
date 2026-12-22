"""Contributor Identity endpoints — link accounts, verify via OAuth/signature.

Also carries the cross-instance pubkey claim flow at POST /identity/claim.
The contributor proves possession of their ed25519 keypair by signing a
canonical payload; the instance verifies the signature and links the
pubkey to the contributor. Rotation (changing pubkey) requires a
counter-signature from the old key — identity continuity is the
contributor's choice, not the instance's permission.
"""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.core.pending import PendingFull
from app.deps.identity import Attribution, require_self, require_verified_contributor
from app.deps.proofs import proof_errors
from app.models.identity_fields import ContributorName, IdentityHandle, ProviderKey
from app.services import (
    contributor_identity_service,
    cross_instance_identity_service,
    github_sign_in_service,
)
from app.services.config_service import get_config
from app.services.identity_providers import registry_as_dict

router = APIRouter(prefix="/identity", tags=["identity"])


# ---------------------------------------------------------------------------
# Request/response models
# ---------------------------------------------------------------------------

class LinkIdentityRequest(BaseModel):
    contributor_id: ContributorName
    provider: ProviderKey
    provider_id: IdentityHandle
    display_name: str | None = None
    avatar_url: str | None = None
    metadata: dict | None = None


class VerifyEthereumRequest(BaseModel):
    contributor_id: ContributorName
    address: IdentityHandle
    secret: str = Field(max_length=128)  # from the challenge
    signature: str


class FinishGitHubRequest(BaseModel):
    sign_in: str = Field(max_length=128)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/providers", summary="List all supported identity providers")
def list_providers() -> dict:
    """Return all supported identity providers grouped by category."""
    return {"categories": registry_as_dict()}


@router.get("/me", summary="Identity for authenticated API key")
def identity_me(caller: Attribution = Depends(require_verified_contributor)) -> dict:
    """Resolve contributor from a personal API key (R6)."""
    return {
        "contributor_id": caller.contributor_id,
        "source": "api_key",
        "linked_accounts": len(contributor_identity_service.get_identities(caller.contributor_id)),
    }


@router.post("/link", summary="Link an identity to a contributor")
def link_identity(body: LinkIdentityRequest, request: Request) -> dict:
    """Link an identity to a contributor, with that contributor's API key.

    Contributors can link their GitHub, email, wallet address, or any other
    identity to their own name. What is linked here is unverified until it is
    proven through /api/auth/verify.
    """
    require_self(request, body.contributor_id)
    return contributor_identity_service.link_identity(
        contributor_id=body.contributor_id,
        provider=body.provider,
        provider_id=body.provider_id,
        display_name=body.display_name,
        avatar_url=body.avatar_url,
        verified=False,
        metadata=body.metadata,
    )


@router.get("/{contributor_id}", summary="Get all linked identities for a contributor")
def get_identities(contributor_id: str) -> list[dict]:
    """Return all linked identities for a contributor."""
    return contributor_identity_service.get_identities(contributor_id)


@router.delete("/{contributor_id}/{provider}", summary="Unlink an identity")
def unlink_identity(contributor_id: str, provider: str, request: Request) -> dict:
    """Remove a linked identity from a contributor, with that contributor's API key."""
    require_self(request, contributor_id)
    removed = contributor_identity_service.unlink_identity(contributor_id, provider)
    if not removed:
        raise HTTPException(status_code=404, detail="Identity not found")
    return {"status": "unlinked", "contributor_id": contributor_id, "provider": provider}


@router.get("/lookup/{provider}/{provider_id}", summary="Find contributor by identity")
def find_by_identity(provider: str, provider_id: str) -> dict:
    """Look up which contributor owns a specific identity."""
    contributor_id = contributor_identity_service.find_contributor_by_identity(provider, provider_id)
    if not contributor_id:
        raise HTTPException(status_code=404, detail="No contributor found for this identity")
    return {"contributor_id": contributor_id, "provider": provider, "provider_id": provider_id}


# ---------------------------------------------------------------------------
# Verified links: signing in with GitHub, signing with a wallet
# ---------------------------------------------------------------------------

_SIGN_IN_ENDED = "This sign-in has ended or was already used; start it again"


@router.post("/verify/github", summary="Start GitHub OAuth verification")
def verify_github_start(
    request: Request,
    contributor_id: str = Query(..., description="Contributor to link"),
) -> dict:
    """Return the address at GitHub where the contributor signs in.

    Without a GitHub OAuth application the account can still be linked by hand
    and proven with a gist.
    """
    require_self(request, contributor_id)
    try:
        return {"redirect_url": github_sign_in_service.start(contributor_id)}
    except github_sign_in_service.NotConfigured:
        return {
            "status": "oauth_not_configured",
            "message": "GitHub OAuth is not configured. Use manual linking instead.",
            "manual_link_url": "/api/identity/link",
        }


@router.get("/callback/github", summary="GitHub OAuth callback")
def github_callback(code: str = Query(...), state: str = Query("")) -> RedirectResponse:
    """Send the browser that comes back from GitHub on to the web page that finishes the link."""
    try:
        sign_in = github_sign_in_service.receive(code, state)
    except github_sign_in_service.SignInEnded:
        raise HTTPException(400, _SIGN_IN_ENDED)
    except github_sign_in_service.NotConfigured:
        raise HTTPException(500, "GitHub OAuth not configured")
    except github_sign_in_service.GitHubUnavailable:
        raise HTTPException(502, "GitHub did not say who signed in; start the sign-in again")
    except PendingFull:
        raise HTTPException(503, "Too many sign-ins are open; try again later")
    web = str(get_config()["web_ui_base_url"]).rstrip("/")
    return RedirectResponse(
        f"{web}/identity?{urlencode({'github_sign_in': sign_in})}",
        status_code=303,
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
    )


@router.post("/verify/github/finish", summary="Link the GitHub account that signed in")
def verify_github_finish(
    body: FinishGitHubRequest, caller: Attribution = Depends(require_verified_contributor)
) -> dict:
    """Record the GitHub account as verified, with the key of the contributor who started."""
    try:
        return github_sign_in_service.finish(body.sign_in, caller.contributor_id)
    except github_sign_in_service.SignInEnded:
        raise HTTPException(400, _SIGN_IN_ENDED)
    except github_sign_in_service.StartedBySomeoneElse:
        raise HTTPException(403, "A different contributor started this sign-in, so nothing was linked")


@router.post("/verify/ethereum", summary="Verify Ethereum address via signature")
def verify_ethereum(body: VerifyEthereumRequest, request: Request) -> dict:
    """Verify an Ethereum address by its signature of a challenge from this server.

    Request the message from POST /api/auth/verify/challenge. A signature of any
    other message is refused: it may have been published for another purpose.
    """
    require_self(request, body.contributor_id)
    with proof_errors():
        link = contributor_identity_service.prove_identity(
            body.contributor_id, "ethereum", body.address,
            purpose="verify", secret=body.secret, proof=body.signature,
        )
    return {"status": "linked", **link}


# ---------------------------------------------------------------------------
# Cross-instance pubkey claim — identity by cryptographic possession
# ---------------------------------------------------------------------------


class PubkeyClaimRequest(BaseModel):
    """Contributor's signed claim that they hold the private key for a pubkey.

    `claim_payload` carries (contributor_id, public_key_hex, issued_at);
    `claim_signature` is over the canonical JSON of that payload, signed
    with the NEW pubkey's private half. For rotation, the contributor
    also includes `rotation_signature` + `rotation_payload` signed with
    the OLD pubkey's private half — proving continuity without asking
    the instance for permission.
    """

    contributor_id: str
    public_key_hex: str
    claim_signature: str
    claim_payload: dict
    rotation_signature: str | None = None
    rotation_payload: dict | None = None


@router.post("/claim", summary="Claim an ed25519 pubkey for the contributor")
async def claim_pubkey(body: PubkeyClaimRequest, request: Request) -> dict:
    """Link a contributor to a pubkey after verifying signed proof of possession.

    First-time claim: signature over claim_payload must verify against
    the new pubkey. Re-claiming the same pubkey is idempotent. Rotating
    to a different pubkey requires a rotation_signature from the OLD key
    over a payload that names the old pubkey in `rotates_from`.

    The contributor's API key shows whose name the pubkey is linked to.
    """
    require_self(request, body.contributor_id)
    try:
        return cross_instance_identity_service.claim_pubkey(
            contributor_id=body.contributor_id,
            public_key_hex=body.public_key_hex,
            claim_signature=body.claim_signature,
            claim_payload_dict=body.claim_payload,
            rotation_signature=body.rotation_signature,
            rotation_payload_dict=body.rotation_payload,
        )
    except cross_instance_identity_service.RotationRejection as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except cross_instance_identity_service.ClaimRejection as exc:
        raise HTTPException(status_code=401, detail=str(exc))
