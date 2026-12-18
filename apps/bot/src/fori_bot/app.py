"""The webhook service, probes and metrics. Updates come in one of two ways:

- ``POST /hooks/messenger``: from Resana Core, signed (``fori_bot.core``). Core holds the tokens.
- ``POST /webhooks/{bale|telegram}``: straight from the messenger, with the shared secret header
  Bale and Telegram send (``X-Telegram-Bot-Api-Secret-Token``) and the bot's own tokens.
"""

import asyncio
import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import httpx
import structlog
from fastapi import FastAPI, Header, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from redis.asyncio import Redis

from fori_bot.api import ForiApi
from fori_bot.core import PROVIDERS, CoreMessenger, CoreTokens, Hook, HookError, connection_of
from fori_bot.flow import Flow
from fori_bot.messenger import Messenger
from fori_bot.settings import BotSettings, get_settings
from fori_bot.state import MemoryStore, RedisStore, Store
from fori_common.body_limit import BodyLimit

log = structlog.get_logger()
CLOSE_WAIT_SECONDS = 10
UPDATES = Counter("fori_bot_updates_total", "Messenger updates", ["channel", "outcome"])


def create_app(
    settings: BotSettings | None = None,
    http: httpx.AsyncClient | None = None,
    store: Store | None = None,
    hook: Hook | None = None,
) -> FastAPI:
    config = settings or get_settings()
    core_hook = hook or Hook(config)
    running: set[asyncio.Task[None]] = set()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = http or httpx.AsyncClient(timeout=10)
        chats: Store = store or (
            RedisStore(Redis.from_url(config.redis_url)) if config.redis_url else MemoryStore()
        )
        app.state.http = client
        app.state.flow = Flow(config, ForiApi(config, client), chats)
        app.state.messenger = Messenger(config, client)
        app.state.core_tokens = CoreTokens(config, client)
        try:
            yield
        finally:
            if running:
                await asyncio.wait(running, timeout=CLOSE_WAIT_SECONDS)
            if http is None:
                await client.aclose()

    app = FastAPI(title="fori-bot", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(BodyLimit)

    @app.post("/webhooks/{channel}")
    async def webhook(
        channel: Literal["bale", "telegram"],
        request: Request,
        secret_header: Annotated[
            str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")
        ] = None,
    ) -> dict[str, Any]:
        given = secret_header or ""
        # as bytes: compare_digest refuses str with non-ASCII characters (a TypeError, a 500)
        expected = config.webhook_secret.get_secret_value()
        if not hmac.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="bad secret")
        flow: Flow = request.app.state.flow
        messenger: Messenger = request.app.state.messenger
        if not messenger.enabled(channel):
            raise HTTPException(status_code=404, detail="channel not configured")
        turn = await flow.handle(channel, await request.json())
        await flow.deliver(channel, turn, messenger)
        UPDATES.labels(channel, turn.outcome).inc()
        return {"ok": True}

    async def converse(delivery: dict[str, Any]) -> None:
        channel = str(delivery["provider"])
        flow: Flow = app.state.flow
        answer = CoreMessenger(
            config,
            app.state.http,
            app.state.core_tokens,
            connection_id=str(delivery["connection_id"]),
            update_id=int(delivery["update_id"]),
        )
        try:
            turn = await flow.handle(channel, delivery["update"])
            await flow.deliver(channel, turn, answer)
        except Exception:
            log.exception("bot_update_failed", channel=channel, delivery=delivery["id"])
            UPDATES.labels(channel, "failed").inc()
            return
        UPDATES.labels(channel, turn.outcome).inc()

    @app.post("/hooks/messenger")
    async def core_messenger_hook(
        request: Request, authorization: Annotated[str | None, Header()] = None
    ) -> dict[str, Any]:
        try:
            delivery = await core_hook.verify(authorization, await request.body())
        except HookError as exc:
            log.warning("bot_hook_refused", reason=str(exc))
            raise HTTPException(status_code=401, detail="bad signature") from None
        if delivery["type"] != "update":  # a ping, or a kind this version does not know
            return {"ok": True}
        channel = str(delivery.get("provider"))
        # Fori has one bot per messenger; a bot of one company would mix up its chats
        if (
            channel not in PROVIDERS
            or delivery["connection_id"] != connection_of(channel)
            or not isinstance(delivery.get("update"), dict)
        ):
            return {"ok": True, "ignored": True}
        # Core takes a reply only after this answer, so the conversation runs after it
        task = asyncio.create_task(converse(delivery))
        running.add(task)
        task.add_done_callback(running.discard)
        return {"ok": True}

    @app.get("/livez")
    async def livez() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
