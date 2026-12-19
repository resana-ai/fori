"""The apply conversation (spec §3 "fori-bot"): /start <slug> → own phone by contact → branches
→ shifts → age band → shifts per week → name → consent → instant verdicts and slot buttons →
booked with a check-in code. Buttons in reminders (24-hour check, waitlist seat, job offer) work
without any chat state. Everything else goes to the branch inbox as «talk to a person».

``Flow.handle`` decides and returns a ``Turn`` (what happened, the replies and the button to
acknowledge); ``Flow.deliver`` sends it through the messenger. Deciding never talks to Bale or
Telegram, so a conversation can run against the real fori-api without a messenger.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import uuid4

import httpx
import structlog

from fori_bot import texts
from fori_bot.api import ApiError, ForiApi
from fori_bot.messenger import REMOVE, Keyboard, ask_contact, inline
from fori_bot.settings import BotSettings
from fori_bot.state import Store

log = structlog.get_logger()
DEDUPE_SECONDS = 24 * 3600


class Sender(Protocol):
    """Where a turn is sent: the bot's own token (``Messenger``) or Resana Core
    (``CoreMessenger``)."""

    async def send(
        self, channel: str, chat_id: str, text: str, keyboard: Keyboard | None = None
    ) -> None: ...
    async def ack(self, channel: str, callback_id: str, text: str | None = None) -> None: ...


@dataclass(frozen=True, slots=True)
class Reply:
    text: str
    keyboard: Keyboard | None = None


@dataclass(slots=True)
class Turn:
    """One update handled: the outcome (metrics), where to answer and what to send."""

    outcome: str
    chat_id: str | None = None
    callback_id: str | None = None
    replies: list[Reply] = field(default_factory=list)


class Flow:
    def __init__(self, settings: BotSettings, api: ForiApi, store: Store) -> None:
        self.settings = settings
        self.api = api
        self.store = store

    async def handle(self, channel: str, update: dict[str, Any]) -> Turn:
        """Decide what one update means; nothing is sent yet (``deliver`` does that)."""
        update_id = update.get("update_id")
        if update_id is not None and not await self.store.first_time(
            f"{channel}:{update_id}", DEDUPE_SECONDS
        ):
            return Turn("duplicate")
        callback = update.get("callback_query")
        message = update.get("message") or (callback or {}).get("message")
        if not message:
            return Turn("ignored")
        chat_id = str(message["chat"]["id"])
        if await self.store.hit(f"{channel}:{chat_id}", 60) > self.settings.rate_per_minute:
            return Turn("rate_limited")
        turn = Turn("ignored", chat_id, str(callback["id"]) if callback else None)
        chat = Chat(self, channel, chat_id, turn)
        try:
            if callback:
                turn.outcome = await chat.button(str(callback.get("data", "")))
            else:
                turn.outcome = await chat.message(message)
        except ApiError as exc:
            turn.outcome = await chat.problem(exc)
        except httpx.HTTPError:
            log.exception("bot_upstream_failed", channel=channel)
            await chat.say(texts.TRY_AGAIN)
            turn.outcome = "error"
        return turn

    async def deliver(self, channel: str, turn: Turn, messenger: Sender) -> None:
        """Answer the button first (the messenger stops its spinner), then the replies in order."""
        if turn.callback_id is not None:
            await messenger.ack(channel, turn.callback_id)
        for reply in turn.replies:
            await messenger.send(channel, str(turn.chat_id), reply.text, reply.keyboard)


class Chat:
    def __init__(self, flow: Flow, channel: str, chat_id: str, turn: Turn) -> None:
        self.flow = flow
        self.channel = channel
        self.chat_id = chat_id
        self.key = f"{channel}:{chat_id}"
        self.turn = turn

    async def say(self, text: str, keyboard: Keyboard | None = None) -> None:
        self.turn.replies.append(Reply(text, keyboard))

    async def state(self) -> dict[str, Any]:
        return await self.flow.store.get(self.key) or {}

    async def save(self, state: dict[str, Any]) -> None:
        await self.flow.store.put(self.key, state)

    # --- messages --------------------------------------------------------------------------------

    async def message(self, message: dict[str, Any]) -> str:
        text = str(message.get("text") or "").strip()
        if text.startswith("/start"):
            slug = text.removeprefix("/start").strip()
            return await self.start(slug) if slug else await self.help()
        if text == "/stop":
            await self.flow.api.stop(self.channel, self.chat_id, chat=self.key)
            await self.flow.store.drop(self.key)
            await self.say(texts.STOPPED)
            return "stopped"
        if text == "/help":
            return await self.help()
        state = await self.state()
        if "contact" in message:
            return await self.contact(state, message)
        if state.get("step") == "name" and text:
            state["name"] = text[:80]
            state["step"] = "consent"
            await self.ask_consent(state)
            return "name"
        if "voice" in message:
            return await self.to_person(state, "[پیام صوتی]", from_voice=True)
        if text:
            return await self.to_person(state, text, from_voice=False)
        return "ignored"

    async def help(self) -> str:
        await self.say(texts.HELP)
        return "help"

    async def start(self, slug: str) -> str:
        try:
            opening = await self.flow.api.opening(slug, chat=self.key)
        except ApiError as exc:
            if exc.status != 404:
                raise
            await self.say(texts.UNKNOWN_LINK)
            return "unknown_link"
        if opening["status"] != "open":
            await self.say(texts.CLOSED)
            return "closed"
        questions = opening["questions"]
        state = {
            "step": "contact",
            "slug": slug,
            "requisition_id": opening["requisition_id"],
            "notice_version": opening["notice_version"],
            "branches_all": [
                {"id": b["branch_id"], "name": b["name"]} for b in questions["branches"]
            ],
            "max": questions["max_branch_choices"],
            "shifts_all": [{"key": s["key"], "label": s["label"]} for s in questions["shifts"]],
            "ask_coverage": questions["ask_shift_count"],
            "branches": [opening["branch"]["id"]],
            "shifts": [],
        }
        await self.save(state)
        lines = [
            f"استخدام {opening['title']} — {opening['company']['name']}",
            f"شعبه‌ی {opening['branch']['name']} ({opening['branch']['district'] or ''})",
            f"دستمزد: {opening['pay']['display']}",
            "شیفت‌ها: " + "، ".join(s["label"] for s in opening["shifts"]),
            *[f"• {r['candidate_text']}" for r in opening["rules"] if r["candidate_text"]],
            texts.NO_MONEY,
        ]
        await self.say("\n".join(lines))
        await self.say(texts.ASK_CONTACT, ask_contact(texts.SHARE_CONTACT))
        return "started"

    async def contact(self, state: dict[str, Any], message: dict[str, Any]) -> str:
        contact = message["contact"]
        sender = (message.get("from") or {}).get("id")
        if sender is None or state.get("step") != "contact" or contact.get("user_id") != sender:
            await self.say(texts.NOT_OWN_CONTACT, ask_contact(texts.SHARE_CONTACT))
            return "contact_refused"
        state["proof"] = await self.flow.api.contact(
            self.channel, self.chat_id, str(contact["phone_number"]), chat=self.key
        )
        state["session_id"] = await self.flow.api.start_session(
            state["slug"], self.channel, chat=self.key
        )
        await self.say("✓", REMOVE)
        if len(state["branches_all"]) > 1:
            state["step"] = "branches"
            await self.save(state)
            await self.ask_branches(state)
        else:
            state["step"] = "shifts"
            await self.save(state)
            await self.ask_shifts(state)
        return "contact"

    async def to_person(self, state: dict[str, Any], text: str, *, from_voice: bool) -> str:
        token = state.get("token")
        if not token:
            try:
                found = await self.flow.api.chat_session(self.channel, self.chat_id, chat=self.key)
            except ApiError as exc:
                if exc.status != 404:
                    raise
                await self.say(texts.NO_APPLICATION)
                return "no_application"
            token = found["candidate_token"]
        await self.flow.api.message(
            str(token), text, self.channel, from_voice=from_voice, chat=self.key
        )
        await self.say(texts.SENT_TO_PERSON)
        return "to_person"

    # --- buttons ---------------------------------------------------------------------------------

    async def button(self, data: str) -> str:
        kind, _, rest = data.partition(":")
        if kind in ("c", "w", "o"):
            token, _, answer = rest.partition(":")
            await self.flow.api.answer(kind, token, answer, chat=self.key)
            await self.say(texts.DONE)
            return f"answer_{kind}"
        state = await self.state()
        if not state:
            return await self.help()
        expected = {
            "b": "branches",
            "s": "shifts",
            "a": "age",
            "n": "coverage",
            "k": "consent",
            "t": "slot",
            "l": "slot",
        }
        if kind not in expected:
            return "ignored"
        if state.get("step") != expected[kind]:
            return await self.stale_button()
        if kind == "b":
            if rest != "done" and not any(b["id"] == rest for b in state["branches_all"]):
                return await self.stale_button()
            return await self.toggle(state, "branches", rest, self.ask_branches, self.ask_shifts)
        if kind == "s":
            if rest != "done" and not any(s["key"] == rest for s in state["shifts_all"]):
                return await self.stale_button()
            return await self.toggle(state, "shifts", rest, self.ask_shifts, self.ask_age)
        if kind == "a":
            if rest not in dict(texts.AGE_BANDS):
                return await self.stale_button()
            if rest == "under_15":
                await self.flow.store.drop(self.key)
                await self.say(texts.UNDER_AGE)
                return "under_age"
            state["age"] = rest
            if state["ask_coverage"]:
                state["step"] = "coverage"
                await self.save(state)
                counts = [(str(n).translate(_FA), f"n:{n}") for n in range(1, 8)]
                await self.say(texts.ASK_COVERAGE, inline([counts[:4], counts[4:]]))
                return "age"
            return await self.ask_name(state)
        if kind == "n":
            if rest not in {"1", "2", "3", "4", "5", "6", "7"}:
                return await self.stale_button()
            state["coverage"] = int(rest)
            return await self.ask_name(state)
        if kind == "k":
            # Bind consent to this application. Older clients get a fresh notice.
            if not state.get("consent_id") or rest != f"yes:{state['consent_id']}":
                await self.ask_consent(state)
                return "consent_required"
            return await self.submit(state)
        if kind == "t":
            if rest not in state.get("offered_slots", []):
                return await self.stale_button()
            return await self.book(state, rest)
        if rest not in state.get("offered_waitlists", []):
            return await self.stale_button()
        await self.flow.api.join_waitlist(str(state["token"]), rest, chat=self.key)
        state["step"] = "done"
        await self.save(state)
        await self.say(texts.WAITLISTED)
        return "waitlisted"

    async def stale_button(self) -> str:
        await self.say(texts.STALE_BUTTON)
        return "stale_button"

    async def ask_consent(self, state: dict[str, Any]) -> None:
        state["consent_id"] = uuid4().hex
        await self.save(state)
        await self.say(
            texts.ASK_CONSENT.format(notice=f"{self.flow.settings.apply_url}/privacy"),
            inline([[(texts.CONSENT_BUTTON, f"k:yes:{state['consent_id']}")]]),
        )

    async def toggle(
        self, state: dict[str, Any], field: str, value: str, again: Any, after: Any
    ) -> str:
        chosen: list[str] = state[field]
        if value == "done":
            if not chosen:
                await self.say(texts.PICK_ONE)
                return "pick_one"
            state["step"] = "shifts" if field == "branches" else "age"
            await self.save(state)
            await after(state)
            return f"{field}_done"
        if value in chosen:
            chosen.remove(value)
        elif field != "branches" or len(chosen) < int(state["max"]):
            chosen.append(value)
        await self.save(state)
        await again(state)
        return field

    async def ask_branches(self, state: dict[str, Any]) -> None:
        rows = [
            [(("✓ " if b["id"] in state["branches"] else "") + b["name"], f"b:{b['id']}")]
            for b in state["branches_all"]
        ]
        await self.say(
            texts.ASK_BRANCHES.format(max=str(state["max"]).translate(_FA)),
            inline([*rows, [(texts.CONTINUE, "b:done")]]),
        )

    async def ask_shifts(self, state: dict[str, Any]) -> None:
        rows = [
            [(("✓ " if s["key"] in state["shifts"] else "") + s["label"], f"s:{s['key']}")]
            for s in state["shifts_all"]
        ]
        await self.say(texts.ASK_SHIFTS, inline([*rows, [(texts.CONTINUE, "s:done")]]))

    async def ask_age(self, state: dict[str, Any]) -> None:
        await self.say(
            texts.ASK_AGE, inline([[(label, f"a:{band}")] for band, label in texts.AGE_BANDS])
        )

    async def ask_name(self, state: dict[str, Any]) -> str:
        state["step"] = "name"
        await self.save(state)
        await self.say(texts.ASK_NAME)
        return "ask_name"

    async def submit(self, state: dict[str, Any]) -> str:
        answers: list[dict[str, Any]] = [{"question_id": "legal_age_band", "value": state["age"]}]
        if state.get("coverage"):
            answers.append({"question_id": "shift_coverage", "value": state["coverage"]})
        result = await self.flow.api.submit(
            {
                "apply_session_id": state["session_id"],
                "requisition_id": state["requisition_id"],
                "otp_verification": state["proof"],
                "name": state["name"],
                "branch_prefs": state["branches"],
                "shift_availability": state["shifts"],
                "answers": answers,
                "consent": {"notice_version": state["notice_version"], "pool_opt_in": False},
            },
            chat=self.key,
            key=state["consent_id"],
        )
        # The application has persisted. Discard the contact proof and form answers.
        state = {
            "step": "slot",
            "token": result["candidate_token"],
            "branches_all": state["branches_all"],
        }
        lines = [
            texts.VERDICT_OK.format(branch=v["branch_name"])
            if v["result"] == "eligible"
            else texts.VERDICT_NO.format(branch=v["branch_name"], why=v.get("candidate_text", ""))
            for v in result["verdicts"]
        ]
        lines.append(f"پیگیری: {result['portal_url']}")
        await self.say("\n".join(lines))
        await self.offer_slots(result["slots"], result["actions"]["waitlist_branch_ids"], state)
        return f"submitted_{result['status']}"

    async def offer_slots(
        self, slots: list[dict[str, Any]], waitlist: list[str], state: dict[str, Any]
    ) -> None:
        names = {b["id"]: b["name"] for b in state["branches_all"]}
        state["offered_slots"] = [slot["slot_id"] for slot in slots[:6]]
        state["offered_waitlists"] = [] if slots else waitlist[:3]
        await self.save(state)
        if slots:
            rows = [
                [(f"{s.get('branch_name', '')} — {s['display']}", f"t:{s['slot_id']}")]
                for s in slots[:6]
            ]
            await self.say(texts.PICK_SLOT, inline(rows))
        elif waitlist:
            rows = [
                [(texts.WAITLIST.format(branch=names.get(b, "")), f"l:{b}")] for b in waitlist[:3]
            ]
            await self.say(texts.NO_SLOT, inline(rows))

    async def book(self, state: dict[str, Any], slot_id: str) -> str:
        booked = await self.flow.api.book(str(state["token"]), slot_id, chat=self.key)
        state["step"] = "done"
        await self.save(state)
        await self.say(
            texts.BOOKED.format(
                when=booked["slot"]["display"],
                branch=booked["branch"]["name"],
                code=booked["checkin_code"],
                confirm=booked["links"]["confirm"],
            )
        )
        return "booked"

    async def problem(self, exc: ApiError) -> str:
        if exc.code == "invalid-answer":
            return await self.stale_button()
        if exc.code == "slot_full":
            await self.say(texts.SLOT_FULL)
            state = await self.state()
            await self.offer_slots(exc.body.get("alternatives", []), [], state)
        elif exc.code == "opening_closed":
            await self.say(texts.CLOSED)
        elif exc.code == "already_applied":
            await self.say(texts.ALREADY.format(portal=exc.body.get("portal_url", "")))
        elif exc.code == "under_legal_age":
            await self.say(texts.UNDER_AGE)
        else:
            log.warning("bot_api_problem", code=exc.code, status=exc.status)
            await self.say(texts.TRY_AGAIN)
        return f"problem_{exc.code}"


_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
