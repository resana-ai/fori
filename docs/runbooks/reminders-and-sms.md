# Runbook: reminders and SMS

For «I never got the SMS» reports, a spike of `core.message.failed`, or a branch whose people did
not confirm.

## 1. Find the person's messages

From the console: application → history. In the database (read-only role):

```sql
SELECT kind, status, due_at, sent_at, attempts FROM scheduled_messages
WHERE application_id = 'app_…' ORDER BY due_at;
```

`pending` past `due_at` → see [scheduler-loops](scheduler-loops.md). `sent` → Core accepted it;
check the delivery in Core `comms` (message id in the row's `data`).

## 2. Common causes

| Symptom                                                | Likely cause                                                             | Action                                                                                                    |
| ------------------------------------------------------ | ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------- |
| Reminders moved to the evening before                  | quiet hours (22:00–08:00): a morning reminder is sent the evening before | expected                                                                                                  |
| `core.message.failed` for many numbers on one operator | SMS provider issue                                                       | Core comms switches provider; the branch's attendance list shows «call» for people without a confirmation |
| One person never receives anything                     | wrong number or they unsubscribed (`core.contact.unsubscribed`)          | the portal link still works; the branch can call                                                          |
| SMS quota exhausted                                    | the plan's included SMS and the wallet are used up                       | entitlement alert to the admin; top up the SMS wallet                                                     |

## 3. Never

Never resend by hand from the database: the idempotency key (`booking_id` + kind) is what prevents
a double reminder; re-queue by setting the row back to `pending` only.
