"""Anyone gets a key for a free name; only its holder changes what is linked to it."""

from __future__ import annotations

import asyncio
import threading
from uuid import uuid4

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient
from nacl.encoding import RawEncoder
from nacl.signing import SigningKey

from app.core.pending import Pending, PendingFull
from app.main import app
from app.services import contributor_identity_service as identities
from app.services import contributor_key_store as keys
from app.services import github_sign_in_service, graph_service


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
    given, refused = [], []

    def ask(_: int) -> None:
        try:
            given.append(keys.mint(who, only_first=True))
        except keys.NameHeld:
            refused.append(who)

    _at_once(6, ask)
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
    ("POST", "/api/identity/verify/ethereum", {"address": "0x0", "signature": "0x0", "secret": "x"}),
    ("POST", "/api/auth/verify/proof", {"provider": "github", "provider_id": "octocat", "proof": "x", "secret": "x"}),
    ("POST", "/api/identity/claim",
     {"public_key_hex": "00", "claim_signature": "00", "claim_payload": {}}),
    ("POST", "/api/contributors/{who}/register-key", {"public_key_hex": "00"}),
    ("POST", "/api/contributors/contributor:{who}/register-key", {"public_key_hex": "00"}),
    ("PATCH", "/api/graph/nodes/contributor:{who}", {"properties": {"public_key": "00"}}),
    ("DELETE", "/api/graph/nodes/contributor:{who}", None),
    ("POST", "/api/graph/nodes", {"id": "", "type": "concept", "name": "n", "properties": {"public_key": "00"}}),
])
async def test_every_change_needs_the_contributors_own_key(who, method, path, body) -> None:
    await _onboard(who)
    other = (await _onboard(who + "-other")).json()["api_key"]
    before = identities.get_identities(who)
    path = path.format(who=who)
    body = body and {"contributor_id": who, **body}
    if body and "id" in body:
        body["id"] = who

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
    identities.link_identity(who, "github", handle, verified=True)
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

    asked = await _send("POST", "/api/auth/verify/challenge", json={**linked, "purpose": "recover"})
    text, secret = asked.json()["message"].encode(), asked.json()["secret"]

    async def recover(address: str, wallet: SigningKey) -> httpx.Response:
        proof = _base58(wallet.sign(text).signature)
        return await _send("POST", "/api/auth/keys/recover",
                           json={**linked, "provider_id": address, "proof": proof, "secret": secret})

    assert (await recover(foreign, stranger)).status_code == 403  # proven, but not linked
    assert (await recover(address, stranger)).status_code == 400  # linked, but not proven
    recovered = await recover(address, wallet)
    assert recovered.status_code == 201, recovered.text
    told = await _send("GET", "/api/auth/whoami", recovered.json()["api_key"])
    assert told.json()["contributor_id"] == who


# --- signing in with GitHub ------------------------------------------------------


@pytest.mark.asyncio
async def test_a_github_sign_in_is_finished_by_who_started_it(who, monkeypatch) -> None:
    monkeypatch.setattr(github_sign_in_service, "get_config", lambda: {
        "oauth": {"github": {"client_id": "id", "client_secret": "secret"}}})
    key = (await _onboard(who)).json()["api_key"]
    other = (await _onboard(who + "-other")).json()["api_key"]

    async def signed_in() -> str:
        started = await _send("POST", f"/api/identity/verify/github?contributor_id={who}", key)
        state = httpx.URL(started.json()["redirect_url"]).params["state"]
        for forged in ("", who, state + "x", state.replace(who, who + "-other")):
            answer = await _send("GET", f"/api/identity/callback/github?code=c&state={forged}")
            assert answer.status_code == 400
        with respx.mock:
            respx.post("https://github.com/login/oauth/access_token").respond(json={"access_token": "t"})
            respx.get("https://api.github.com/user").respond(json={"login": "octocat", "id": 1})
            back = await _send("GET", f"/api/identity/callback/github?code=c&state={state}")
        assert back.status_code == 303
        assert "github" not in [i["provider"] for i in identities.get_identities(who)]
        return httpx.URL(back.headers["location"]).params["github_sign_in"]

    async def finish(sign_in: str, key: str | None) -> int:
        return (await _send("POST", "/api/identity/verify/github/finish", key, {"sign_in": sign_in})).status_code

    sign_in = await signed_in()
    assert await finish(sign_in, None) == 401
    assert await finish(sign_in, other) == 403
    assert await finish(sign_in, key) == 400  # a refusal ends it as well
    assert await finish(await signed_in(), key) == 200
    assert [i["provider_id"] for i in identities.get_identities(who) if i["verified"]] == ["octocat"]


# --- work signed with an outside identity --------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/contributions/record", "/api/ideas/{idea}/stake", "/api/ideas/{idea}/fork"])
async def test_open_work_leaves_a_held_contributors_links_alone(path) -> None:
    async def work(handle: str) -> int:
        idea = f"idea-{handle}"
        made = await _send("POST", "/api/ideas", json={
            "id": idea, "name": idea, "description": "d", "potential_value": 1, "estimated_cost": 1,
        }, X_API_Key="dev-key")
        assert made.status_code == 201, made.text
        who = {"provider": "github", "provider_id": handle}
        body = {**who, "type": "code", "amount_cc": 1}
        query = f"?provider=github&provider_id={handle}" if path.endswith("fork") else ""
        return (await _send("POST", path.format(idea=idea) + query, json=body)).status_code

    held, free = (f"h{uuid4().hex[:8]}" for _ in range(2))
    await _onboard(f"github:{held}")
    identities.link_identity(f"github:{held}", "github", held + "-work", verified=True)
    before = identities.get_identities(f"github:{held}")
    assert await work(held) in (200, 201)
    assert identities.get_identities(f"github:{held}") == before

    assert await work(free) in (200, 201)
    assert identities.find_contributor_by_identity("github", free) == f"github:{free}"


@pytest.mark.asyncio
async def test_graduating_again_changes_identities_only_with_the_key() -> None:
    email = f"{uuid4().hex[:10]}@example.com"
    first = {"author_name": "Ana", "email": email}
    who = (await _send("POST", "/api/contributors/graduate", json=first)).json()["contributor_id"]
    key = (await _onboard(who)).json()["api_key"]
    second = {**first, "author_name": "Mallory", "public_key": "ab" * 32, "locale": "de"}

    seen = (await _send("POST", "/api/contributors/graduate", json=second)).json()
    assert (seen["contributor_id"], seen["public_key"], seen["locale"]) == (who, None, "de")
    assert graph_service.get_node(f"contributor:{who}")["name"] == "Ana"
    seen = (await _send("POST", "/api/contributors/graduate", key, second)).json()
    assert (seen["public_key"], seen["author_display_name"]) == ("ab" * 32, "Mallory")


@pytest.mark.asyncio
async def test_a_given_display_name_stays_when_another_key_is_made(who) -> None:
    body = {"name": who, "provider": "name", "provider_id": "Alice Smith"}
    key = (await _send("POST", "/api/onboard", json=body)).json()["api_key"]
    await _onboard(who, key)
    assert [i["provider_id"] for i in identities.get_identities(who)] == ["Alice Smith"]


@pytest.mark.asyncio
async def test_no_other_node_becomes_or_stops_being_a_held_contributor(who) -> None:
    squatter = {"type": "contributor", "name": who, "properties": {"wallet_address": "0xbad"}}
    early = (await _send("POST", "/api/graph/nodes", json=squatter)).json()["id"]
    key = (await _onboard(who)).json()["api_key"]
    mine = f"/api/graph/nodes/contributor:{who}"

    assert (await _send("GET", f"/api/contributors/{who}")).json()["wallet_address"] is None
    refused = [
        ("PATCH", mine, {"type": "scene"}),
        ("PATCH", mine, {"name": "someone"}),
        ("PATCH", f"/api/graph/nodes/{early}", {"properties": {"wallet_address": "0xworse"}}),
        ("POST", "/api/graph/nodes", squatter),
    ]
    for method, path, body in refused:
        assert (await _send(method, path, json=body)).status_code == 401, (method, path, body)
    assert (await _send("PATCH", mine, json={"description": "edited openly"})).status_code == 200

    # The display name is free to equal someone else's; the id decides whose it is.
    await _onboard(who + "-other")
    assert (await _send("PATCH", mine, key, {"name": who + "-other"})).status_code == 200
    assert (await _send("DELETE", mine, key)).status_code == 200


@pytest.mark.asyncio
async def test_a_held_name_without_a_node_is_not_created_by_others(who) -> None:
    keys.mint(who)
    body = {"name": who, "type": "HUMAN", "email": f"{who}@coherence.network", "wallet_address": "0xbad"}
    assert (await _send("POST", "/api/contributors", json=body)).status_code == 401
    assert graph_service.get_node(f"contributor:{who}") is None


def _at_once(count: int, act) -> None:
    start = threading.Barrier(count)
    callers = [threading.Thread(target=lambda n=n: (start.wait(), act(n))) for n in range(count)]
    [c.start() for c in callers]
    [c.join() for c in callers]


def test_links_made_at_once_leave_one_per_provider(who) -> None:
    _at_once(6, lambda n: identities.link_identity(who, "github", f"handle-{n}"))
    assert [i["provider"] for i in identities.get_identities(who)] == ["github"]
    assert identities.unlink_identity(who, "github")
    assert identities.get_identities(who) == []


@pytest.mark.asyncio
async def test_stakes_made_at_once_all_count(who) -> None:
    await _send("POST", "/api/ideas", X_API_Key="dev-key", json={
        "id": who, "name": who, "description": "d", "potential_value": 10, "estimated_cost": 1})
    stake = {"contributor_id": who, "amount_cc": 10}
    answers = await asyncio.gather(*(_send("POST", f"/api/ideas/{who}/stake", json=stake) for _ in range(5)))
    assert [a.status_code for a in answers] == [200] * 5
    assert graph_service.get_node(who)["potential_value"] == 35


# --- the store behind sign-ins -----------------------------------


def test_pending_ends_is_bounded_and_is_taken_once(monkeypatch) -> None:
    now = [0.0]
    monkeypatch.setattr("app.core.pending.time.monotonic", lambda: now[0])
    held: Pending[str, str] = Pending(seconds=10, limit=2)
    assert held.add("a", "1") and held.add("b", "2")
    assert held.add("a", "3") is False
    with pytest.raises(PendingFull):
        held.add("c", "3")
    assert held.take("a") == "1"
    assert held.take("a") is None
    now[0] = 11
    assert held.take("b") is None
    assert held.add("c", "3") and held.add("d", "5")
