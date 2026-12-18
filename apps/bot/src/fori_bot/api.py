"""fori-api's public endpoints, called with the bot's service token (scope ``fori.public:bot``).

The bot sends ``X-Fori-Chat`` so the API rate-limits per chat instead of per bot address.
"""

import re
import time
import uuid
from typing import Any
from urllib.parse import quote

import httpx

from fori_bot.settings import BotSettings


class ApiError(Exception):
    def __init__(self, status: int, code: str, body: dict[str, Any]) -> None:
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code
        self.body = body


def _seg(value: object) -> str:
    """One identifier inside an address: a link's code, never another address."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9_-][A-Za-z0-9_.:-]{0,254}", value
    ):
        raise ApiError(404, "not-found", {})
    return quote(value, safe="")


class ForiApi:
    def __init__(self, settings: BotSettings, http: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http
        self._token: str | None = None
        self._expires = 0.0

    async def _bearer(self) -> str:
        if self._token is None or time.monotonic() > self._expires:
            response = await self._http.post(
                self._settings.token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._settings.client_id,
                    "client_secret": self._settings.client_secret.get_secret_value(),
                    "scope": "fori.public:bot",
                },
            )
            response.raise_for_status()
            body = response.json()
            self._token = str(body["access_token"])
            self._expires = time.monotonic() + max(60, int(body.get("expires_in", 300)) - 60)
        return self._token

    async def call(
        self,
        method: str,
        path: str,
        *,
        chat: str,
        json: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {await self._bearer()}", "X-Fori-Chat": chat}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        response = await self._http.request(
            method,
            f"{self._settings.api_url.rstrip('/')}/v1/public{path}",
            json=json,
            headers=headers,
        )
        body: dict[str, Any] = response.json() if response.content else {}
        if response.status_code >= 400:
            raise ApiError(response.status_code, str(body.get("code", "error")), body)
        return body

    async def opening(self, slug: str, *, chat: str) -> dict[str, Any]:
        return await self.call("GET", f"/openings/{_seg(slug)}", chat=chat)

    async def contact(self, channel: str, chat_id: str, phone: str, *, chat: str) -> str:
        body = await self.call(
            "POST",
            "/otp/contact",
            chat=chat,
            json={"channel": channel, "chat_id": chat_id, "phone": phone},
        )
        return str(body["otp_verification"])

    async def start_session(self, slug: str, channel: str, *, chat: str) -> str:
        body = await self.call(
            "POST", "/apply-sessions", chat=chat, json={"slug": slug, "channel": channel}
        )
        return str(body["id"])

    async def submit(
        self, payload: dict[str, Any], *, chat: str, key: str | None = None
    ) -> dict[str, Any]:
        return await self.call(
            "POST",
            "/applications",
            chat=chat,
            json=payload,
            idempotency_key=key or str(uuid.uuid4()),
        )

    async def book(self, token: str, slot_id: str, *, chat: str) -> dict[str, Any]:
        held = await self.call(
            "POST", f"/applications/{_seg(token)}/bookings", chat=chat, json={"slot_id": slot_id}
        )
        return await self.call(
            "POST",
            f"/applications/{_seg(token)}/bookings",
            chat=chat,
            json={"hold_token": held["hold_token"]},
        )

    async def join_waitlist(self, token: str, branch_id: str, *, chat: str) -> dict[str, Any]:
        return await self.call(
            "POST",
            f"/applications/{_seg(token)}/waitlist",
            chat=chat,
            json={"branch_id": branch_id},
        )

    async def answer(self, kind: str, token: str, answer: str, *, chat: str) -> dict[str, Any]:
        """A button from a reminder: c (24-hour check), w (waitlist seat), o (job offer)."""
        if kind == "c":
            if answer not in {"coming", "not_coming", "reschedule"}:
                raise ApiError(422, "invalid-answer", {})
            return await self.call(
                "POST", f"/bookings/{_seg(token)}/confirm", chat=chat, json={"answer": answer}
            )
        if kind not in {"w", "o"} or answer not in {"accept", "decline"}:
            raise ApiError(422, "invalid-answer", {})
        if kind == "w":
            return await self.call("POST", f"/waitlist/{_seg(token)}/{_seg(answer)}", chat=chat)
        if answer == "decline":
            return await self.call("POST", f"/offers/{_seg(token)}/decline", chat=chat, json={})
        return await self.call("POST", f"/offers/{_seg(token)}/accept", chat=chat)

    async def message(
        self, token: str, text: str, channel: str, *, from_voice: bool, chat: str
    ) -> dict[str, Any]:
        return await self.call(
            "POST",
            f"/applications/{_seg(token)}/messages",
            chat=chat,
            json={"text": text, "channel": channel, "from_voice": from_voice},
        )

    async def chat_session(self, channel: str, chat_id: str, *, chat: str) -> dict[str, Any]:
        return await self.call(
            "POST", "/channels/session", chat=chat, json={"channel": channel, "chat_id": chat_id}
        )

    async def stop(self, channel: str, chat_id: str, *, chat: str) -> dict[str, Any]:
        return await self.call(
            "POST", "/channels/stop", chat=chat, json={"channel": channel, "chat_id": chat_id}
        )
