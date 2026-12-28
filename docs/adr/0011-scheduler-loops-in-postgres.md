# 11. Scheduler loops over PostgreSQL rows, no reminder queue in Redis, no gRPC

- Status: accepted
- Date: 2026-10-22

## Context

The doc's `fori-scheduler` keeps a time-ordered reminder queue (a Redis sorted set), serves a gRPC
API to `fori-api` and scales with KEDA on Kafka lag and queue length.

## Decision

Every timed message (24-hour check, morning-of reminder, waitlist offer, no-show rebooking, document
nudges) is a `scheduled_messages` row with `due_at` and a deterministic idempotency key
(`booking_id` + kind), written in the same transaction as the booking that needs it — so a
cancelled booking deletes its reminders atomically. `fori-scheduler` runs small loops (holds,
reminders, waitlist, no-shows, rolling slot generation, exports): per-row work claims rows with
`FOR UPDATE SKIP LOCKED`, daily work holds a PostgreSQL advisory lock, so any number of replicas is
safe. The API calls the scheduling services in-process; there is no gRPC service.

## Consequences

- One source of truth, transactional with the booking; replays send nothing twice
  (`test_quiet_hours_move_early_morning_reminders_to_the_evening_before`,
  `test_unanswered_waitlist_offers_expire_and_three_remove_the_person`).
- KEDA scales the scheduler on CPU plus a cron window for the evening peak; the
  `fori_scheduler_due_messages` gauge shows the backlog and `ForiSchedulerLoops` alerts on errors.
- The scheduler image carries the API package; both are released together.
