"""Consent belongs to a single form. A malformed reply can never select an offer."""

from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest

from fori_bot import texts
from fori_bot.api import ApiError, ForiApi
from fori_bot.flow import Flow, Turn
from fori_bot.settings import BotSettings
from fori_bot.state import MemoryStore

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.parametrize("bad", ["", ".", "..", "x/y", "a?b", "a#b", "%2F", "a@b", "a\\b", "a b"])
async def test_invalid_callback_never_requests_a_service_token(bad: str) -> None:
    seen: list[str] = []

    def reject(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        raise AssertionError("invalid reference reached transport")

    async with httpx.AsyncClient(transport=httpx.MockTransport(reject)) as transport:
        client = ForiApi(BotSettings(env="test"), transport)
        calls: tuple[Callable[[], Awaitable[dict[str, Any]]], ...] = (
            lambda: client.opening(bad, chat="bale:1"),
            lambda: client.book(bad, "slot_1", chat="bale:1"),
            lambda: client.join_waitlist(bad, "branch_1", chat="bale:1"),
            lambda: client.message(bad, "hi", "bale", from_voice=False, chat="bale:1"),
            lambda: client.answer("c", bad, "coming", chat="bale:1"),
            lambda: client.answer("w", bad, "accept", chat="bale:1"),
            lambda: client.answer("o", bad, "decline", chat="bale:1"),
            lambda: client.answer("o", "token_1", bad, chat="bale:1"),
            lambda: client.answer("w", "token_1", bad, chat="bale:1"),
        )
        for invoke in calls:
            with pytest.raises(ApiError):
                await invoke()
        assert not seen


def callback(data: str) -> dict[str, Any]:
    return {"callback_query": {"id": "test", "data": data, "message": {"chat": {"id": 1}}}}


def button(turn: Turn) -> str:
    return str((turn.replies[0].keyboard or {})["inline_keyboard"][0][0]["callback_data"])


async def test_malformed_decisions_and_outdated_consent_never_submit() -> None:
    paths: list[str] = []
    keys: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if paths[-1] == "/oauth/token":
            return httpx.Response(200, json={"access_token": "test"})
        if paths[-1].endswith("/applications"):
            keys.append(request.headers["idempotency-key"])
            if len(keys) == 1:
                return httpx.Response(503, json={"code": "unavailable"})
            return httpx.Response(
                200,
                json={
                    "candidate_token": "candidate_1",
                    "verdicts": [],
                    "portal_url": "https://example.invalid",
                    "slots": [{"slot_id": "s1", "display": "10:20"}],
                    "actions": {"waitlist_branch_ids": []},
                    "status": "eligible",
                },
            )
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as transport:
        settings = BotSettings(env="test", rate_per_minute=50)
        store = MemoryStore()
        flow = Flow(settings, ForiApi(settings, transport), store)

        async def tap(data: str) -> Turn:
            return await flow.handle("bale", callback(data))

        for value in (
            "o:offer",
            "o:offer:",
            "o:offer:yes",
            "o:offer:accept:no",
            "w:token:other",
            "c:token:accept",
        ):
            assert (await tap(value)).outcome == "stale_button"
        state = {
            "step": "name",
            "age": "adult",
            "session_id": "session",
            "proof": "proof",
            "requisition_id": "req",
            "branches": ["b1"],
            "branches_all": [{"id": "b1", "name": "A"}],
            "shifts": ["day"],
            "notice_version": "v1",
        }
        await store.put("bale:1", state)
        for stale in ("k:yes", "s:done", "b:done", "a:adult", "n:bad", "l:b1", "t:s1"):
            assert (await tap(stale)).outcome == "stale_button"
        named = await flow.handle("bale", {"message": {"chat": {"id": 1}, "text": "QA"}})
        first = button(named)
        assert first.startswith("k:yes:")
        assert len(first) <= 64
        assert (await tap("k:yes")).outcome == "consent_required"
        refreshed = await tap(first)
        assert refreshed.outcome == "consent_required"
        current = button(refreshed)
        assert first != current
        assert not paths
        assert (await tap(current)).outcome == "problem_unavailable"
        assert (await tap(current)).outcome == "submitted_eligible"
        assert keys == [current.split(":")[2]] * 2
        saved = await store.get("bale:1")
        assert saved
        assert not {"proof", "consent_id", "name", "age", "session_id"} & saved.keys()
        assert saved["offered_slots"] == ["s1"]
        for stale in (current, "t:s2", "l:b1", "a:adult"):
            assert (await tap(stale)).outcome == "stale_button"
        assert len(paths) == 3
        for decision in ("accept", "decline"):
            resolved = await tap(f"o:offer:{decision}")
            assert resolved.replies[0].text == texts.DONE
            assert paths[-1] == f"/v1/public/offers/offer/{decision}"
