"""fori-bot's apply conversation against the real fori-api and a real Resana Core token: the bot
signs in as ``fori-bot`` (client credentials from deploy/resana/product.yaml) and every step is a
real public API call. Only the last hop, sending the replies to Bale or Telegram, is left out:
their Bot APIs are third-party services this machine cannot reach, so the test reads the replies
the bot decided to send (``Flow.handle``) instead of a messenger."""

import itertools
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from fori_bot import texts
from fori_bot.api import ForiApi
from fori_bot.flow import Flow, Turn
from fori_bot.settings import BotSettings
from fori_bot.state import MemoryStore

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

FORI = "http://fori-api.test"
UPDATE_IDS = itertools.count(1)  # a bot's update ids grow across all its chats, as in Bale


@pytest.fixture
async def flow(app: FastAPI, people: Any) -> AsyncIterator[Flow]:
    settings = BotSettings(
        api_url=FORI,
        token_url=f"{people.core.url}/oauth/token",
        client_id="fori-bot",
        client_secret="fori-bot-dev-secret",  # Core's dev secret of the manifest's client
        rate_per_minute=100,
    )
    async with httpx.AsyncClient(mounts={FORI: httpx.ASGITransport(app=app)}, timeout=20) as http:
        yield Flow(settings, ForiApi(settings, http), MemoryStore())


class Chat:
    """One Bale chat: what the person sends, as Bale's webhook update."""

    def __init__(self, flow: Flow, chat_id: int) -> None:
        self.flow, self.chat_id, self.update_id = flow, chat_id, 0

    async def _send(self, update: dict[str, Any]) -> Turn:
        self.update_id = next(UPDATE_IDS)
        return await self.flow.handle("bale", {"update_id": self.update_id, **update})

    def _message(self, **fields: Any) -> dict[str, Any]:
        return {"message": {"chat": {"id": self.chat_id}, "from": {"id": self.chat_id}, **fields}}

    async def text(self, text: str) -> Turn:
        return await self._send(self._message(text=text))

    async def contact(self, phone: str, user_id: int) -> Turn:
        return await self._send(self._message(contact={"phone_number": phone, "user_id": user_id}))

    async def tap(self, data: str) -> Turn:
        return await self._send(
            {
                "callback_query": {
                    "id": f"cb{self.update_id}",
                    "data": data,
                    "message": {"chat": {"id": self.chat_id}},
                }
            }
        )


def buttons(turn: Turn) -> list[str]:
    markup = turn.replies[-1].keyboard or {}
    return [b["callback_data"] for row in markup.get("inline_keyboard", []) for b in row]


async def test_the_whole_apply_conversation_ends_with_a_booking(
    flow: Flow, world: dict[str, Any], h: Any
) -> None:
    chat = Chat(flow, 4201)
    started = await chat.text(f"/start {world['slug_a']}")
    assert started.outcome == "started"
    summary, ask = started.replies
    assert texts.NO_MONEY in summary.text
    assert ask.keyboard is not None
    assert ask.keyboard["keyboard"][0][0]["request_contact"] is True

    phone = h.e164(h.PHONE)
    refused = await chat.contact(phone, user_id=99)
    assert refused.replies[0].text == texts.NOT_OWN_CONTACT
    shared = await chat.contact(phone, user_id=4201)
    assert shared.outcome == "contact"
    assert buttons(shared) == [f"b:{world['a']}", f"b:{world['b']}", "b:done"]
    chosen = await chat.tap(f"b:{world['b']}")
    assert "✓" in (chosen.replies[0].keyboard or {})["inline_keyboard"][1][0]["text"]
    await chat.tap("b:done")
    assert (await chat.tap("s:done")).replies[0].text == texts.PICK_ONE
    await chat.tap("s:morning")
    ages = await chat.tap("s:done")
    assert buttons(ages) == ["a:adult", "a:young_worker", "a:under_15"]
    coverage = await chat.tap("a:adult")
    assert buttons(coverage)[0] == "n:1"
    assert (await chat.tap("n:4")).replies[0].text == texts.ASK_NAME
    named = await chat.text("مهدیس رضایی")
    (choice,) = buttons(named)
    assert choice.startswith("k:yes:")
    assert (await chat.tap("k:yes")).outcome == "consent_required"
    refreshed = await chat.tap(choice)
    assert refreshed.outcome == "consent_required"
    submitted = await chat.tap(buttons(refreshed)[0])
    assert submitted.outcome == "submitted_eligible", submitted.replies
    verdicts = submitted.replies[0].text
    assert "صادقیه" in verdicts
    slot_buttons = buttons(submitted)
    assert slot_buttons
    assert all(b.startswith("t:") for b in slot_buttons)
    booked = await chat.tap(slot_buttons[0])
    assert booked.outcome == "booked", booked.replies
    assert texts.NO_MONEY in booked.replies[0].text

    asked = await chat.text("ساعت را می‌شود عوض کرد؟")
    assert (asked.outcome, asked.replies[0].text) == ("to_person", texts.SENT_TO_PERSON)
    voice = await chat._send(chat._message(voice={"file_id": "v1"}))
    assert voice.outcome == "to_person"
    stopped = await chat.text("/stop")
    assert (stopped.outcome, stopped.replies[0].text) == ("stopped", texts.STOPPED)

    # a reminder's button works without chat state: the 24-hour check, answered from the bot
    portal = submitted.replies[0].text.rsplit("/me/", 1)[1].strip()
    fresh = Chat(flow, 4202)
    answered = await fresh.tap(f"c:{portal}:coming")
    assert (answered.outcome, answered.replies[0].text) == ("answer_c", texts.DONE)


async def test_problems_get_plain_answers(flow: Flow, world: dict[str, Any], h: Any) -> None:
    chat = Chat(flow, 4301)
    nothing = await chat.text("ساعت کاری؟")
    assert nothing.replies[0].text == texts.NO_APPLICATION
    unknown = await chat.text("/start no-such-opening")
    assert unknown.outcome == "unknown_link"
    assert [reply.text for reply in unknown.replies] == [texts.UNKNOWN_LINK]
    await chat.text(f"/start {world['slug_a']}")
    await chat.contact(h.e164(h.PHONE), user_id=4301)
    await chat.tap("b:done")
    await chat.tap("s:morning")
    await chat.tap("s:done")
    under = await chat.tap("a:under_15")
    assert (under.outcome, under.replies[0].text) == ("under_age", texts.UNDER_AGE)
