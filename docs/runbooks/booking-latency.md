# Runbook: ForiBookingLatency

**Alert:** fewer than 99% of booking requests (`POST /v1/public/applications/{token}/bookings`, hold
and confirm) finish within 250 ms. Usually the 21:00 peak after an ad goes out on a big channel.

## 1. Look

- Grafana → _Fori — service health_: p95/p99 of the bookings route next to its request rate; is
  one slot or one branch taking the traffic (Tempo: `http.route` + the `slot_id` span attribute)?
- PostgreSQL: lock waits on `slots` rows (ADR 0010 — a hold locks one slot row for one count):

  ```sql
  SELECT pid, wait_event_type, wait_event, now() - query_start AS waiting, left(query, 80)
  FROM pg_stat_activity WHERE datname = 'fori' AND wait_event_type = 'Lock' ORDER BY waiting DESC;
  ```

## 2. Common causes

| Symptom                           | Likely cause                                   | Action                                                                                                            |
| --------------------------------- | ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| Lock waits on one `slots` row     | hundreds of people racing for one popular slot | expected and bounded; open more capacity for that branch (capacity template or an extra slot) so the race spreads |
| All routes slow, API CPU at limit | the peak outgrew the HPA                       | `kubectl get hpa -n fori`; raise `maxReplicas` in gitops for the event                                            |
| Pooler at its connection limit    | too many API pods for `max_connections`        | raise the PgBouncer pool or `max_connections` in the chart's `postgres` values                                    |
| Slow after a deploy               | regression                                     | `kubectl argo rollouts abort fori-api -n fori`                                                                    |

## 3. Follow up

Add the scenario to `load/smoke.js` (`peak`) with the observed arrival rate and check the threshold
holds on staging before the next big campaign.
