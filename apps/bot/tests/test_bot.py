"""fori-bot pieces that need neither fori-api nor a messenger: the webhook's secret and channel
checks, probes and metrics, de-duplication, the per-chat limit, help and stateless buttons, and
the chat-state stores (process memory and a real Valkey).

The whole apply conversation runs against the real fori-api and a real Resana Core token in
``apps/api/tests/integration/test_bot.py``. Sending to Bale and Telegram cannot run here: their
Bot APIs are third-party services this machine cannot reach.
"""

import os
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from redis.asyncio import Redis

from fori_bot import texts
from fori_bot.api import ForiApi
from fori_bot.app import create_app
from fori_bot.flow import Flow, Reply
from fori_bot.settings import BotSettings
from fori_bot.state import MemoryStore, RedisStore, Store

pytestmark = pytest.mark.anyio

VALKEY_IMAGE = f"{os.environ.get('MIRROR', 'mirror.gcr.io')}/valkey/valkey:9-alpine"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def settings(**overrides: Any) -> BotSettings:
    values: dict[str, Any] = {
        "bale_token": "configured",
        "webhook_secret": "s3cret",
        "rate_per_minute": 5,
        **overrides,
    }
    return BotSettings(**values)


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=5) as client:
        yield client


def flow(http: httpx.AsyncClient, store: Store | None = None, **overrides: Any) -> Flow:
    config = settings(**overrides)
    return Flow(config, ForiApi(config, http), store or MemoryStore())


@pytest.fixture
async def bot(http: httpx.AsyncClient) -> AsyncIterator[httpx.AsyncClient]:
    app: FastAPI = create_app(settings(), http=http, store=MemoryStore())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bot") as client,
    ):
        yield client


async def test_the_webhook_checks_the_secret_and_the_channel(bot: httpx.AsyncClient) -> None:
    update = {"update_id": 1, "message": {"chat": {"id": 9}, "text": "/help"}}
    missing = await bot.post("/webhooks/bale", json=update)
    assert missing.status_code == 401
    wrong = await bot.post(
        "/webhooks/bale", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "x"}
    )
    assert wrong.status_code == 401
    accented = await bot.post(
        "/webhooks/bale",
        json=update,
        headers={b"X-Telegram-Bot-Api-Secret-Token": "sécret".encode()},
    )
    assert accented.status_code == 401, "a secret that is not ASCII is just a wrong one"
    unconfigured = await bot.post(
        "/webhooks/telegram", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"}
    )
    assert unconfigured.status_code == 404
    unknown = await bot.post(
        "/webhooks/eitaa", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"}
    )
    assert unknown.status_code == 422
    assert (await bot.get("/livez")).json() == {"status": "ok"}
    assert (await bot.get("/readyz")).json() == {"status": "ok"}
    assert b"fori_bot_updates_total" in (await bot.get("/metrics")).content


async def test_duplicates_the_per_chat_limit_and_help(http: httpx.AsyncClient) -> None:
    bot = flow(http)
    update = {"update_id": 5, "message": {"chat": {"id": 9}, "text": "/help"}}
    first = await bot.handle("bale", update)
    assert (first.outcome, first.chat_id, first.replies) == ("help", "9", [Reply(texts.HELP)])
    again = await bot.handle("bale", update)
    assert (again.outcome, again.replies) == ("duplicate", []), "a redelivered update counts once"
    outcomes = [
        (await bot.handle("bale", {"update_id": 100 + i, "message": {"chat": {"id": 10}}})).outcome
        for i in range(7)
    ]
    assert outcomes == ["ignored"] * 5 + ["rate_limited"] * 2
    other_chat = await bot.handle("bale", {"update_id": 200, "message": {"chat": {"id": 11}}})
    assert other_chat.outcome == "ignored", "the limit is per chat"
    assert (await bot.handle("bale", {"update_id": 201})).outcome == "ignored"
    assert (await bot.handle("telegram", {"update_id": 5})).outcome == "ignored"


async def test_start_without_a_slug_and_buttons_without_state_get_help(
    http: httpx.AsyncClient,
) -> None:
    bot = flow(http)
    started = await bot.handle("bale", {"message": {"chat": {"id": 3}, "text": "/start"}})
    assert (started.outcome, started.replies) == ("help", [Reply(texts.HELP)])
    tapped = await bot.handle(
        "bale", {"callback_query": {"id": "cb1", "data": "b:br_a", "message": {"chat": {"id": 3}}}}
    )
    assert (tapped.outcome, tapped.callback_id, tapped.replies) == (
        "help",
        "cb1",
        [Reply(texts.HELP)],
    )
    empty = await bot.handle("bale", {"message": {"chat": {"id": 3}, "sticker": {}}})
    assert (empty.outcome, empty.replies) == ("ignored", [])


async def test_a_contact_outside_the_apply_step_is_refused(http: httpx.AsyncClient) -> None:
    bot = flow(http)
    turn = await bot.handle(
        "bale",
        {
            "message": {
                "chat": {"id": 4},
                "from": {"id": 4},
                "contact": {"phone_number": "+989121234567", "user_id": 4},
            }
        },
    )
    assert turn.outcome == "contact_refused"
    assert turn.replies[0].text == texts.NOT_OWN_CONTACT
    assert turn.replies[0].keyboard is not None
    assert turn.replies[0].keyboard["keyboard"][0][0]["request_contact"] is True


@pytest.fixture(scope="module")
def valkey_url() -> Iterator[str]:
    from testcontainers.community.valkey import ValkeyContainer

    with ValkeyContainer(VALKEY_IMAGE) as valkey:
        # the server speaks the Redis protocol; redis-py knows only redis:// URLs
        yield valkey.get_connection_url().replace("valkey://", "redis://", 1)


@pytest.fixture(params=["memory", pytest.param("valkey", marks=pytest.mark.integration)])
async def store(request: pytest.FixtureRequest) -> AsyncIterator[Store]:
    if request.param == "memory":
        yield MemoryStore()
        return
    redis = Redis.from_url(request.getfixturevalue("valkey_url"))
    await redis.flushdb()
    try:
        yield RedisStore(redis)
    finally:
        await redis.aclose()


async def test_stores_keep_state_dedupe_and_count(store: Store) -> None:
    assert await store.get("bale:1") is None
    await store.put("bale:1", {"step": "name", "name": "مهدیس"})
    assert await store.get("bale:1") == {"step": "name", "name": "مهدیس"}
    await store.drop("bale:1")
    assert await store.get("bale:1") is None
    assert await store.first_time("u1", 60)
    assert not await store.first_time("u1", 60)
    assert [await store.hit("bale:1", 60) for _ in range(3)] == [1, 2, 3]
