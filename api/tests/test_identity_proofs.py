"""An identity counts as verified only after a proof its holder alone can give."""

from __future__ import annotations

import base64
from uuid import uuid4

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient
from nacl.signing import SigningKey

from app.core import keyed
from app.main import app
from app.services import contributor_identity_service as identities
from app.services import contributor_key_store as keys

GIST = "0123456789abcdef0123456789abcdef"
_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _base58(data: bytes) -> str:
    number, text = int.from_bytes(data, "big"), ""
    while number:
        number, digit = divmod(number, 58)
        text = _BASE58[digit] + text
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + text


@pytest.fixture
def who() -> str:
    return f"prover-{uuid4().hex[:8]}"


async def _post(path: str, **body) -> httpx.Response:
    """Post as the contributor the body names."""
    key = keys.mint(body["contributor_id"]).raw_key
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(path, json=body, headers={"X-API-Key": key})


async def _challenge(who: str, provider: str, purpose: str = "verify") -> dict:
    answer = await _post("/api/auth/verify/challenge", contributor_id=who, provider=provider, purpose=purpose)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _prove(who: str, provider: str, provider_id: str, proof: str, challenge: dict) -> httpx.Response:
    return await _post(
        "/api/auth/verify/proof",
        contributor_id=who, provider=provider, provider_id=provider_id, proof=proof,
        secret=challenge["secret"],
    )


def _verified(who: str) -> list[tuple[str, str]]:
    return [(i["provider"], i["provider_id"]) for i in identities.get_identities(who) if i["verified"]]


def _gist(owner: str, text: str) -> httpx.Response:
    return httpx.Response(200, json={"owner": {"login": owner}, "files": {"a.txt": {"content": text}}})


@pytest.mark.asyncio
@pytest.mark.parametrize("provider,provider_id", [
    ("ethereum", "0x" + "ab" * 20),
    ("solana", _base58(bytes(SigningKey.generate().verify_key))),
    ("github", "octocat"),
])
async def test_echoing_the_challenge_proves_nothing(who, provider, provider_id) -> None:
    challenge = await _challenge(who, provider)
    for echo in (challenge["secret"], challenge["message"]):
        assert (await _prove(who, provider, provider_id, echo, challenge)).status_code == 400
    assert _verified(who) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["email", "x", "name", "bitcoin"])
async def test_a_provider_without_a_check_is_refused(who, provider) -> None:
    answer = await _post("/api/auth/verify/challenge", contributor_id=who, provider=provider)
    assert answer.status_code == 422
    assert "ethereum, github, solana" in answer.json()["detail"]
    assert (await _prove(who, provider, "someone", "anything", {"secret": "x"})).status_code == 400
    assert _verified(who) == []


@pytest.mark.asyncio
async def test_solana_signature(who) -> None:
    key, other = SigningKey.generate(), SigningKey.generate()
    address = _base58(bytes(key.verify_key))
    challenge = await _challenge(who, "solana")
    text = challenge["message"].encode()

    for signed in (other.sign(text), key.sign(b"hello")):
        assert (await _prove(who, "solana", address, _base58(signed.signature), challenge)).status_code == 400
    assert _verified(who) == []

    good = _base58(key.sign(text).signature)
    assert (await _prove(who, "solana", address, good, challenge)).status_code == 200
    assert _verified(who) == [("solana", address)]

    challenge = await _challenge(who, "solana")
    as_base64 = base64.b64encode(key.sign(challenge["message"].encode()).signature).decode()
    assert (await _prove(who, "solana", address, as_base64, challenge)).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["/api/auth/verify/proof", "/api/identity/verify/ethereum"])
async def test_ethereum_signature_at_both_doors(who, door) -> None:
    eth_account = pytest.importorskip("eth_account")
    from eth_account.messages import encode_defunct

    key, other = eth_account.Account.create(), eth_account.Account.create()

    challenge = await _challenge(who, "ethereum")
    text = challenge["message"]

    async def send(signature: str) -> int:
        if door.endswith("proof"):
            return (await _prove(who, "ethereum", key.address, signature, challenge)).status_code
        return (await _post(door, contributor_id=who, address=key.address,
                            secret=challenge["secret"], signature=signature)).status_code

    def sign(account, text: str) -> str:
        return "0x" + bytes(account.sign_message(encode_defunct(text=text)).signature).hex()

    assert await send(sign(key, "hello")) == 400  # genuine, and for some other purpose
    assert await send(sign(other, text)) == 400
    assert await send("0x1234") == 400
    assert identities.get_identities(who) == []

    assert await send(sign(key, text)) == 200
    assert _verified(who) == [("ethereum", key.address)]


@pytest.mark.asyncio
async def test_github_gist_of_the_claimed_account(who) -> None:
    challenge = await _challenge(who, "github")
    text = challenge["message"]
    address = f"https://gist.github.com/octocat/{GIST}"
    with respx.mock:
        route = respx.get(f"https://api.github.com/gists/{GIST}")
        for refused in (_gist("someone-else", text), _gist("octocat", "unrelated"),
                        _gist("octocat", text + "0"), httpx.Response(404)):
            route.mock(return_value=refused)
            assert (await _prove(who, "github", "octocat", address, challenge)).status_code == 400
        for unanswered in (httpx.Response(403), httpx.Response(302, headers={"location": "http://10.0.0.1/"})):
            route.mock(return_value=unanswered)
            assert (await _prove(who, "github", "octocat", address, challenge)).status_code == 503
        assert _verified(who) == []

        route.mock(return_value=_gist("Octocat", f"hello\n{text}\n"))
        assert (await _prove(who, "github", "octocat", address, challenge)).status_code == 200
    assert _verified(who) == [("github", "octocat")]


@pytest.mark.asyncio
@pytest.mark.parametrize("address", [
    "http://169.254.169.254/latest/meta-data",
    f"https://example.com/octocat/{GIST}",
    f"https://gist.github.com.example.com/octocat/{GIST}",
    f"https://gist.github.com@example.com/octocat/{GIST}",
    f"http://gist.github.com/octocat/{GIST}",
    f"https://gist.github.com/octocat/{GIST}/../../x",
    "https://[broken",
])
async def test_no_address_but_a_gist_is_fetched(who, address) -> None:
    challenge = await _challenge(who, "github")
    with respx.mock(assert_all_called=False) as net:
        anything = net.route().mock(return_value=httpx.Response(200, text="x"))
        assert (await _prove(who, "github", "octocat", address, challenge)).status_code == 400
        assert not anything.called


@pytest.mark.asyncio
async def test_a_challenge_serves_its_requester_its_name_and_its_purpose(who) -> None:
    key = SigningKey.generate()
    address = _base58(bytes(key.verify_key))
    challenge = await _challenge(who, "solana")
    signature = _base58(key.sign(challenge["message"].encode()).signature)

    # Someone else who sees the published proof holds no secret for it.
    for guess in ("", challenge["message"], (await _challenge(who, "solana"))["secret"]):
        refused = await _prove(who, "solana", address, signature, {"secret": guess})
        assert refused.status_code == 400
    assert (await _prove(who + "-other", "solana", address, signature, challenge)).status_code == 400
    identities.link_identity(who, "solana", address)
    recovery = await _post("/api/auth/keys/recover", contributor_id=who, provider="solana",
                           provider_id=address, proof=signature, secret=challenge["secret"])
    assert recovery.status_code == 400  # asked for to verify, not to recover
    assert _verified(who) == []

    # The challenges asked for since then do not end this one.
    assert (await _prove(who, "solana", address, signature, challenge)).status_code == 200


@pytest.mark.asyncio
async def test_a_challenge_ends_and_its_end_cannot_be_moved(who, monkeypatch) -> None:
    key = SigningKey.generate()
    address = _base58(bytes(key.verify_key))
    challenge = await _challenge(who, "solana")
    signature = _base58(key.sign(challenge["message"].encode()).signature)

    end, _, rest = challenge["secret"].partition(".")
    later = {"secret": f"{int(end) + 9999}.{rest}"}
    assert (await _prove(who, "solana", address, signature, later)).status_code == 400
    monkeypatch.setattr(keyed.time, "time", lambda: int(end))
    assert (await _prove(who, "solana", address, signature, challenge)).status_code == 400
    assert _verified(who) == []


def test_another_spelling_of_a_proven_identity_is_the_same_identity(who) -> None:
    handle = f"Octo-{who}"
    link = identities.link_identity(who, "github", handle, display_name="Mona", verified=True, metadata={"id": 1})
    assert identities.link_identity(who, "github", handle.lower()) == link
    assert identities.find_contributor_by_identity("github", handle.upper()) == who
    # A Solana address means something else in another case.
    identities.link_identity(who, "solana", "AbC", verified=True)
    assert identities.link_identity(who, "solana", "abc")["verified"] is False


@pytest.mark.asyncio
async def test_linking_cannot_declare_itself_verified(who) -> None:
    async def link(name: str) -> bool:
        answer = await _post("/api/identity/link", contributor_id=who, provider="github",
                             provider_id=name, verified=True)
        assert answer.status_code == 200
        return answer.json()["verified"]

    assert await link("octocat") is False
    identities.link_identity(who, "github", "octocat", verified=True)
    assert await link("octocat") is True  # linking again keeps what was proven
    assert await link("someone-else") is False
    assert _verified(who) == []
