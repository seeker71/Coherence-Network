"""Linking a GitHub account by signing in there (OAuth).

Three steps, because two different people could be at the two ends:

1. ``start``: a contributor, known by their key, gets an address at GitHub.
2. ``receive``: GitHub sends a browser back. What it says about the account is
   kept here under a one-time id that only this browser is told.
3. ``finish``: the contributor who started brings that id, with their key again.

Someone who sends their own sign-in address to another person therefore never
gets that person's account linked: the id arrives in the wrong browser.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any, NamedTuple
from urllib.parse import urlencode

import httpx

from app.core import keyed
from app.core.pending import Pending
from app.services import contributor_identity_service
from app.services.config_service import get_api_base, get_config

logger = logging.getLogger(__name__)

SIGN_IN_SECONDS = 600


class NotConfigured(Exception):
    """This server has no GitHub OAuth application."""


class SignInEnded(Exception):
    """The sign-in was finished, took too long, or was never started."""


class StartedBySomeoneElse(Exception):
    """The key belongs to a different contributor than the one who started."""


class GitHubUnavailable(Exception):
    """GitHub did not answer as expected."""


class _Account(NamedTuple):
    contributor_id: str
    user: dict[str, Any]


# Each entry took a completed sign-in at GitHub, so a caller cannot fill this at will.
_received: Pending[str, _Account] = Pending(SIGN_IN_SECONDS)


def _credentials() -> dict[str, str]:
    oauth = get_config().get("oauth", {}).get("github", {})
    found = {name: oauth.get(name) or "" for name in ("client_id", "client_secret")}
    if not all(found.values()):
        raise NotConfigured
    return found


def start(contributor_id: str) -> str:
    """Return the address at GitHub where the contributor signs in."""
    client_id = _credentials()["client_id"]
    return "https://github.com/login/oauth/authorize?" + urlencode({
        "client_id": client_id,
        "scope": "read:user",
        "state": _state_for(contributor_id, keyed.end_after(SIGN_IN_SECONDS)),
        "redirect_uri": f"{get_api_base()}/api/identity/callback/github",
    })


def receive(code: str, state: str) -> str:
    """Ask GitHub who signed in and return the id that finishes this sign-in."""
    credentials = _credentials()
    end, _, rest = state.partition(".")
    contributor_id = rest.partition(".")[2]
    if not keyed.is_open(end) or not secrets.compare_digest(
        state.encode(), _state_for(contributor_id, end).encode()
    ):
        raise SignInEnded
    sign_in = secrets.token_urlsafe(32)
    _received.add(sign_in, _Account(contributor_id, _signed_in_user(credentials, code)))
    return sign_in


def finish(sign_in: str, contributor_id: str) -> dict:
    """Link the account as verified, for the contributor who started."""
    account = _received.take(sign_in)
    if account is None:
        raise SignInEnded
    if account.contributor_id != contributor_id:
        raise StartedBySomeoneElse
    user = account.user
    return contributor_identity_service.link_identity(
        contributor_id,
        "github",
        user["login"],
        display_name=user.get("name"),
        avatar_url=user.get("avatar_url"),
        verified=True,
        metadata={"profile_url": user.get("html_url"), "github_id": user.get("id")},
    )


def _state_for(contributor_id: str, end: str) -> str:
    """What GitHub hands back with the browser: who started and until when, made here."""
    return f"{end}.{keyed.digest('github-sign-in', end, contributor_id)}.{contributor_id}"


def _signed_in_user(credentials: dict[str, str], code: str) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=10, headers={"Accept": "application/json"}) as github:
            granted = github.post(
                "https://github.com/login/oauth/access_token", json={**credentials, "code": code}
            )
            granted.raise_for_status()
            token = granted.json()["access_token"]
            answer = github.get(
                "https://api.github.com/user", headers={"Authorization": f"Bearer {token}"}
            )
            answer.raise_for_status()
            user = answer.json()
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        logger.warning("GitHub sign-in failed: %s", type(exc).__name__)
        raise GitHubUnavailable from exc
    if not isinstance(user, dict) or not user.get("login"):
        raise GitHubUnavailable
    return user
