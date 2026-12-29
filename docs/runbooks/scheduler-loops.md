# Runbook: ForiSchedulerLoops

**Alert:** more than 0.5% of `fori-scheduler` loop runs fail (`fori_scheduler_runs_total{outcome="error"}`).
The loops expire holds, send the 24-hour checks and reminders, offer waitlist seats, mark
no-shows and generate future slots (ADR 0011). A failing loop retries on the next tick; nothing
is lost, but reminders arrive late and expired holds keep seats for longer.

## 1. Look

- Which loop: `sum by (loop) (rate(fori_scheduler_runs_total{outcome="error"}[5m]))`.
- Its logs: `kubectl logs -n fori deploy/fori-scheduler | grep '"loop_failed"'` (the event carries
  `loop` and the exception, never personal data).
- The backlog: the `fori_scheduler_due_messages` gauge, or

  ```sql
  SELECT kind, count(*), min(due_at) FROM scheduled_messages
  WHERE status = 'pending' AND due_at < now() GROUP BY kind;
  ```

## 2. Common causes

| Symptom                                   | Likely cause                                                            | Action                                                                                                    |
| ----------------------------------------- | ----------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `reminders` fails, Core errors in the log | Core `notifications` unavailable                                        | Core status page; messages stay `pending` and go out when Core is back (idempotency keys stop duplicates) |
| `slots` fails for one branch              | a capacity template the generator cannot place (holiday, deleted shift) | fix the template in the console; the next run fills the horizon                                           |
| Every loop fails                          | database unreachable or migrations not applied                          | check `fori-api` readiness and the last migrate Job                                                       |
| Backlog grows, no errors                  | too few replicas for the evening peak                                   | KEDA cron window covers 08:00–23:00; raise `maxReplicas` in gitops                                        |

## 3. Follow up

If one message keeps failing (`attempts` growing), find it by `idempotency_key`, fix the cause and
let the loop retry; past its `deadline` the loop drops it instead of sending something stale.

## Set aside

An event, answer or audit entry that the receiver refuses for good (Core answers 403, 404 or 422, or it is too large for Kafka) is set aside so that the others go on. It keeps its content and a mark in the column `refused` of `outbox`. While Core or Kafka is away nothing is set aside: the rows wait and are sent in order when it is back.

| Mark       | What it is                                      | State                                                                                                    | Alert                        |
| ---------- | ----------------------------------------------- | -------------------------------------------------------------------------------------------------------- | ---------------------------- |
| `entry`    | anything else                                   | closed until you send it again                                                                           | `ForiOutboxRefused` (ticket) |
| `deletion` | about the deletion or export of a person's data | a request, or our answer to it, stays open and is tried again every minute; an audit entry waits for you | `ForiDeletionOpen` (page)    |

`ForiOutboxWaiting` (page) rings when a row without a mark waits too long, `ForiOutboxMeasureMissing` (ticket) when nobody measures. The API reads the numbers from the database (`fori_outbox_refused`, `fori_outbox_oldest_waiting_seconds`), so they survive a restart.

Find the rows:

```sql
SELECT id, topic, key, refused, created_at, published_at IS NULL AS open
FROM outbox WHERE refused IS NOT NULL ORDER BY created_at;
```

The reason is in the log of the time, under the id of the row. Remove the cause first (the company removed the product, a scope is missing, a fault in our code). Then send the row again:

```sql
UPDATE outbox SET refused = NULL, published_at = NULL WHERE id = '...';
```

If it is refused again, the mark comes back. Never delete a row with the mark `deletion`: the person's request is not finished. If the company no longer exists in Core, write that down with the ticket and clear the mark.

The topic `incoming` holds events of the bus that could not be handled five times. They are handled again here and never go on the bus.

Before you go back to the version without the mark, finish the open rows: the step back closes the rows only this version can work on, and keeps them.
