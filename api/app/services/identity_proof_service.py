"""What counts as proof that a contributor holds an outside identity.

A proof answers a challenge this server issued. The challenge has two halves:

- a message to publish or sign, which names the contributor and the purpose
- a secret that only the requester was given and sends back with the proof

The message carries a keyed digest of the secret. Whoever reads a published
message therefore cannot use it, and the server keeps no list of challenges
that a flood could fill. Until it ends, a challenge serves its requester again.

Each provider here has a check that only the holder of the identity can pass:

- github: the message stands in a public gist owned by the claimed account
- ethereum: the claimed address signed the message (EIP-191)
- solana: the claimed address signed the message (ed25519)
"""

from __future__ import annotations

import base64
import binascii
import re
import secrets
from collections.abc import Callable
from typing import Literal, NamedTuple
from urllib.parse import urlsplit

import httpx

from app.core import keyed

CHALLENGE_SECONDS = 3600

Purpose = Literal["verify", "recover"]


class ProofRejected(Exception):
    """The proof does not show that the identity is held."""


class ProofUnavailable(Exception):
    """The proof could not be checked now; nothing was decided about it."""


class Challenge(NamedTuple):
    secret: str
    message: str


def issue(contributor_id: str, provider: str, purpose: Purpose) -> Challenge:
    """Start a challenge. Several can be open for one contributor at once."""
    _check_for(provider)
    secret = f"{keyed.end_after(CHALLENGE_SECONDS)}.{secrets.token_urlsafe(24)}"
    return Challenge(secret, _message(contributor_id, provider, purpose, secret))


def check(
    contributor_id: str, provider: str, provider_id: str, purpose: Purpose, secret: str, proof: str
) -> None:
    """Return when the proof holds; raise otherwise."""
    holds = _check_for(provider)
    if not keyed.is_open(secret.partition(".")[0]):
        raise ProofRejected("This challenge has ended. Request a new one: POST /api/auth/verify/challenge")
    # A secret this server did not issue gives a message that nobody was asked to publish or sign.
    holds(_message(contributor_id, provider, purpose, secret), provider_id, proof.strip())


def _message(contributor_id: str, provider: str, purpose: Purpose, secret: str) -> str:
    digest = keyed.digest("identity-proof", purpose, provider, contributor_id, secret)
    return f"coherence-{purpose}:{contributor_id}:{digest}"


def _check_for(provider: str) -> Callable[[str, str, str], None]:
    if provider not in _CHECKS:
        raise ProofRejected(
            f"'{provider}' has no way to be verified yet. "
            f"Verifiable providers: {', '.join(sorted(_CHECKS))}"
        )
    return _CHECKS[provider]


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------

_GIST_PATH = re.compile(r"/(?:[A-Za-z0-9-]+/)?([0-9a-fA-F]{20,40})/?")


def _github(message: str, login: str, proof: str) -> None:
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
        answer = httpx.get(
            f"https://api.github.com/gists/{path.group(1)}",
            headers={"Accept": "application/vnd.github+json"},
            timeout=10,
            follow_redirects=False,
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
    if message not in lines:
        raise ProofRejected("The gist does not hold the challenge message on a line of its own")


# ---------------------------------------------------------------------------
# Wallets
# ---------------------------------------------------------------------------

_MISMATCH = "The signature is not the claimed address's signature of the challenge message"


def _ethereum(message: str, address: str, proof: str) -> None:
    try:
        from eth_account import Account
        from eth_account.messages import encode_defunct
    except ImportError as exc:
        raise ProofUnavailable("This server cannot check Ethereum signatures") from exc
    try:
        signer = Account.recover_message(encode_defunct(text=message), signature=proof)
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


def _solana(message: str, address: str, proof: str) -> None:
    from nacl.exceptions import CryptoError
    from nacl.signing import VerifyKey

    try:
        VerifyKey(_from_base58(address)).verify(message.encode(), _signature_bytes(proof))
    except (CryptoError, ValueError, TypeError) as exc:
        raise ProofRejected(_MISMATCH) from exc


_CHECKS: dict[str, Callable[[str, str, str], None]] = {
    "github": _github,
    "ethereum": _ethereum,
    "solana": _solana,
}
