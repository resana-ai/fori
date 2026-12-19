"""Bale and Telegram share the Bot API shape: ``sendMessage`` with keyboards and
``answerCallbackQuery``. One client per channel."""

from typing import Any

import httpx

from fori_bot.settings import BotSettings

type Keyboard = dict[str, Any]


def inline(rows: list[list[tuple[str, str]]]) -> Keyboard:
    return {
        "inline_keyboard": [
            [{"text": text, "callback_data": data} for text, data in row] for row in rows
        ]
    }


def ask_contact(label: str) -> Keyboard:
    return {
        "keyboard": [[{"text": label, "request_contact": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }


REMOVE: Keyboard = {"remove_keyboard": True}


class Messenger:
    def __init__(self, settings: BotSettings, http: httpx.AsyncClient) -> None:
        self._http = http
        self._bases: dict[str, str] = {}
        if settings.bale_token:
            self._bases["bale"] = f"{settings.bale_api}/bot{settings.bale_token.get_secret_value()}"
        if settings.telegram_token:
            self._bases["telegram"] = (
                f"{settings.telegram_api}/bot{settings.telegram_token.get_secret_value()}"
            )

    def enabled(self, channel: str) -> bool:
        return channel in self._bases

    async def _post(self, channel: str, method: str, payload: dict[str, Any]) -> None:
        response = await self._http.post(f"{self._bases[channel]}/{method}", json=payload)
        response.raise_for_status()

    async def send(
        self, channel: str, chat_id: str, text: str, keyboard: Keyboard | None = None
    ) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if keyboard is not None:
            payload["reply_markup"] = keyboard
        await self._post(channel, "sendMessage", payload)

    async def ack(self, channel: str, callback_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text
        await self._post(channel, "answerCallbackQuery", payload)
