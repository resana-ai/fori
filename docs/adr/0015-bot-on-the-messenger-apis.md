# 15. fori-bot talks to the Bale and Telegram Bot APIs directly

- Status: accepted
- Date: 2026-10-22

## Context

The doc registers Fori's bots in Core `comms`: updates arrive through the product webhook registry
and replies go out with `POST /platform/v1/messages`. That registry and the reply API are not yet
available to products, and the bot must work in the local stack.

## Decision

`apps/bot` receives each messenger's webhook itself (`/bot/webhooks/{bale,telegram}` behind the
gateway, secret header checked) and replies through the Telegram-compatible Bot API
(`tapi.bale.ai`, `api.telegram.org`). It keeps only 24 hours of chat state (Valkey, or memory in
dev) and has no rules or booking logic: it calls `/v1/public/*` with a service token
(`fori.public:bot`, client credentials) and the `X-Fori-Chat` header, so verdicts, capacity and holds
are the same as on the web (`test_the_bot_calls_public_endpoints_with_its_service_token`).

## Consequences

Network policy allows the bot egress to the messenger APIs only. Moving to Core `comms` later
replaces `messenger.py`; the flow and the API calls stay. SMS stays the fallback for reminders
because a Telegram bot cannot start a conversation.
