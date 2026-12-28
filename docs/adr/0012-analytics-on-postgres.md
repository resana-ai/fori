# 12. Reports on PostgreSQL, ClickHouse later

- Status: accepted
- Date: 2026-10-22

## Context

The doc's `fori-analytics` consumes `fori.*` and the private `fori-int.funnel` topic into ClickHouse
fact tables for the funnel, attendance, channels, rule impact and fairness.

## Decision

Reports run as aggregate-only SQL on PostgreSQL behind `services.analytics.Analytics`: the funnel
beacons (`POST /v1/public/events`, no personal data, no cookie) land in `funnel_events`, the rest
comes from indexed tables (applications, bookings, decisions). Groups under the k-anonymity
threshold are suppressed, and fairness is reported only as aggregates (four-fifths ratio).

## Consequences

One store to run and back up; numbers are consistent with the console immediately. At one
organisation's volume the queries stay in tens of milliseconds. A ClickHouse implementation fed by
`fori-int.funnel` can replace the `Analytics` class without changing the API or the reports.
