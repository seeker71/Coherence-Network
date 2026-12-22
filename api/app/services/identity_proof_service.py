"""What counts as proof that a contributor holds an outside identity.

A proof answers a challenge this server issued: a random token bound to one
contributor and one provider, used once, within an hour. The challenge text
holds no secret from the person proving, so finding it in what they send back
proves nothing. Each provider here has a check that only the holder can pass:

- github: the text stands in a public gist owned by the claimed account
- ethereum: the claimed address signed the text (EIP-191)
- solana: the claimed address signed the text (ed25519)
"""

from __future__ import annotations

import base64
import binascii
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

CHALLENGE_SECONDS = 3600
_MAX_PENDING = 10_000

# (contributor_id, provider) -> (token, issued at). Held in this process, so a
# restart asks people to request a new challenge.
_pending: dict[tuple[str, str], tuple[str, float]] = {}


class ProofRejected(Exception):
    """The proof does not show that the identity is held."""


class ProofUnavailable(Exception):
    """The proof could not be checked now; nothing was decided about it."""


def challenge_text(contributor_id: str, token: str) -> str:
    return f"coherence-verify:{contributor_id}:{token}"


def issue(contributor_id: str, provider: str) -> str:
    """Start a challenge and return its token. The newest one replaces the last."""
    if provider not in _CHECKS:
        raise ProofRejected(_no_check(provider))
    if not contributor_id.strip() or not contributor_id.isprintable():
        raise ProofRejected("contributor_id needs visible characters on one line")
    now = time.monotonic()
    for key in [k for k, (_, at) in _pending.items() if now - at > CHALLENGE_SECONDS]:
        del _pending[key]
    if len(_pending) >= _MAX_PENDING:
        raise ProofUnavailable("Too many challenges are open; try again later")
    token = secrets.token_hex(16)
    _pending[(contributor_id, provider)] = (token, now)
    return token


async def check(contributor_id: str, provider: str, provider_id: str, proof: str) -> None:
    """Return when the proof holds; raise otherwise. A proof that holds uses up its challenge."""
    if provider not in _CHECKS:
        raise ProofRejected(_no_check(provider))
    key = (contributor_id, provider)
    held = _pending.get(key)
    if held is None or time.monotonic() - held[1] > CHALLENGE_SECONDS:
        raise ProofRejected("No open challenge. Request one first: POST /api/auth/verify/challenge")
    await _CHECKS[provider](challenge_text(contributor_id, held[0]), provider_id.strip(), proof.strip())
    # Two requests may have checked the same challenge at once; one of them uses it.
    if _pending.get(key) != held:
        raise ProofRejected("This challenge was already used or replaced")
    del _pending[key]


def _no_check(provider: str) -> str:
    return f"'{provider}' has no way to be verified yet. Verifiable providers: {', '.join(sorted(_CHECKS))}"


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------

_GIST_PATH = re.compile(r"/(?:[A-Za-z0-9-]+/)?([0-9a-fA-F]{20,40})/?")


async def _github(text: str, login: str, proof: str) -> None:
    try:
        url = urlsplit(proof)
        path = _GIST_PATH.fullmatch(url.path)
        gist_page = url.scheme == "https" and url.netloc.lower() == "gist.github.com"
    except ValueError:
        path, gist_page = None, False
    if not gist_page or path is None:
        raise ProofRejected("The proof is the address of a gist: https://gist.github.com/<account>/<id>")
    # Only the id is taken from the caller; the host asked is always GitHub's own.
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            answer = await client.get(
                f"https://api.github.com/gists/{path.group(1)}",
                headers={"Accept": "application/vnd.github+json"},
            )
        if answer.status_code == 404:
            raise ProofRejected("GitHub has no public gist at that address")
        answer.raise_for_status()
        gist = answer.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProofUnavailable("GitHub could not be asked about that gist; try again later") from exc
    owner = (gist.get("owner") or {}).get("login") or ""
    if not login or owner.lower() != login.lower():
        raise ProofRejected("That gist belongs to a different GitHub account")
    lines = (
        line.strip()
        for file in (gist.get("files") or {}).values()
        for line in ((file or {}).get("content") or "").splitlines()
    )
    if text not in lines:
        raise ProofRejected("The gist does not hold the challenge text on a line of its own")


# ---------------------------------------------------------------------------
# Wallets
# ---------------------------------------------------------------------------

_MISMATCH = "The signature is not the claimed address's signature of the challenge text"


async def _ethereum(text: str, address: str, proof: str) -> None:
    try:
        from eth_account import Account
        from eth_account.messages import encode_defunct
    except ImportError as exc:
        raise ProofUnavailable("This server cannot check Ethereum signatures") from exc
    try:
        signer = Account.recover_message(encode_defunct(text=text), signature=proof)
    except Exception as exc:  # the library raises many kinds for a malformed signature
        raise ProofRejected(_MISMATCH) from exc
    if signer.lower() != address.lower():
        raise ProofRejected(_MISMATCH)


_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _from_base58(text: str) -> bytes:
    if len(text) > 128:
        raise ValueError("too long")
    number = 0
    for letter in text:
        number = number * 58 + _BASE58.index(letter)
    zeros = len(text) - len(text.lstrip("1"))
    return b"\0" * zeros + number.to_bytes((number.bit_length() + 7) // 8, "big")


def _signature_bytes(text: str) -> bytes:
    """Wallets give a Solana signature as base58 or as base64."""
    for read in (_from_base58, lambda t: base64.b64decode(t, validate=True)):
        try:
            found = read(text)
        except (ValueError, binascii.Error):
            continue
        if len(found) == 64:
            return found
    raise ValueError("not a signature")


async def _solana(text: str, address: str, proof: str) -> None:
    from nacl.exceptions import CryptoError
    from nacl.signing import VerifyKey

    try:
        VerifyKey(_from_base58(address)).verify(text.encode(), _signature_bytes(proof))
    except (CryptoError, ValueError, TypeError) as exc:
        raise ProofRejected(_MISMATCH) from exc


_CHECKS: dict[str, Callable[[str, str, str], Awaitable[None]]] = {
    "github": _github,
    "ethereum": _ethereum,
    "solana": _solana,
}
