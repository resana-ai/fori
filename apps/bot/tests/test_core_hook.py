"""Updates that come through Resana Core: the signature, one answer per update, an unknown
opening, and replies that wait until Core has recorded the update as delivered.

Core here is a stand-in: an RSA key signs as Core does (``services/bot_updates.py``) and a small
transport plays Core's token, reply and button-answer routes and Fori's public API.
"""

import asyncio
import hashlib
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from fori_bot import texts
from fori_bot.app import create_app
from fori_bot.core import CoreMessenger, CoreTokens, Hook, core_markup
from fori_bot.messenger import REMOVE, ask_contact, inline
from fori_bot.settings import BotSettings
from fori_bot.state import MemoryStore

pytestmark = pytest.mark.anyio
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISSUER = "http://core.test"
BOT = "bot:fori:bale"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class SignedHook(Hook):
    async def signing_key(self, token: str) -> Any:
        return KEY.public_key()


class World:
    def __init__(self) -> None:
        self.replies: list[dict[str, Any]] = []
        self.keys: list[str] = []
        self.answered: list[str] = []
        self.early = 0  # how many replies Core refuses as too early
        self.tokens: list[str] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/oauth/token":
            self.tokens.append(request.content.decode())
            return httpx.Response(200, json={"access_token": "t", "expires_in": 300})
        if path.startswith("/v1/public/openings/"):
            return httpx.Response(404, json={"code": "not_found"})
        if path == f"/platform/v1/connectors/{BOT}/replies":
            if self.early:
                self.early -= 1
                return httpx.Response(403, json={"type": "https://core.test/p/chat_not_reached"})
            self.replies.append(json.loads(request.content))
            self.keys.append(request.headers["Idempotency-Key"])
            return httpx.Response(202, json={"message_id": "msg_1"})
        if path == f"/platform/v1/connectors/{BOT}/callback-answers":
            self.answered.append(json.loads(request.content)["callback_query_id"])
            return httpx.Response(200, json={"ok": True})
        raise AssertionError(f"unexpected call to {path}")

    async def until(self, count: int) -> None:
        async with asyncio.timeout(5):
            while len(self.replies) < count:  # noqa: ASYNC110 - a test waiting for a mock
                await asyncio.sleep(0.01)


def settings() -> BotSettings:
    return BotSettings(
        api_url="http://api.test",
        token_url=f"{ISSUER}/oauth/token",
        core_url=ISSUER,
        core_issuer=ISSUER,
    )


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
async def http(world: World) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(world)) as client:
        yield client


@pytest.fixture
async def bot(http: httpx.AsyncClient) -> AsyncIterator[httpx.AsyncClient]:
    config = settings()
    app = create_app(config, http=http, store=MemoryStore(), hook=SignedHook(config))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bot") as client,
    ):
        yield client


def delivery(update_id: int, update: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "type": "update",
        "id": f"mupd_{update_id}",
        "connection_id": BOT,
        "org_id": None,
        "provider": "bale",
        "update_id": update_id,
        "update": {"update_id": update_id, **update},
        **changes,
    }


def signed(
    body: dict[str, Any], *, key: Any = KEY, typ: str = "resana-hook+jwt", **changes: Any
) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body, ensure_ascii=False).encode()
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "iat": now,
        "exp": now + 60,
        "sub": "resana-core",
        "aud": "fori",
        "token_type": "messenger_update",
        "purpose": "messenger.update",
        "type": body["type"],
        "org_id": body.get("org_id"),
        "delivery_id": body["id"],
        "connection_id": body.get("connection_id"),
        "update_id": body.get("update_id"),
        "body_sha256": hashlib.sha256(raw).hexdigest(),
        "jti": "rt_1",
        **changes,
    }
    token = jwt.encode(claims, key, algorithm="RS256", headers={"typ": typ, "kid": "k"})
    return raw, {"Authorization": f"Bearer {token}"}


def says(text: str) -> dict[str, Any]:
    return {"message": {"chat": {"id": 9, "type": "private"}, "text": text}}


async def post(bot: httpx.AsyncClient, raw: bytes, headers: dict[str, str]) -> httpx.Response:
    return await bot.post("/hooks/messenger", content=raw, headers=headers)


async def test_a_wrong_signature_is_refused(bot: httpx.AsyncClient, world: World) -> None:
    body = delivery(1, says("/help"))
    raw, good = signed(body)
    refused = {
        "no token": (raw, {}),
        "another key": signed(body, key=OTHER),
        "an access token": signed(body, typ="JWT"),
        "another product": signed(body, aud="moaref"),
        "another issuer": signed(body, iss="http://other.test"),
        "expired": signed(body, exp=int(time.time()) - 60),
        "not from Core": signed(body, sub="usr_1"),
        "another purpose": signed(body, purpose="webhook"),
        "a changed body": (raw + b" ", good),
        "another update": signed(body, update_id=2),
        "another bot": signed(body, connection_id="bot:fori:telegram"),
        "another company": signed(body, org_id="org_1"),
    }
    for why, (content, headers) in refused.items():
        answer = await post(bot, content, headers)
        assert answer.status_code == 401, why
    assert world.replies == []
    assert (await post(bot, raw, good)).json() == {"ok": True}
    await world.until(1)
    assert world.replies == [{"chat_id": "9", "text": texts.HELP}]


async def test_a_ping_is_only_acknowledged(bot: httpx.AsyncClient, world: World) -> None:
    raw, headers = signed({"type": "ping", "id": "mupd_p", "org_id": "org_1", "product": "fori"})
    assert (await post(bot, raw, headers)).json() == {"ok": True}
    assert world.replies == []


async def test_a_repeated_update_is_answered_once(bot: httpx.AsyncClient, world: World) -> None:
    raw, headers = signed(delivery(5, says("/help")))
    for _ in range(3):
        assert (await post(bot, raw, headers)).status_code == 200
    raw, headers = signed(delivery(6, says("/help")))
    await post(bot, raw, headers)
    await world.until(2)
    assert world.keys == [f"{BOT}:5:1", f"{BOT}:6:1"]


async def test_an_unknown_opening_is_said_plainly(bot: httpx.AsyncClient, world: World) -> None:
    raw, headers = signed(delivery(7, says("/start no-such-branch")))
    assert (await post(bot, raw, headers)).status_code == 200
    await world.until(1)
    assert [r["text"] for r in world.replies] == [texts.UNKNOWN_LINK]


async def test_a_bot_of_one_company_is_not_foris_bot(bot: httpx.AsyncClient, world: World) -> None:
    raw, headers = signed(delivery(8, says("/help"), connection_id="conn_1", org_id="org_1"))
    assert (await post(bot, raw, headers)).json() == {"ok": True, "ignored": True}
    assert world.replies == []


async def test_a_reply_waits_until_core_has_recorded_the_update(
    http: httpx.AsyncClient, world: World
) -> None:
    config = settings()
    world.early = 2
    answer = CoreMessenger(
        config, http, CoreTokens(config, http), connection_id=BOT, update_id=3, waits=(0, 0, 0)
    )
    await answer.ack("bale", "cb1")
    await answer.send("bale", "9", "سلام", inline([[("ادامه", "b:done")]]))
    await answer.send("bale", "9", "دوم")
    assert world.answered == ["cb1"]
    assert world.keys == [f"{BOT}:3:1", f"{BOT}:3:2"], "one key per reply, kept over its tries"
    assert world.replies[0]["buttons"] == [[{"text": "ادامه", "callback_data": "b:done"}]]
    assert len(world.tokens) == 1
    assert "core.connectors%3Ause" in world.tokens[0]
    world.early = 9
    with pytest.raises(httpx.HTTPStatusError):
        await answer.send("bale", "9", "never")


def test_keyboards_become_cores_fields() -> None:
    assert core_markup(None) == {}
    assert core_markup(ask_contact("شماره")) == {
        "keyboard": [[{"text": "شماره", "request_contact": True}]]
    }
    assert core_markup(REMOVE) == {"remove_keyboard": True}
