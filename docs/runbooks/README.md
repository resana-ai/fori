# Runbooks

One runbook per alert; every SLO's `runbook` value in `deploy/helm/fori/values.yaml` links here.

| Alert                 | Runbook                                    |
| --------------------- | ------------------------------------------ |
| `ForiApiAvailability` | [api-availability.md](api-availability.md) |
| `ForiApiLatency`      | [api-latency.md](api-latency.md)           |
| `ForiBookingLatency`  | [booking-latency.md](booking-latency.md)   |
| `ForiSchedulerLoops`  | [scheduler-loops.md](scheduler-loops.md)   |
| `ForiBotUpdates`      | [bot-updates.md](bot-updates.md)           |

Product operations:

| Situation                                                     | Runbook                                      |
| ------------------------------------------------------------- | -------------------------------------------- |
| «I never got the SMS», failed deliveries, quiet hours         | [reminders-and-sms.md](reminders-and-sms.md) |
| More people than seats, a lost hold, a waitlist that is stuck | [booking-integrity.md](booking-integrity.md) |

Not an alert: [backup, restore and rollback](backup-restore-rollback.md).
