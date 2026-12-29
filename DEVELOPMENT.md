# Developing Fori

[Product overview](README.md) · [Installation](docs/guide/en/deployment.md) · [API and tool inventory](docs/guide/en/interfaces.md)

## About Fori

Fori is hiring software for frontline roles that are filled in volume: cashiers, baristas and stock clerks, dozens of identical openings across many branches at once. A candidate applies in two minutes from a phone with no résumé, learns right away whether they qualify, and books a group interview or a trial shift. A branch manager runs the day from a phone, and headquarters sees every branch's funnel and where staffing is thin.

| | |
| --- | --- |
| **Who uses it** | Recruiters at headquarters, region managers and branch managers. Applicants need no account: a phone number and an SMS code are enough. |
| **Where it fits** | Fori is the hourly and shift hiring of the Resana hire stack. Each hire is handed to Pazira for onboarding through Core, so Pazira never reads Fori's data directly, and people sign in through Resana Core v2. |
| **On its own** | Fori runs without the other products: ads, bookings, reminders, offers and reports are all its own. |
| **Built with** | Python 3.14 and FastAPI, Next.js 16 and React 19, PostgreSQL, Kafka-compatible events, and Helm charts for Kubernetes. |

## What it does

Fori hires frontline staff in volume, from the requisition to day one, branch by branch. Agents work in it through Resana's MCP gateway, and where `RESANA_COPILOT_URL` is set, every page of the console starts with Resana Copilot.

### Copilot beside the work

Copilot is on every page: an ask bar with questions that fit the page, a "Brief me on this page" chip, and a chat that opens beside the work. It shows each step it takes, and anything that changes something waits for a yes. The dock, the briefing and the AI reads call the old Core's Copilot API (`/platform/v1/copilot/*`), which Resana Core v2 does not have: they are on only with `LEGACY_CORE_INTEGRATIONS` (see [Which Core a feature needs](#which-core-a-feature-needs)). On Core v2 the command menu (⌘K) still jumps to any page and hands a question to Core's own Copilot page (`RESANA_COPILOT_URL`).

### Requisitions for many branches

One requisition with headcount per branch, shifts, pay in Toman, documents and transparent rules (weekly shifts, legal age, documents). A discrimination lint blocks biased wording before publishing.

### Publishing

An ad page per branch with schema.org `JobPosting`, Resana's job board (Core's `jobs`), the company's own Telegram, Bale or Eitaa channel, Divar and the job boards, and printable QR posters. A channel the company connected in Resana takes the ad through Core's connector with an "apply" button that carries the opening's tracking link; when the opening is filled, Core edits that post to say so. Core v2 cannot post to a job board, so Divar, Jobinja and the others are posted by hand: Fori writes the ad's text, a tracking code and a "posted" task for a person. Where the old Core is in use (`FORI_LEGACY_CORE_INTEGRATIONS`), the Resana browser companion posts the boards instead: a browser paired with the company fills and publishes each ad with the company's own account and the tracking link, reads the board's applicants into the review queue every six hours or on demand, and closes the ads when the opening closes. The opening's page shows each ad's state and links.

### Two-minute apply

Phone and SMS code, a few buttons, no résumé. It works without JavaScript on weak connections and gives the verdict per branch in plain words, never a score.

### Booking engine

Group interviews and trial shifts from branch capacity templates (Jalali calendar, holidays): 10-minute holds, never an overbooked seat, and a first-come waitlist with 30-minute seat offers.

### Reminders and the 24-hour check

SMS (or Bale) with quiet hours; "coming / can't come / another time" links; at most two reschedules; a no-show sweep with one rebooking.

### The branch day

Today's slots, check-in by 4-digit code, QR or a tap (offline-safe), walk-ins, decisions with buttons, notes and document requests.

### Applicant messages

Applicants write from the web, Bale, Telegram or SMS into one inbox per branch. An AI classifier sorts the latest message of every thread (question, wants another time, dropping out, ready to go) and says why, and "Draft a reply with AI" writes a reply from the thread for the manager to edit and send.

### Offers and day one

Offers sent by the branch or HQ per policy, accepted with one tap on a verified phone, and "did they start?" on day one.

### Applicant portal

A magic link: book, move, cancel, the check-in QR, the waitlist, documents, the offer, fix my answers (once), a human review, withdraw, and the 12-month pool. A Bale and Telegram bot asks the same questions and gives the same verdicts and bookings through the public API.

### Staffing board

`/staffing` sets every branch against every open requisition: the seats, the filled seats, the people still in the pipeline and each branch's free interview seats. A cell is covered, on track, thin or without applicants by a plain rule over those counts. The board opens with an AI read of where to act first, in counts only.

### HQ and reports

The funnel per branch and region, attendance, channels, rule impact, fairness (four-fifths, aggregate only) and a weekly report. "Explain this" reads the funnel's own counts.

### Privacy by default

A retention schedule, data requests through Core, encrypted phones, no third-party scripts, and human-only rejections and offers.

## Architecture

| App | What | Image |
| --- | --- | --- |
| `apps/manager` | the console: branch PWA (today, attendance, decisions) and HQ (requisitions, branches, offers, reports) — Next.js 16, RTL, fa/en, light/dark, `@resana/ui` | `ghcr.io/resana-ai/fori/manager` |
| `apps/apply` | public ads, QR landings, the apply flow, the applicant portal and SMS links (`/c`, `/w`, `/o`, `/d`) on its own host; no sign-in, no client JavaScript needed | `ghcr.io/resana-ai/fori/apply` |
| `apps/api` | REST + MCP server — Python 3.14, FastAPI, SQLAlchemy 2.1, PostgreSQL 18 with RLS; same image runs the outbox relay, the event consumer and 14 CronJobs | `ghcr.io/resana-ai/fori/api` |
| `apps/scheduler` | holds, 24-hour checks, reminders, the waitlist, no-shows and rolling slot generation as Postgres-backed loops | `ghcr.io/resana-ai/fori/scheduler` |
| `apps/bot` | Bale and Telegram updates from Core; 24 h chat state; only calls the public API | `ghcr.io/resana-ai/fori/bot` |
| `packages/py-common` | logs, Jalali dates, phones, crypto, CloudEvents | — |
| `packages/ui` | `@resana/ui` 3.0.1, vendored (ADR 0002) | — |

Where the implementation departs from [the product doc](docs/product.md), an ADR says why:
[Python services](docs/adr/0009-python-services.md),
[holds in PostgreSQL](docs/adr/0010-bookings-and-holds-in-postgres.md),
[scheduler loops](docs/adr/0011-scheduler-loops-in-postgres.md),
[reports on PostgreSQL](docs/adr/0012-analytics-on-postgres.md),
[two web apps](docs/adr/0013-two-web-apps-and-no-javascript-apply.md),
[one schema with RLS](docs/adr/0014-one-schema-with-row-level-security.md),
[the bot on the messenger APIs](docs/adr/0015-bot-on-the-messenger-apis.md),
[posters in the API](docs/adr/0016-posters-rendered-in-the-api.md) and
[uploads through apply](docs/adr/0017-uploads-through-the-apply-server.md).

## Quick start

```bash
make install       # uv + pnpm, from the lockfiles
make dev           # Resana Core :8080, console :3000, apply :3002, API :8000, Grafana :3001, Mailpit :8025

# In a second terminal, only on a disposable development database
make seed-demo     # a fictional chain: 3 Tehran branches, 2 open requisitions, applicants, bookings
make dev-bot       # also fori-bot on :8090 (Core sends it the updates of the Bale and Telegram bots)
```

Resana Core is not a stand-in: `make dev` builds the vendored `platform/core` and starts it with
Fori's manifest ([ADR 0018](docs/adr/0018-run-on-the-vendored-real-core.md)). `make seed-demo`
signs the demo people up on Core's own pages (the codes arrive in Mailpit), has the owner create
the organisation, invites the others, and builds the chain through Fori's API. Sign in to the
console at `http://localhost:3000` with `<person>@…` as the script prints, password
`Fori-Demo-Pass-2026`:

| Person | Who | Sees |
| --- | --- | --- |
| `owner` | Negar Ahmadi, owner | everything, settings, retention |
| `hq` | Maryam, HQ recruiter | requisitions, publishing, every branch's applications, offers, reports |
| `region` | Hamid, region manager | the West Tehran branches: funnel, shares between branches |
| `manager` | Ali, branch manager | Sadeghieh and Vanak: today, attendance, decisions, documents |
| `lead` | Sina, shift lead | only their own slots and attendance |

Candidates need no account: open an ad from the console (requisition → `/j/<slug>`), apply with any
Iranian mobile number and the code Core texts (in dev each SMS is a mail to
`<digits>@sms.localhost` in Mailpit).

## Runs on Resana Core v2

Fori runs against Resana Core v2 in [`platform/core`](platform/core). Its
`VENDOR.json` names the upstream commit and the [local patch](platform/core-local.patch).
Run `bash platform/check-core.sh` to verify the patched tree and reproduce the upstream
tree. CI runs this check and rejects changes outside the recorded patch.

- **Registration is a manifest.** [`deploy/resana/product.yaml`](deploy/resana/product.yaml) is
  what Core reads at start-up: Fori's clients, scopes (the core scopes of exactly the routes Fori
  calls, held to Core's route table by a unit test), events, plans, notification templates,
  printables and every MCP tool with its class. Fori no longer announces itself.
- **People and agents** sign in on Core's pages (OIDC, PKCE). Core's MCP gateway calls `/mcp` with
  an RFC 8693 exchanged token; Core's policy and approvals decide an agent's outward calls
  ([AI and agents](#ai-and-agents), [ADR 0019](docs/adr/0019-agent-actions-decided-by-resana-policy.md)).
- **Cookies** are Fori's own (`fori_session`, `fori_org`), never Core's.

### Which Core a feature needs

| Feature | Core v2 | Old Core (`FORI_LEGACY_CORE_INTEGRATIONS`) |
| --- | --- | --- |
| Ads on Resana's job board, QR posters, guided posting on Divar and the boards | yes | yes |
| Ads in the company's Telegram, Bale or Eitaa channel (`own_channel`, `board:bale` …), edited when filled | yes: a `messenger_channel` connection and Core's connector | yes |
| `post_opening` and `import_applicant` (MCP), the Job boards group in the requisition form | yes (boards by hand) | yes (boards by the paired browser) |
| Company's bot connected in the integrations hub, Rubika | no | yes |
| Voice screening | unavailable | requires a dispatcher that returns structured answers and the explicit voice flag |
| Browser companion: boards posted, applicants read and ads closed by a paired browser; Settings → Browser companion | no | yes |
| Copilot dock, "Explain", classifier and "Draft with AI" (`RESANA_COPILOT_URL`; the dock also needs `core.agents:write` in `OIDC_SCOPES`) | yes | yes |
| Copilot's briefing on the console home | no (the home links to Core's assistant) | yes |
| The company's brand color in the console (`/platform/v1/public/orgs/{org}/appearance`) | no | yes |

The old-Core features are code that works against the old Core and is off by default: the API, the
scheduler and the consumer read `FORI_LEGACY_CORE_INTEGRATIONS`, the console `LEGACY_CORE_INTEGRATIONS`.
The product starts and passes its tests without them ([ADR 0021](docs/adr/0021-board-ads-on-core-v2.md)).

## Configuration

Every API setting is a `FORI_` environment variable (see [`.env.example`](.env.example)); the table
is generated from `apps/api/src/fori_api/settings.py` by `make config-table`.

<!-- config:start -->
| Variable | Default | Meaning |
|---|---|---|
| `FORI_ENV` | `'dev'` | stricter checks in staging and prod |
| `FORI_ROOT_PATH` | `'/api'` | HTTPRoute rewrites /api → / |
| `FORI_PUBLIC_URL` | `'https://fori.resana.ai'` | links in messages and events |
| `FORI_APPLY_URL` | `'https://fori.resana.ai'` | public ad pages and candidate links (/j, /b, /a, /me, /c, /w, /d, /o) served by fori-apply |
| `FORI_MANAGER_URL` | `'https://manager.fori.resana.ai'` | branch app and HQ console (fori-manager); used in staff notifications and MCP review links |
| `FORI_DATABASE_URL` | `required` | postgresql+asyncpg://… |
| `FORI_DB_POOL_SIZE` | `Field(default=10, ge=1, le=100)` | of one process: (pool + overflow) x processes stays below the database's max_connections |
| `FORI_DB_MAX_OVERFLOW` | `Field(default=5, ge=0, le=100)` |  |
| `FORI_REDIS_URL` | `None` | Valkey; idempotency keys, caches, short-lived state |
| `FORI_KAFKA_BOOTSTRAP` | `None` | None disables the outbox relay and consumers (local runs) |
| `FORI_OIDC_ISSUER` | `required` | Resana identity ("Sign in with Resana") |
| `FORI_OIDC_JWKS_URL` | `required` | signing keys of the identity provider |
| `FORI_OIDC_AUDIENCE` | `'fori'` | expected `aud` of access tokens |
| `FORI_PLATFORM_API_URL` | `'https://api.resana.ai/platform/v1'` | Core Platform API |
| `FORI_PLATFORM_TOKEN_URL` | `None` | client-credentials token endpoint of identity |
| `FORI_PLATFORM_CLIENT_ID` | `'fori-api'` | service client in deploy/resana/product.yaml |
| `FORI_PLATFORM_CLIENT_SECRET` | `''` | from Vault |
| `FORI_PLATFORM_TIMEOUT_SECONDS` | `5.0` | per call to Core |
| `FORI_PLATFORM_RENDER_TIMEOUT_SECONDS` | `30.0` | Core renders a PDF while Fori waits (the first one warms its fonts): a longer bound |
| `FORI_PLATFORM_AI_TIMEOUT_SECONDS` | `60.0` | model calls through Core's AI layer |
| `FORI_CORE_METERED_UNITS` | `['sms']` | usage units Core meters itself when it delivers (SMS per segment); never reported again |
| `FORI_ACCEPT_UNSCANNED_FILES` | `False` | dev and test only: files Core stored unscanned (no scanner configured) count as clean |
| `FORI_SECRET_KEY` | `required` | HMAC contact keys and field encryption (Vault in staging/prod) |
| `FORI_OTEL_ENDPOINT` | `None` | OTLP/HTTP, e.g. http://otel-collector:4318 |
| `FORI_LOG_LEVEL` | `'INFO'` | DEBUG, INFO, WARNING, ERROR |
| `FORI_CORS_ORIGINS` | `[]` | browsers call the API through the web BFF, so usually empty |
| `FORI_MCP_ALLOWED_HOSTS` | `['fori.resana.ai', 'fori-api.fori.svc', 'fori-api.fori.svc:8000', 'localhost', 'localhost:8000', 'api:8000', 'test']` | Host headers the MCP endpoint accepts (DNS-rebinding protection) |
| `FORI_MCP_RESOURCE_URL` | `'https://fori.resana.ai/api/mcp'` | to it carry it in ``aud`` (as Core's exchanged tokens carry ``oidc_audience``) |
| `FORI_AGENT_ACTION_HOURS` | `72` | how long an agent's outward/critical request waits for a person before it lapses |
| `FORI_AGENT_APPROVALS_REQUIRED` | `Field(default=1, ge=1, le=2)` | Baseline local reviews. High-impact requests always require two independent reviewers. |
| `FORI_KADR_API_URL` | `None` | unset: handing an applicant to Kadr is not offered |
| `FORI_VOICE_SCREENING` | `False` | requires a legacy dispatcher and FORI_LEGACY_CORE_INTEGRATIONS |
| `FORI_LEGACY_CORE_INTEGRATIONS` | `False` | (docs/adr/0021-board-ads-on-core-v2.md) |
| `FORI_HIRE_HANDOVER_PURPOSE` | `'pazira.onboarding'` | purpose of the grant under which onboarding (Pazira) reads a hire Fori recorded with Core |
| `FORI_PAY_LIMITS_TOMAN` | `Field(default_factory=lambda: dict(LIMITS))` | least and most toman an assistant may send per month, day, hour, trial shift or ad |
| `FORI_AUTHZ_CACHE_SECONDS` | `60` | cache of Core authorisation answers |
| `FORI_RATE_LIMITS` | `True` | false: no per-user, token or IP rate limits (CI's contract fuzzing); refused in staging/prod |
<!-- config:end -->

The scheduler reads the API's settings. `fori-bot` reads `FORI_BOT_*`: `API_URL`, `TOKEN_URL`,
`CLIENT_ID`/`CLIENT_SECRET` (client credentials with the `fori.public:bot` scope), `CORE_URL`,
`CORE_ISSUER` and `CORE_JWKS_URL` (Core holds the bots and signs every update it posts to
`/hooks/messenger`), `APPLY_URL`, `REDIS_URL` (chat state, 24 h) and
`RATE_PER_MINUTE` (20 messages per chat). The web apps read `API_INTERNAL_URL` and `APP_URL`; the
console also `OIDC_ISSUER`, `OIDC_PUBLIC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_SCOPES`, `SESSION_SECRET`,
`RESANA_COPILOT_URL` and `LEGACY_CORE_INTEGRATIONS`.

## API, MCP and events

- REST: `/api/v1`, OpenAPI at `/api/docs`; [`apps/api/openapi.json`](apps/api/openapi.json) is
  attached to every release. RFC 9457 problems with a snake_case `code`, cursor pagination,
  `Idempotency-Key` on writes, `If-Match` on edits, the organisation from `X-Resana-Org`. Public
  endpoints (`/v1/public/*`) take no staff token and are rate limited per person, IP and chat.
  Staff REST calls share a per-person minute window across organizations and refreshed sessions.
  The budget is 600 reads and 120 writes. On HTTP 429, wait for the number of seconds in
  `Retry-After` before retrying. A completed idempotent replay does not spend another write.
  Delegated agent and service calls do not consume the human staff budget.
- MCP: `/api/mcp` (Streamable HTTP), published by Core's gateway as `fori.<tool>`; see
  [AI and agents](#ai-and-agents).
- Events: CloudEvents through a transactional outbox; see
  [Part of the Resana hire stack](#part-of-the-resana-hire-stack).

### Booking retries and upgrades

Fori keeps REST write receipts in PostgreSQL for 24 hours. Failed transactions release their keys. The receipt is finalized after the business transaction closes, before the response is sent. This prevents a worker holding the last database connection from waiting for another to finish the response. An interruption after commit can still leave a pending key that requires reconciliation.

Earlier deployments with Valkey stored some HTTP receipts there. Before switching, finish in-flight writes and allow the previous 24-hour retry window to drain, or migrate the active receipts. A client must check the existing booking before retrying any older request across this upgrade.

When simultaneous applicants compete for one interview, each hold still enters its own
PostgreSQL transaction. Overflow requests can share a fresh availability check when the
applicants have the same eligible branch and the slot is already full. A shared check
can only return a full-slot response. The tenant, opening, applicant and link checks
remain in force. Confirmations, trial shifts and changes to existing bookings continue
through the individual booking path.

The candidate write limiter now stores a token digest. During a rolling upgrade the
old and new counters use separate keys until the next minute boundary. Switch all
workers together at that boundary when a strict continuous allowance is required.
Previously stored counters age out through Valkey expiry or the regular PostgreSQL
retention sweep. New Valkey counters use `EXPIRE NX`, supported by Valkey 8.

Run `FORI_BOOKING_LOAD=500 pytest -q -s apps/api/tests/local/test_booking_burst.py` in a disposable integration environment to test one eight-seat slot. The test reports the 95th percentile latency for simultaneous requests to the ASGI app. It also verifies that expired holds stop taking space before the scheduled cleanup runs.

## AI and agents

Fori is one of the products behind Resana's MCP gateway. An assistant (Claude, an IDE or a Resana
agent run) connects to **Core's** `/mcp`, signs the person in with Core (OAuth 2.1, dynamic client
registration, PKCE), and sees Fori's tools as `fori.<tool>`. For an `outward` or `critical` tool,
Core holds the call in Resana's approvals until a person decides. Then it calls Fori with a
short-lived token exchanged for Fori (RFC 8693: `aud` is `fori`, `act` names Core and the agent).
Fori checks that token against Core's keys. Before it acts outward, it asks Core's policy
(`POST /platform/v1/policies/check`), which lets an approved call through exactly once
([ADR 0019](docs/adr/0019-agent-actions-decided-by-resana-policy.md)). Rules decide and models
only suggest: screening is done by rules, and AI only polishes text.

```mermaid
sequenceDiagram
    autonumber
    actor P as Person
    participant A as Assistant (MCP client)
    participant C as Resana Core /mcp
    participant F as Fori /mcp
    A->>C: tools/call fori.publish_opening (the person's token)
    C->>C: policy: outward, a person decides
    C-->>A: pending_approval (approval_id)
    P->>C: approve in Resana
    A->>C: tools/call fori.publish_opening (the same call)
    C->>C: token exchange (aud fori, act: Core and the agent)
    C->>F: tools/call publish_opening (exchanged token)
    F->>C: POST /platform/v1/policies/check (fori.publish_opening, outward)
    C-->>F: allow (the approval, used once)
    F->>F: run with the person's own permissions, audit with the agent and run
    F-->>C: executed, with the result
    C-->>A: result (the approval's outcome: executed)
```

| Tool | Class | Scope |
| --- | --- | --- |
| `list_branches` | read | `fori.branches:read` |
| `list_branch_openings` | read | `fori.openings:read` |
| `list_requisitions` | read | `fori.requisitions:read` |
| `list_slots` | read | `fori.slots:read` |
| `get_branch_funnel`, `get_dashboard_summary`, `get_branch_health`, `get_staffing_board`, `get_attendance_report`, `get_channel_report`, `get_time_to_hire` (counts only) | read | `fori.reports:read` |
| `list_applications`, `get_application` | read | `fori.applications:read` |
| `list_offers`, `find_replacements` | read | `fori.offers:write` |
| `get_agent_action` | read | the scope of the tool it was for |
| `create_opening` (a draft), `screen_applications` (rules, dry run first) | write | `fori.requisitions:write` |
| `pause_opening` (the ad stops taking applicants; `publish_opening` brings it back) | write | `fori.publications:write` |
| `import_applicant` (someone who answered the ad on a board or a messenger joins its review queue; nothing is sent to them) | write | `fori.applications:write` |
| `publish_opening`, `post_opening` (one branch's open ad on more channels: a company channel, a board, the QR poster) | outward | `fori.publications:write` |
| `book_interviews` | outward | `fori.slots:write` |
| `request_voice_screening`, `propose_kadr_transfer` | outward | `fori.applications:write` |
| `send_offer`, `record_start` | critical | `fori.offers:write` |

The table lists the tools with a purpose of their own. Every other action of the console has one too;
[docs/agent-actions.md](docs/agent-actions.md) lists them all with the action they stand for, and names
the few actions without a tool.

`read` and `write` tools act at once. An `outward` or `critical` call is kept as an agent action.
It runs when Resana's policy allows it, and otherwise a person approves or rejects it in
fori-manager; if Core cannot be reached, it waits. Every tool has input and output schemas and MCP
annotations. A call that changes something acts once per
`Idempotency-Key` header, which Core sends; a tool that needs longer than 20 seconds answers
`working`, and the same call asked again gives the result. Lists are cursor-paginated,
and every verdict names the rule that decided it. Tools return ids and counts, never an
applicant's name or phone number. The classes are declared in
[`deploy/resana/product.yaml`](deploy/resana/product.yaml) (`tools:`), which Core's gateway reads.
An assistant may also call Fori's `/mcp` directly with a token Core bound to it (RFC 8707):
`/.well-known/oauth-protected-resource` names Core, and a call without a token gets `401` with
`WWW-Authenticate: Bearer resource_metadata=…`.

### Local reviews

Apply migrations through `0013` to the API before using the updated manager. Two different eligible owners or administrators review high-impact assistant requests. The requester and tracked editors cannot vote on their own work. A refusal in Core is final. Inspect the pending action again after changing an offer. The `FORI_AGENT_APPROVALS_REQUIRED` setting controls the baseline for other requests held locally. Setting it to `2` adds a second vote for those requests as well. Keep the API replicas consistent and resolve or expire pending decisions before rolling back. See [ADR 0019](docs/adr/0019-agent-actions-decided-by-resana-policy.md).

1. Read `GET /v1/agent-actions/{action_id}`. The manager shows `approvals_received`, the
   required count, whether you recorded the first review and your eligibility. Use the
   signed-in user with `fori.profile:read` and the tool's scope for each POST.
2. Send the displayed `expected_approvals` number (`0` or `1`) to
   `POST /v1/agent-actions/{action_id}/approve` with a fresh `Idempotency-Key` per
   intentional decision. A retry with the same key returns the same response. The first
   review returns `pending` with no execution. A second eligible person approves the same
   arguments. An offer batch requires matching current `reviewed` revisions from both people.
   Large batches still require the final approver's step-up code.
3. A qualified reviewer can reject a pending request through `POST /v1/agent-actions/{action_id}/reject`.
   A `409` means to reload and check the current request. If an offer, reviewer eligibility or
   the requested action has changed, reject the held request and create a fresh one.
   A `410` requires a fresh request. Resubmitting a terminal request never runs it again.

## Part of the Resana hire stack

```mermaid
flowchart LR
    core[(Resana Core<br/>identity · orgs · plans · messages · consent · jobs · MCP gateway)]
    kadr[Kadr<br/>talent pool]
    fori[Fori<br/>frontline hiring]
    pazira[Pazira<br/>onboarding]
    moaref[Moaref<br/>referrals]
    fori -- "POST /jobs · /grants · PUT /hires · /messages · /policies/check" --> core
    core -- "core.job.* · core.application.* · core.message.* · core.dsr.requested · core.org.closed" --> fori
    fori -- "POST /v1/transfers (kadr.transfers:write)" --> kadr
    fori -- "fori.candidate.hired" --> pazira
    pazira -- "pazira.onboarding.completed" --> fori
    moaref -- "fori.hires:read" --> fori
```

| Published | When |
| --- | --- |
| `fori.job.published`, `fori.job.closed` | an opening goes live or closes (ids only) |
| `fori.application.received`, `fori.application.status_changed` | an application arrives or moves |
| `fori.interview.booked` | an applicant books a slot |
| `fori.candidate.hired`, `fori.candidate.started` | an offer is accepted; the first day happened |
| `fori.agent_action.decided` | an agent's outward or critical request was decided |
| `fori.voice_screening.requested` | only on a legacy deployment with a voice dispatcher, after human approval |

Fori consumes these events, each once by its id:

- from Core: `core.message.failed`, `core.message.delivered`, `core.message.received`,
  `core.contact.unsubscribed`, `core.dsr.requested`, `core.consent.revoked`,
  `core.user.deleted`, `core.member.removed`, `core.org.closed`, `core.product.installed`,
  `core.product.uninstalled`, `core.job.published`,
  `core.job.closed`, `core.application.created`, `core.application.status_changed`,
  `core.application.withdrawn`, `core.entitlement.changed`, `core.connection.failed`,
  `core.connection.revoked`, `core.file.scanned`, `core.document.parsed`,
  `core.document.rendered` and `core.ai.budget_exceeded`;
- from Pazira: `pazira.onboarding.completed`.

Core v2 does not emit `core.realtime.screening.completed`. Its transcript notifications do
not carry structured answers. Fori listens for that event only with both legacy integrations
and voice screening enabled, on a deployment with a compatible dispatcher.

Fori acts for an organisation only while Resana has it installed there: Core installs it when the
organisation is created through Fori's sign-in, at a plan change or checkout, or when an owner or
admin installs it. Otherwise Core refuses Fori's service token, and Fori answers `409
not-installed` until Fori is installed. When an admin uninstalls Fori (`core.product.uninstalled`),
Fori pauses the organisation's live channels and queued texts, its scheduler and jobs skip it, its
public pages show the opening as paused, and the console shows a banner. A reinstall
(`core.product.installed`) resumes all of it. An erased account or a closed organisation leaves a
tombstone, so a replayed event brings nothing back.

Core checks a scope on every Platform API route. `fori-api` lists in
[`deploy/resana/product.yaml`](deploy/resana/product.yaml) the core scopes of the routes Fori
calls and no others, a `:read` where reading is all it does; a unit test checks the list against
Core's route table. A refused scope (`403 insufficient_scope`) makes Fori ask once for a new token,
then log `platform_scope_missing` with the scope. The manager's client carries only what a person
does in Resana around Fori, and `core.admin` for staff who name it.

Fori defines the Kadr hand-over contract in
[`contracts/kadr/transfers.openapi.yaml`](contracts/kadr/transfers.openapi.yaml) and the JSON
Schemas of its events in [`contracts/events/`](contracts/events).

## Tests

```bash
make test          # pytest: unit + integration (Testcontainers, PostgreSQL 18) + contract; Vitest
make e2e           # Playwright + axe (WCAG 2.2 AA) for both apps, fa/en, desktop and mobile
make lint          # ruff, mypy --strict, ESLint, tsc, Prettier
```

Coverage gates: 85% for Python, 80% lines for each web app. The booking race
(`test_five_people_racing_for_two_seats_get_two_holds`), RLS isolation and every public flow run
against a real PostgreSQL. Lighthouse budgets in `apps/*/lighthouserc.json`; k6 smoke and the 21:00
peak in [`load/smoke.js`](load/smoke.js).

## Deploy

Every merge to `main` updates a release-please PR; merging it publishes signed multi-arch images
(SBOM, SLSA provenance, cosign) for `api`, `scheduler`, `bot`, `manager` and `apply`, and the Helm
chart to `oci://ghcr.io/resana-ai/charts/fori`, then opens a staging PR in `resana-ai/gitops`.
Production is promoted with the `promote` workflow and rolls out as an Argo Rollouts canary for the
API and both web apps. The chart ([`deploy/helm/fori`](deploy/helm/fori)) runs seven workloads, 14
CronJobs and KEDA for the scheduler and the consumer; apply gets its own host, the bot's egress is
limited to the messenger APIs.

## Observability

OpenTelemetry traces, JSON logs without personal data, Prometheus RED metrics plus
`fori_scheduler_*` and `fori_bot_*`, a Grafana dashboard and SLOs as code (Sloth): API availability
and latency, booking latency, scheduler loops and bot updates — each alert links to a
[runbook](docs/runbooks/README.md).

## Security and privacy

Threat model with the tests that prove each mitigation: [docs/threat-model.md](docs/threat-model.md).
Tenant isolation with PostgreSQL Row-Level Security; phones encrypted and matched by HMAC; OTP
limits against SMS pumping; single-purpose link tokens and device verification for offers and
documents; reject and offers only by a person; no third-party scripts on public pages. When Core
erases a Resana account (`core.user.deleted`), Fori erases what it holds on that person in every
organisation the same hour, answers Core's data request with counts only, and keeps a tombstone so
a replayed event or an old token brings nothing back. A closed organisation (`core.org.closed`)
stops: its openings close, queued texts and future slots are cancelled, links expire, and the API
answers 404. Report vulnerabilities privately (see `SECURITY.md` in `resana-ai/.github`).

## Roadmap

- ClickHouse behind the reports (ADR 0012) once a chain outgrows PostgreSQL for analytics.
- The bot through Core `comms` when its product webhook registry ships (ADR 0015).
- Mini app inside Bale/Telegram for documents and offers; voice answers in the bot.
- Official job-board connectors in Core as partners sign (Divar, Jobinja); until then a person
  posts the boards from Fori's text pack on Core v2, and the old Core's browser companion posts
  them where it is in use.

## Contributing

Conventional Commits (`feat(apply): …`; scopes `api`, `scheduler`, `bot`, `manager`, `apply`,
`ui`, `chart`, `deps`, `docs`, `ci`), squash merge, one approval (two for `deploy/`). Run
`pre-commit install` once. See the pull request template for the checklist.

## License

Proprietary © Resana AI. `packages/ui` and `deploy/helm/resana-service` are Apache-2.0.
