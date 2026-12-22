"""An identity counts as verified only after a proof its holder alone can give."""

from __future__ import annotations

import base64
from uuid import uuid4

import httpx
import pytest
import respx
from httpx import ASGITransport, AsyncClient
from nacl.signing import SigningKey

from app.core import pending
from app.main import app
from app.services import contributor_identity_service as identities
from app.services import contributor_key_store as keys
from app.services import identity_proof_service as proofs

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


async def _challenge(who: str, provider: str) -> dict:
    answer = await _post("/api/auth/verify/challenge", contributor_id=who, provider=provider)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _prove(who: str, provider: str, provider_id: str, proof: str) -> httpx.Response:
    return await _post(
        "/api/auth/verify/proof",
        contributor_id=who, provider=provider, provider_id=provider_id, proof=proof,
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
    for echo in (challenge["challenge"], challenge["message"]):
        assert (await _prove(who, provider, provider_id, echo)).status_code == 400
    assert _verified(who) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["email", "x", "name", "bitcoin"])
async def test_a_provider_without_a_check_is_refused(who, provider) -> None:
    answer = await _post("/api/auth/verify/challenge", contributor_id=who, provider=provider)
    assert answer.status_code == 422
    assert "ethereum, github, solana" in answer.json()["detail"]
    assert (await _prove(who, provider, "someone", "anything")).status_code == 400
    assert _verified(who) == []


@pytest.mark.asyncio
async def test_solana_signature(who) -> None:
    key, other = SigningKey.generate(), SigningKey.generate()
    address = _base58(bytes(key.verify_key))
    text = (await _challenge(who, "solana"))["message"].encode()

    assert (await _prove(who, "solana", address, _base58(other.sign(text).signature))).status_code == 400
    assert (await _prove(who, "solana", address, _base58(key.sign(b"hello").signature))).status_code == 400
    assert _verified(who) == []

    good = _base58(key.sign(text).signature)
    assert (await _prove(who, "solana", address, good)).status_code == 200
    assert _verified(who) == [("solana", address)]
    assert (await _prove(who, "solana", address, good)).status_code == 400  # used once

    text = (await _challenge(who, "solana"))["message"].encode()
    as_base64 = base64.b64encode(key.sign(text).signature).decode()
    assert (await _prove(who, "solana", address, as_base64)).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["/api/auth/verify/proof", "/api/identity/verify/ethereum"])
async def test_ethereum_signature_at_both_doors(who, door) -> None:
    eth_account = pytest.importorskip("eth_account")
    from eth_account.messages import encode_defunct

    key, other = eth_account.Account.create(), eth_account.Account.create()

    async def send(signature: str, message: str) -> int:
        if door.endswith("proof"):
            return (await _prove(who, "ethereum", key.address, signature)).status_code
        return (await _post(door, contributor_id=who, address=key.address,
                            message=message, signature=signature)).status_code

    def sign(account, text: str) -> str:
        return "0x" + bytes(account.sign_message(encode_defunct(text=text)).signature).hex()

    # Genuine, and for some other purpose: no challenge asked for it.
    assert await send(sign(key, "hello"), "hello") == 400
    text = (await _challenge(who, "ethereum"))["message"]
    assert await send(sign(key, "hello"), "hello") == 400
    assert await send(sign(other, text), text) == 400
    assert await send("0x1234", text) == 400
    assert identities.get_identities(who) == []

    assert await send(sign(key, text), text) == 200
    assert _verified(who) == [("ethereum", key.address)]
    assert await send(sign(key, text), text) == 400


@pytest.mark.asyncio
async def test_github_gist_of_the_claimed_account(who) -> None:
    text = (await _challenge(who, "github"))["message"]
    address = f"https://gist.github.com/octocat/{GIST}"
    with respx.mock:
        route = respx.get(f"https://api.github.com/gists/{GIST}")
        for refused in (_gist("someone-else", text), _gist("octocat", "unrelated"),
                        _gist("octocat", text + "0"), httpx.Response(404)):
            route.mock(return_value=refused)
            assert (await _prove(who, "github", "octocat", address)).status_code == 400
        for unanswered in (httpx.Response(403), httpx.Response(302, headers={"location": "http://10.0.0.1/"})):
            route.mock(return_value=unanswered)
            assert (await _prove(who, "github", "octocat", address)).status_code == 503
        assert _verified(who) == []

        route.mock(return_value=_gist("Octocat", f"hello\n{text}\n"))
        assert (await _prove(who, "github", "octocat", address)).status_code == 200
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
    await _challenge(who, "github")
    with respx.mock(assert_all_called=False) as net:
        anything = net.route().mock(return_value=httpx.Response(200, text="x"))
        assert (await _prove(who, "github", "octocat", address)).status_code == 400
        assert not anything.called


@pytest.mark.asyncio
async def test_a_challenge_is_bound_to_its_contributor_and_expires(who, monkeypatch) -> None:
    key = SigningKey.generate()
    address = _base58(bytes(key.verify_key))
    signature = _base58(key.sign((await _challenge(who, "solana"))["message"].encode()).signature)

    await _challenge(who + "-other", "solana")
    assert (await _prove(who + "-other", "solana", address, signature)).status_code == 400

    now = pending.time.monotonic()
    monkeypatch.setattr(pending.time, "monotonic", lambda: now + proofs.CHALLENGE_SECONDS + 5)
    assert (await _prove(who, "solana", address, signature)).status_code == 400
    assert _verified(who) == []


@pytest.mark.asyncio
async def test_linking_cannot_declare_itself_verified(who) -> None:
    async def link(name: str) -> bool:
        answer = await _post("/api/identity/link", contributor_id=who, provider="github",
                             provider_id=name, verified=True)
        assert answer.status_code == 200
        return answer.json()["verified"]

    assert await link("octocat") is False
    identities.verify_identity(who, "github", "octocat")
    assert await link("octocat") is True  # linking again keeps what was proven
    assert await link("someone-else") is False
    assert _verified(who) == []
