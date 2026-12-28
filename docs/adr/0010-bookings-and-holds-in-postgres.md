# 10. Holds and bookings in PostgreSQL, not Redis

- Status: accepted
- Date: 2026-10-22

## Context

The doc puts the booking engine in `fori-scheduler`: an atomic hold in Redis (a Lua script that
decrements the effective capacity, TTL 10 minutes), the durable booking in `fori-api`'s Postgres,
and a reconciliation every 5 minutes because Redis is not the source of truth. That is two stores
to keep in step, a reconciliation job and a gRPC hop (`HoldSlot`, `ConfirmHold`, …) on the hot path.

## Decision

A hold is a `bookings` row in status `held` with `hold_expires_at`. Taking one locks the slot row
(`SELECT … FOR UPDATE`) and counts live bookings — booked, confirmed and unexpired holds — against
the effective capacity (capacity × the branch's overbooking factor) in the same transaction. A
partial unique index allows one active booking per application. Confirming turns the hold into
`booked`; an expired hold simply stops counting and the scheduler sweeps it. Waitlist offers are
holds of `waitlist_hold_minutes` (30) offered FIFO per branch and slot kind.

## Consequences

- No overbooking by construction, even when 500 people race for 8 seats
  (`test_five_people_racing_for_two_seats_get_two_holds`), and nothing to reconcile.
- Valkey stays optional (idempotency keys, caches and rate limits fall back to PostgreSQL).
- The slot row is a hot spot for one slot only; slots are small (≤ 20 seats) and the lock is held
  for one count, so contention is bounded. The `ForiBookingLatency` SLO watches it.
