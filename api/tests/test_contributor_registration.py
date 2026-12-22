"""Anyone gets a key for a free name; only its holder changes what is linked to it."""

from __future__ import annotations

import threading
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from nacl.encoding import RawEncoder
from nacl.signing import SigningKey

from app.core.pending import Pending, PendingFull
from app.main import app
from app.routers import contributor_identity as identity_routes
from app.services import contributor_identity_service as identities
from app.services import contributor_key_store as keys


@pytest.fixture
def who() -> str:
    return f"holder-{uuid4().hex[:8]}"


async def _send(method: str, path: str, key: str | None = None, json=None, **headers) -> httpx.Response:
    sent = {name.replace("_", "-"): value for name, value in headers.items()}
    if key:
        sent["Authorization"] = f"Bearer {key}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, path, json=json, headers=sent)


async def _onboard(name: str, key: str | None = None) -> httpx.Response:
    return await _send("POST", "/api/onboard", key, {"name": name})


# --- getting a key ---------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("path,field", [("/api/onboard", "name"), ("/api/auth/keys", "contributor_id")])
async def test_a_name_is_all_it_takes(who, path, field) -> None:
    given = await _send("POST", path, json={field: f"  {who}  "})
    assert given.status_code == 201, given.text
    assert given.json()["contributor_id"] == who

    told = await _send("GET", "/api/auth/whoami", given.json()["api_key"])
    assert told.json()["contributor_id"] == who
    assert [i["provider"] for i in identities.get_identities(who)] == ["name"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path,field", [("/api/onboard", "name"), ("/api/auth/keys", "contributor_id")])
async def test_a_held_name_gives_keys_to_its_holder_only(who, path, field) -> None:
    mine = (await _onboard(who)).json()["api_key"]
    theirs = (await _onboard(who + "-other")).json()["api_key"]

    for key in (None, theirs, "cc_forged_key"):
        refused = await _send("POST", path, key, {field: who})
        assert refused.status_code == 409
        assert "recover" in refused.json()["detail"]
    claimed = await _send("POST", path, None, {field: who}, X_Contributor_Id=who)
    assert claimed.status_code == 409

    assert (await _send("POST", path, mine, {field: who})).status_code == 201


@pytest.mark.asyncio
async def test_revoking_every_key_does_not_free_the_name(who) -> None:
    key = (await _onboard(who)).json()["api_key"]
    for row in keys.list_for(who):
        assert (await _send("DELETE", f"/api/auth/keys/{row.id}", key)).status_code == 204
    assert (await _onboard(who)).status_code == 409


@pytest.mark.asyncio
async def test_an_operator_can_give_a_key_for_a_held_name(who) -> None:
    from app.middleware.auth import _current_admin_key

    await _onboard(who)
    body = {"contributor_id": who}
    assert (await _send("POST", "/api/auth/keys", json=body, X_Admin_Key="wrong")).status_code == 401
    given = await _send("POST", "/api/auth/keys", json=body, X_Admin_Key=_current_admin_key())
    assert given.status_code == 201


def test_two_callers_at_once_cannot_both_be_first(who) -> None:
    start, given, refused = threading.Barrier(6), [], []

    def ask() -> None:
        start.wait()
        try:
            given.append(keys.mint(who, only_first=True))
        except keys.NameHeld:
            refused.append(who)

    callers = [threading.Thread(target=ask) for _ in range(6)]
    [c.start() for c in callers]
    [c.join() for c in callers]
    assert len(given) == len(keys.list_for(who)) == 1
    assert len(refused) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["", "   ", "a/b", "..", "two\nlines", "x" * 81])
async def test_a_name_that_cannot_be_an_address_is_refused(name) -> None:
    assert (await _onboard(name)).status_code == 422


@pytest.mark.asyncio
async def test_a_key_for_any_name_travels_in_a_header() -> None:
    name = f"Zoë 山 {uuid4().hex[:6]}"
    key = (await _onboard(name)).json()["api_key"]
    assert key.isascii() and " " not in key
    linked = await _send("POST", "/api/identity/link", key,
                         {"contributor_id": name, "provider": "github", "provider_id": "zoe"})
    assert linked.status_code == 200, linked.text


# --- changing links ----------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,body", [
    ("POST", "/api/identity/link", {"provider": "github", "provider_id": "octocat"}),
    ("DELETE", "/api/identity/{who}/name", None),
    ("POST", "/api/identity/verify/github?contributor_id={who}", None),
    ("POST", "/api/identity/verify/ethereum", {"address": "0x0", "signature": "0x0"}),
    ("POST", "/api/auth/verify/proof", {"provider": "github", "provider_id": "octocat", "proof": "x"}),
    ("POST", "/api/identity/claim",
     {"public_key_hex": "00", "claim_signature": "00", "claim_payload": {}}),
])
async def test_every_change_needs_the_contributors_own_key(who, method, path, body) -> None:
    await _onboard(who)
    other = (await _onboard(who + "-other")).json()["api_key"]
    before = identities.get_identities(who)
    path = path.format(who=who)
    body = body and {"contributor_id": who, **body}

    nobody = await _send(method, path, json=body, X_Contributor_Id=who)
    assert nobody.status_code == 401
    assert "/api/onboard" in nobody.json()["detail"]
    assert (await _send(method, path, other, body)).status_code == 403
    assert identities.get_identities(who) == before


@pytest.mark.asyncio
async def test_the_holder_links_and_unlinks_with_either_header(who) -> None:
    key = (await _onboard(who)).json()["api_key"]
    body = {"contributor_id": who, "provider": "github", "provider_id": "octocat"}
    assert (await _send("POST", "/api/identity/link", json=body, X_API_Key=key)).status_code == 200
    assert (await _send("DELETE", f"/api/identity/{who}/github", key)).status_code == 200
    assert (await _send("DELETE", f"/api/identity/{who}/github", key)).status_code == 404


def test_a_proven_link_is_found_before_an_earlier_claim(who) -> None:
    handle = f"gh-{uuid4().hex[:8]}"
    identities.link_identity(who + "-claims", "github", handle)
    identities.link_identity(who + "-later", "github", handle)
    assert identities.find_contributor_by_identity("github", handle) == who + "-claims"
    identities.link_identity(who + "-claims", "github", handle)  # said again, still the first
    assert identities.find_contributor_by_identity("github", handle) == who + "-claims"
    identities.verify_identity(who, "github", handle)
    assert identities.find_contributor_by_identity("github", handle) == who


# --- recovering a key ----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_lost_key_is_replaced_by_proving_a_linked_identity(who) -> None:
    from tests.test_identity_proofs import _base58

    wallet, stranger = SigningKey.generate(), SigningKey.generate()
    address, foreign = (_base58(k.verify_key.encode(RawEncoder)) for k in (wallet, stranger))
    key = (await _onboard(who)).json()["api_key"]
    linked = {"contributor_id": who, "provider": "solana", "provider_id": address}
    assert (await _send("POST", "/api/identity/link", key, linked)).status_code == 200

    challenge = await _send("POST", "/api/auth/verify/challenge", json=linked)
    text = challenge.json()["message"].encode()

    async def recover(address: str, wallet: SigningKey) -> httpx.Response:
        proof = _base58(wallet.sign(text).signature)
        return await _send("POST", "/api/auth/keys/recover",
                           json={**linked, "provider_id": address, "proof": proof})

    assert (await recover(foreign, stranger)).status_code == 403  # proven, but not linked
    assert (await recover(address, stranger)).status_code == 400  # linked, but not proven
    recovered = await recover(address, wallet)
    assert recovered.status_code == 201, recovered.text
    told = await _send("GET", "/api/auth/whoami", recovered.json()["api_key"])
    assert told.json()["contributor_id"] == who


# --- signing in with GitHub ------------------------------------------------------


@pytest.mark.asyncio
async def test_a_github_sign_in_is_bound_to_who_started_it(who, monkeypatch) -> None:
    monkeypatch.setattr(identity_routes, "_get_oauth_config",
                        lambda provider: {"client_id": "id", "client_secret": "secret"})
    key = (await _onboard(who)).json()["api_key"]
    started = await _send("POST", f"/api/identity/verify/github?contributor_id={who}", key)
    state = httpx.URL(started.json()["redirect_url"]).params["state"]
    assert who not in state

    for forged in ("", who, state + "x"):
        answer = await _send("GET", f"/api/identity/callback/github?code=c&state={forged}")
        assert answer.status_code == 400
    assert identity_routes._github_sign_ins.take(state) == who


# --- the store behind challenges and sign-ins --------------------------------------


def test_pending_ends_is_bounded_and_is_taken_once(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr("app.core.pending.time.monotonic", lambda: now[0])
    held: Pending[str, str] = Pending(seconds=10, limit=2)
    held.put("a", "1")
    held.put("b", "2")
    with pytest.raises(PendingFull):
        held.put("c", "3")
    held.put("a", "4")  # replacing needs no room
    assert held.take("a", expected="1") is None
    assert held.take("a", expected="4") == "4"
    assert held.take("a") is None
    now[0] = 11
    assert held.get("b") is None
    held.put("c", "3")
    held.put("d", "5")
