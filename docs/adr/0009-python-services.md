# 9. Python services, not Go

- Status: accepted
- Date: 2026-10-22

## Context

The product doc draws `fori-api`, `fori-scheduler` and `fori-bot` as Go services. The engineering
handbook's product template, which every hire product starts from (Moaref, Pazira, Fori), is
FastAPI on Python 3.14 with async SQLAlchemy, Alembic, `fori_common` and one CI pipeline.

## Decision

All three are Python. `apps/api` (FastAPI) is the REST API, the MCP server and, with other
entrypoints of the same image, the outbox relay, the event consumer and the CronJobs. The
screening, distribution and analytics "modules" of the doc are packages inside it, as the doc
already says ("module ← `fori-api`"). `apps/scheduler` is a loop worker that imports the API's
domain and services (ADR 0011); `apps/bot` is a small FastAPI app that only calls the public API.

## Consequences

One toolchain (uv, ruff, mypy `--strict`, pytest) and one set of libraries for the three products.
The hot path the doc worried about — a hold at the 21:00 ad peak — is one row lock and one count
in PostgreSQL (ADR 0010), measured by the `ForiBookingLatency` SLO (99% under 250 ms) and the k6
smoke test. If a service ever needs more, the scheduler and the bot are small enough to rewrite
behind the same public API without touching it.
