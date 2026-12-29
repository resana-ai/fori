# Runbook: booking integrity

For «the slot shows more people than seats», «my seat disappeared» or a waitlist that does not move.
PostgreSQL is the only source of truth for holds and bookings (ADR 0010).

## 1. Check a slot

```sql
SELECT s.id, s.capacity, s.effective_capacity, s.booked_count,
       count(*) FILTER (WHERE b.status IN ('booked','confirmed')) AS booked,
       count(*) FILTER (WHERE b.status = 'held' AND b.hold_expires_at > now()) AS live_holds
FROM slots s LEFT JOIN bookings b ON b.slot_id = s.id
WHERE s.id = 'slt_…' GROUP BY s.id;
```

`booked + live_holds` can exceed `capacity` only up to `effective_capacity` (the branch's
overbooking factor from its 30-day attendance); never beyond it.

## 2. Common causes

| Symptom                               | Likely cause                                                                                         | Action                                                                                                  |
| ------------------------------------- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| A seat «disappeared» after 10 minutes | the hold expired before the person confirmed                                                         | expected; they book again from the portal                                                               |
| More people than seats at the branch  | overbooking factor > 1 for a branch with many no-shows                                               | lower it in the branch's scheduling settings; the next generated slots follow                           |
| Waitlist not moving                   | the next person was offered a seat and has 30 minutes to answer; three unanswered offers remove them | expected; `waitlist_entries.status = 'offered'` with `offer_expires_at` shows who is deciding           |
| Bookings on a cancelled slot          | the branch cancelled the slot                                                                        | the cancel moved people to the nearest alternative and told them by SMS; check `bookings.cancel_reason` |

## 3. Never

Do not edit `bookings` or `booked_count` by hand. Use the console (cancel, move, mark no-show) or
the API so events, reminders and the waitlist stay consistent.
