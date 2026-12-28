# 14. One schema with Row-Level Security for every module

- Status: accepted
- Date: 2026-10-22

## Context

The doc gives `fori-distribution`'s `Publication` its own schema and the modules their own stores.

## Decision

All tables live in one PostgreSQL schema owned by `fori`. Every tenant table has
`FORCE ROW LEVEL SECURITY` keyed on `app.tenant_id` (43 tables); the application role is not a
superuser. Cross-tenant reads that the product needs (a public ad by slug, a token, a branch QR
code) go through `find_across_tenants`, which runs with a dedicated policy and binds the session to
the row's tenant before anything else is read.

## Consequences

One migration history, joins across modules without duplication, and tenant isolation that does
not depend on every query remembering a `WHERE` (`test_row_level_security_isolates_tenants`).
Module boundaries are kept in code (packages and services), not in schemas.
