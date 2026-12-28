# 18. Fori runs against the vendored, real Resana Core; no stand-ins

- Status: accepted
- Date: 2026-12-08
- Supersedes: [0006](0006-in-process-core-stand-in.md)

## Context

ADR 0006 gave Fori an in-process `FakePlatform` with demo personas and a mock OAuth server in
compose, because Resana Core could not be run next to a product. Core can now be run that way, and
the stand-ins hid real disagreements. Running against real Core found these:

- grants need Core's subject reference and the contact of a person without an account;
- unsubscribe events carry the message id, not Fori's reference;
- notifications go to real people;
- a company is only listed once Core has verified it;
- messenger channels are `messenger_channel` connections with a `display_name`.

## Decision

Fori runs against Resana Core itself, vendored unchanged in `platform/core` (`VENDOR.json` names
the Core commit, and CI fails when the copy drifts). Nothing stands in for it, in any test,
environment or demo.

- **Integration tests** start Core from `platform/core` in a container, with its Postgres,
  Redpanda and Mailpit. People sign up and sign in on Core's pages with codes read from Mailpit.
  Fori consumes Core's events from Redpanda, and every Platform API call is a real HTTP call.
- **Compose** includes Core's own compose services (`core`, `core-migrate`, `core-worker`,
  `core-scheduler`, `core-agents`) and MinIO. Fori's manifest is `deploy/resana/product.yaml`.
- **Demo data** comes from `scripts/seed_demo.py`, which signs people up in Core and builds
  through Fori's API. End-to-end tests sign in with those people through Core's pages.
- **Agent tests** use the official MCP SDK client. It registers at Core, signs a person in through
  Core's sign-in and consent pages, and calls Fori's tools through Core's MCP gateway, which
  reaches Fori's API on a real port. Approvals are decided through Core's Platform API.
- **Unit tests** cover code that needs neither Core nor the API (rules, text, schemas). Code
  that talks to Core is tested against Core.
- **The web apps** have no module mocks and no fake API. Their unit tests render components and
  call plain functions, and callbacks are plain functions that record what they got. Server
  actions, the session gate and sign-in are tested end to end on the compose stack: people sign
  in on Core's own pages, and each action posts to Fori's API, which works against Core.
- `FORI_PLATFORM_MODE`, the fake platform, the personas, the dev OAuth server and `seed.py` are
  gone.

A few things cannot run on this machine: Bale's and Telegram's Bot APIs, the SMS carrier and a
malware scanner. For these, Fori stops at the last hop it controls, and the tests say so. They
never stand anything in for these services.

## Consequences

- Each bug that fakes hid now fails a test.
- The suite needs Docker and builds the Core image once per Core version, tagged by the hash of the vendored copy.
- Upgrading Core means re-vendoring it (`scripts/vendor.py` in resana-core) and running the
  suite.
- Workarounds for Core are reported to Core and removed once Core fixes them. Fori does not
  carry a fork of Core's behaviour.
