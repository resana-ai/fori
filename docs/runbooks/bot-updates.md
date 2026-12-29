# Runbook: ForiBotUpdates

**Alert:** more than 0.5% of Bale/Telegram updates end in `outcome="error"` (`fori_bot_updates_total`).
People in the bot see «مشکلی پیش آمد» and fall back to the SMS link; nothing is booked twice
because the bot sends an idempotency key per update.

## 1. Look

- `sum by (channel, outcome) (rate(fori_bot_updates_total[5m]))` — one channel or both?
- `kubectl logs -n fori deploy/fori-bot | grep '"bot_upstream_failed"\|"bot_api_problem"'` — the
  first is an exception talking to the API or the messenger, the second an API problem (`code`,
  `status`).
- The bot's token: `curl -s -X POST https://id.resana.ai/.../token` with the `fori-bot` client must
  return a token with the `fori.public:bot` scope (401 from the API means it does not).

## 2. Common causes

| Symptom                                          | Likely cause                                                         | Action                                                                                                   |
| ------------------------------------------------ | -------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| Only `bale` fails, `bot_upstream_failed`         | Bale Bot API down or the token revoked                               | Bale status; rotate `FORI_BOT_BALE_TOKEN` in Vault (External Secrets refreshes within 1 h, then restart) |
| Both channels, `bot_api_problem` with status 5xx | `fori-api` degraded                                                  | follow [api-availability](api-availability.md)                                                           |
| Both channels, 401/403 from the API              | service token lost its scope                                         | fix the `fori-bot` client in identity                                                                    |
| 429 from the API                                 | the per-chat limit (20/min) or the public limits                     | expected for a spamming chat; check for one chat id dominating                                           |
| Webhook 403s in the gateway log                  | `FORI_BOT_WEBHOOK_SECRET` differs from the one set with `setWebhook` | re-run `setWebhook` with the current secret                                                              |

## 3. Follow up

Add a test to `apps/bot/tests` that replays the failing update shape.
