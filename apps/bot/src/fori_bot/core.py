"""The bot through Resana Core: Core holds the Bale and Telegram tokens, receives the updates of
Fori's one bot per messenger and posts each to ``POST /hooks/messenger``, signed with a
``resana-hook+jwt`` for audience ``fori``.

- ``Hook.verify`` checks the token against Core's keys, the body's SHA-256 against the
  ``body_sha256`` claim, and what the body says against the other claims.
- ``CoreMessenger`` answers through ``/connectors/{id}/replies`` and ``/callback-answers`` with
  the bot's service token. It has the same ``send`` and ``ack`` as ``Messenger``, so the
  conversation does not know the difference.

Core records an update as delivered only after the hook has answered, and takes a reply only to a
delivered update. So the hook answers first, and a reply that is too early is tried again.
"""

import asyncio
import hashlib
import hmac
import json
import time
from typing import Any

import httpx
import jwt
import structlog

from fori_bot.messenger import Keyboard
from fori_bot.settings import BotSettings

log = structlog.get_logger()

PRODUCT = "fori"
PROVIDERS = ("bale", "telegram")
HOOK_TOKEN_TYPE = "resana-hook+jwt"  # noqa: S105 - a JWT header type, not a secret
CORE_SUBJECT = "resana-core"
PURPOSE = "messenger.update"
TOKEN_TYPE = "messenger_update"  # noqa: S105 - a claim value, not a secret
# Core's answers while it has not yet recorded the update as delivered
TOO_EARLY = ("update_not_found", "callback_not_found", "chat_not_reached")
WAITS = (0.3, 0.7, 1.5, 3.0, 6.0, 12.0, 24.0)


class HookError(Exception):
    """The delivery is not one Core signed for Fori."""


def connection_of(provider: str) -> str:
    """The id Core gives Fori's own bot: one per messenger, for every company."""
    return f"bot:{PRODUCT}:{provider}"


def check_delivery(header: dict[str, Any], claims: dict[str, Any], body: bytes) -> dict[str, Any]:
    """The delivery, once the verified token's claims and the exact bytes received agree."""
    if str(header.get("typ", "")).lower() != HOOK_TOKEN_TYPE:
        raise HookError("typ")
    if (claims.get("sub"), claims.get("token_type"), claims.get("purpose")) != (
        CORE_SUBJECT,
        TOKEN_TYPE,
        PURPOSE,
    ):
        raise HookError("claims")
    digest = hashlib.sha256(body).hexdigest()
    if not hmac.compare_digest(str(claims.get("body_sha256", "")).encode(), digest.encode()):
        raise HookError("body_sha256")
    try:
        delivery = json.loads(body)
    except ValueError:
        raise HookError("json") from None
    if not isinstance(delivery, dict):
        raise HookError("json")
    kind = delivery.get("type")
    same = {"id": "delivery_id", "type": "type"}
    if kind == "update":
        same |= {"connection_id": "connection_id", "update_id": "update_id"}
    if any(delivery.get(f) is None or delivery[f] != claims.get(c) for f, c in same.items()):
        raise HookError("mismatch")
    if delivery.get("org_id") != claims.get("org_id"):  # both empty for Fori's own bot
        raise HookError("mismatch")
    return delivery


class Hook:
    def __init__(self, settings: BotSettings) -> None:
        self._issuer = settings.core_issuer.rstrip("/")
        self._keys = jwt.PyJWKClient(settings.core_jwks_url, cache_keys=True, lifespan=300)

    async def signing_key(self, token: str) -> Any:
        return (await asyncio.to_thread(self._keys.get_signing_key_from_jwt, token)).key

    async def verify(self, authorization: str | None, body: bytes) -> dict[str, Any]:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HookError("missing")
        try:
            header = jwt.get_unverified_header(token)
            if str(header.get("typ", "")).lower() != HOOK_TOKEN_TYPE:
                raise HookError("typ")
            claims: dict[str, Any] = jwt.decode(
                token,
                await self.signing_key(token),
                algorithms=["RS256", "ES256"],
                audience=PRODUCT,
                issuer=self._issuer,
                options={"require": ["exp", "iss", "aud", "jti", "body_sha256"]},
            )
        except (jwt.PyJWTError, jwt.PyJWKClientError) as exc:
            raise HookError(type(exc).__name__) from exc
        return check_delivery(header, claims, body)


def _too_early(response: httpx.Response) -> bool:
    if response.status_code not in (403, 404):
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and str(body.get("type", "")).endswith(TOO_EARLY)


def core_markup(keyboard: Keyboard | None) -> dict[str, Any]:
    """The conversation's Bot API markup as the fields of Core's reply."""
    if keyboard is None:
        return {}
    if "inline_keyboard" in keyboard:
        return {"buttons": keyboard["inline_keyboard"]}
    if "keyboard" in keyboard:
        return {"keyboard": keyboard["keyboard"]}
    return {"remove_keyboard": True}


class CoreTokens:
    """The bot's service token for Core's Platform API (scope ``core.connectors:use``)."""

    def __init__(self, settings: BotSettings, http: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http
        self._token = ""
        self._expires = 0.0

    async def bearer(self) -> str:
        if not self._token or time.monotonic() > self._expires:
            response = await self._http.post(
                self._settings.token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._settings.client_id,
                    "client_secret": self._settings.client_secret.get_secret_value(),
                    "scope": "platform core.connectors:use",
                },
            )
            response.raise_for_status()
            body = response.json()
            self._token = str(body["access_token"])
            self._expires = time.monotonic() + max(30, int(body.get("expires_in", 300)) - 60)
        return self._token


class CoreMessenger:
    """Answers one update. Every reply has a key made of the update and its place in the turn, so
    a second try of the same reply is sent once."""

    def __init__(
        self,
        settings: BotSettings,
        http: httpx.AsyncClient,
        tokens: CoreTokens,
        *,
        connection_id: str,
        update_id: int,
        waits: tuple[float, ...] = WAITS,
    ) -> None:
        base = settings.core_url.rstrip("/")
        self._url = f"{base}/platform/v1/connectors/{connection_id}"
        self._http = http
        self._tokens = tokens
        self._key = f"{connection_id}:{update_id}"
        self._waits = waits
        self._sent = 0

    async def _post(self, path: str, body: dict[str, Any], key: str) -> None:
        for wait in (*self._waits, None):
            try:
                response = await self._http.post(
                    f"{self._url}/{path}",
                    json=body,
                    headers={
                        "Authorization": f"Bearer {await self._tokens.bearer()}",
                        "Idempotency-Key": key,
                    },
                )
            except httpx.TransportError:
                if wait is None:
                    raise
            else:
                again = response.status_code >= 500 or _too_early(response)
                if not again or wait is None:
                    response.raise_for_status()
                    return
            await asyncio.sleep(wait)

    async def send(
        self, channel: str, chat_id: str, text: str, keyboard: Keyboard | None = None
    ) -> None:
        del channel  # the connection is of one messenger
        self._sent += 1
        await self._post(
            "replies",
            {"chat_id": chat_id, "text": text, **core_markup(keyboard)},
            f"{self._key}:{self._sent}",
        )

    async def ack(self, channel: str, callback_id: str, text: str | None = None) -> None:
        """Stop the button's spinner. A late answer is only a spinner, so it never stops the
        replies after it."""
        del channel
        body = {"callback_query_id": callback_id, **({"text": text} if text else {})}
        try:
            await self._post("callback-answers", body, f"{self._key}:ack")
        except httpx.HTTPError as exc:
            log.warning("bot_button_answer_failed", error=type(exc).__name__)
