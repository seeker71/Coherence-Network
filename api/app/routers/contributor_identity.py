"""Contributor Identity endpoints — link accounts, verify via OAuth/signature.

Also carries the cross-instance pubkey claim flow at POST /identity/claim.
The contributor proves possession of their ed25519 keypair by signing a
canonical payload; the instance verifies the signature and links the
pubkey to the contributor. Rotation (changing pubkey) requires a
counter-signature from the old key — identity continuity is the
contributor's choice, not the instance's permission.
"""

from __future__ import annotations

import json
import logging
import secrets
import urllib.parse

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.core.pending import Pending, PendingFull
from app.deps.identity import require_self
from app.models.identity_fields import ContributorName, IdentityHandle, ProviderKey
from app.routers.auth_keys import proof_errors, verify_contributor_key
from app.services import (
    contributor_identity_service,
    cross_instance_identity_service,
    identity_proof_service,
)
from app.services.config_service import get_config
from app.services.identity_providers import registry_as_dict

logger = logging.getLogger(__name__)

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
    message: str | None = None  # accepted from earlier callers; the open challenge is what is checked
    signature: str


# ---------------------------------------------------------------------------
# OAuth config helper
# ---------------------------------------------------------------------------

def _get_oauth_config(provider: str) -> dict:
    """Load OAuth config for a provider from ~/.coherence-network/config.json."""
    config = get_config()
    return config.get("oauth", {}).get(provider, {})


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/providers", summary="List all supported identity providers")
def list_providers() -> dict:
    """Return all supported identity providers grouped by category."""
    return {"categories": registry_as_dict()}


@router.get("/me", summary="Identity for authenticated API key")
def identity_me(x_api_key: str | None = Header(None, alias="X-API-Key")) -> dict:
    """Resolve contributor from a personal API key (R6)."""
    if not x_api_key or not x_api_key.strip():
        raise HTTPException(status_code=401, detail="Missing X-API-Key header")
    info = verify_contributor_key(x_api_key.strip())
    if not info:
        raise HTTPException(status_code=401, detail="Invalid API key")
    contributor_id = info.get("contributor_id")
    if not contributor_id:
        return {"contributor_id": None, "source": "none", "linked_accounts": 0}
    identities = contributor_identity_service.get_identities(contributor_id)
    return {
        "contributor_id": contributor_id,
        "source": "api_key",
        "linked_accounts": len(identities),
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
# GitHub OAuth flow
# ---------------------------------------------------------------------------

# state -> contributor_id, for sign-ins that went to GitHub and have not come back
_github_sign_ins: Pending[str, str] = Pending(seconds=600)


@router.post("/verify/github", summary="Start GitHub OAuth verification")
def verify_github_start(
    request: Request,
    contributor_id: str = Query(..., description="Contributor to link"),
) -> dict:
    """Start GitHub OAuth flow. Returns a redirect URL.

    If GitHub OAuth is not configured, returns an error suggesting manual entry.
    """
    require_self(request, contributor_id)
    oauth = _get_oauth_config("github")
    client_id = oauth.get("client_id", "")
    if not client_id:
        return {
            "status": "oauth_not_configured",
            "message": "GitHub OAuth is not configured. Use manual linking instead.",
            "manual_link_url": "/api/identity/link",
        }
    # Build GitHub authorize URL
    # GitHub hands `state` back through the browser, so it is a one-time token
    # and the contributor it stands for stays here.
    state = secrets.token_urlsafe(32)
    try:
        _github_sign_ins.put(state, contributor_id)
    except PendingFull:
        raise HTTPException(status_code=503, detail="Too many sign-ins are open; try again later")
    redirect_uri = _get_callback_url("github")
    params = urllib.parse.urlencode({
        "client_id": client_id,
        "scope": "read:user",
        "state": state,
        "redirect_uri": redirect_uri,
    })
    redirect_url = f"https://github.com/login/oauth/authorize?{params}"
    return {"redirect_url": redirect_url}


@router.get("/callback/github", summary="GitHub OAuth callback")
def github_callback(
    code: str = Query(...),
    state: str = Query(""),
) -> dict:
    """Handle GitHub OAuth callback. Exchanges code for token, gets user info, links identity."""
    import urllib.request

    oauth = _get_oauth_config("github")
    client_id = oauth.get("client_id", "")
    client_secret = oauth.get("client_secret", "")
    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="GitHub OAuth not configured")

    contributor_id = _github_sign_ins.take(state)
    if contributor_id is None:
        raise HTTPException(status_code=400, detail="This sign-in has ended or was already used; start it again")

    # Exchange code for access token
    try:
        token_data = json.dumps({
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
        }).encode()
        req = urllib.request.Request(
            "https://github.com/login/oauth/access_token",
            data=token_data,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            token_resp = json.loads(resp.read().decode())
    except Exception as exc:
        logger.warning("GitHub token exchange failed: %s", exc)
        raise HTTPException(status_code=502, detail="Failed to exchange GitHub code for token")

    access_token = token_resp.get("access_token", "")
    if not access_token:
        raise HTTPException(status_code=502, detail="GitHub did not return an access token")

    # Get user info
    try:
        user_req = urllib.request.Request(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(user_req, timeout=10) as resp:
            user_info = json.loads(resp.read().decode())
    except Exception as exc:
        logger.warning("GitHub user info fetch failed: %s", exc)
        raise HTTPException(status_code=502, detail="Failed to fetch GitHub user info")

    github_login = user_info.get("login", "")
    display_name = user_info.get("name") or github_login
    avatar_url = user_info.get("avatar_url", "")
    profile_url = user_info.get("html_url", "")

    result = contributor_identity_service.link_identity(
        contributor_id=contributor_id,
        provider="github",
        provider_id=github_login,
        display_name=display_name,
        avatar_url=avatar_url,
        verified=True,
        metadata={"profile_url": profile_url, "github_id": user_info.get("id")},
    )
    return {
        "status": "linked",
        "provider": "github",
        "provider_id": github_login,
        "display_name": display_name,
        "verified": True,
        **result,
    }


# ---------------------------------------------------------------------------
# Ethereum signature verification
# ---------------------------------------------------------------------------

@router.post("/verify/ethereum", summary="Verify Ethereum address via signature")
def verify_ethereum(body: VerifyEthereumRequest, request: Request) -> dict:
    """Verify an Ethereum address by its signature of a challenge from this server.

    Request the message from POST /api/auth/verify/challenge. A signature of any
    other message is refused: it may have been published for another purpose.
    """
    require_self(request, body.contributor_id)
    with proof_errors():
        identity_proof_service.check(
            body.contributor_id, "ethereum", body.address, body.signature
        )
    result = contributor_identity_service.verify_identity(
        body.contributor_id, "ethereum", body.address
    )
    return {"status": "linked", **result}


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
def claim_pubkey(body: PubkeyClaimRequest, request: Request) -> dict:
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_callback_url(provider: str) -> str:
    """Build the OAuth callback URL."""
    from app.services.config_service import get_api_base
    base = get_api_base()
    return f"{base}/api/identity/callback/{provider}"
