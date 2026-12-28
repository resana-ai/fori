# Threat model (STRIDE)

Scope: the Fori console (`fori-manager`), the public apply site (`fori-apply`), the API and MCP
server, the scheduler, the Bale/Telegram bot, the event relay and consumer, and their data. Baseline: OWASP ASVS
level 2. Update this document with every high-risk feature (personal data, money, AI actions,
public endpoints).

## Assets

| Asset                                                 | Where                                                                  | Sensitivity |
| ----------------------------------------------------- | ---------------------------------------------------------------------- | ----------- |
| Access tokens ("Sign in with Resana")                 | `httpOnly` cookie on the web origin; `Authorization` header to the API | high        |
| Tenant data                                           | PostgreSQL, isolated per organisation with Row-Level Security          | high        |
| Personal data (names, phones, emails)                 | PostgreSQL; contact keys are HMACs; sensitive fields AES-GCM encrypted | high        |
| Secrets (DB, OIDC client, keys)                       | Vault → External Secrets → Kubernetes Secret                           | critical    |
| Audit trail                                           | Core's tamper-evident audit log (`core.audit.ingest`)                  | high        |
| Candidate link tokens (`/me`, `/c`, `/w`, `/o`, `/d`) | SMS and chat messages; stored as hashes, single purpose, expiring      | high        |
| Phone proofs and device tokens                        | `httpOnly` cookies on the apply host (30 minutes / 30 days)            | high        |
| Documents (ID card, health card)                      | Core `files`, scanned before review; deleted on the retention schedule | critical    |

## Trust boundaries

Browser ↔ console (BFF) · anonymous browser ↔ apply (server actions only) · apply ↔ `/v1/public/*` ·
Bale/Telegram ↔ bot webhook · bot ↔ `/v1/public/*` (service token) · agents ↔ MCP (through Core's
gateway) · API and scheduler ↔ Core Platform API · API ↔ Kafka · everything ↔ PostgreSQL.

## Threats and mitigations

| STRIDE                 | Threat                                            | Mitigation                                                                                                                                                                                                                                         | Test                                                                                |
| ---------------------- | ------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| Spoofing               | Forged or replayed token                          | JWT verified against Core's JWKS: signature, `iss`, `aud`, `exp`; PKCE + `state` on login                                                                                                                                                          | `test_security.py`                                                                  |
| Spoofing               | An agent acting as a person on human-only actions | tokens with an `act` claim are agents; `require(..., human_only=True)` answers 403                                                                                                                                                                 | `test_security.py`                                                                  |
| Tampering              | Cross-tenant writes through a bug                 | RLS `FORCE` on every tenant table with `app.tenant_id`; the app role is not a superuser                                                                                                                                                            | `test_row_level_security_isolates_tenants`                                          |
| Tampering              | Lost updates                                      | `ETag`/`If-Match` with row locks (412 stale, 428 missing)                                                                                                                                                                                          | contract tests                                                                      |
| Repudiation            | "I never did that"                                | every effectful action writes an audit event (actor, agent, action, target)                                                                                                                                                                        | outbox tests                                                                        |
| Information disclosure | Personal data in logs or events                   | structlog redaction processor; events carry ids only; audit `details` hold no personal data                                                                                                                                                        | `test_text_and_phone.py`, outbox tests                                              |
| Information disclosure | Open redirect after login                         | `safeReturnTo` only accepts same-origin relative paths                                                                                                                                                                                             | `oidc.test.ts`                                                                      |
| Denial of service      | Bursts on public endpoints                        | gateway rate limits; cursor pagination capped at 100; request timeouts                                                                                                                                                                             | k6 smoke (`load/`)                                                                  |
| Elevation of privilege | Missing scope or relation checks                  | `require(scope, *relations)` on every route; MCP tools call the same checks                                                                                                                                                                        | `test_reading_tools_are_scoped_paginated_and_explain_the_rules`                     |
| Elevation of privilege | Agent performs an outward or critical action      | MCP tool classes in the manifest; `outward` and `critical` calls are kept as agent actions and run only when Core's policy allows (a person approved the call in Resana) or a person approves them in Fori; Core unreachable: they wait (ADR 0019) | `test_mcp_gateway.py`, `test_publishing_waits_for_a_person_whoever_asks`            |
| Elevation of privilege | A leaked Fori token used against Core             | Core checks a scope on every Platform API route; `fori-api` lists only the core scopes of the routes Fori calls (`:read` where it only reads), the manager's client none it does not use, and `core.admin` is never a default                      | `test_core_scopes.py`, `test_a_call_without_its_core_scope_is_refused_and_reported` |

## Fori-specific threats

| Threat                                                   | Mitigation                                                                                                                       | Test                                                                                                                                             |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| SMS pumping through the public OTP endpoint              | Iranian mobiles only; per number, IP and prefix limits; 3 codes per hour per number; codes lock after 5 tries                    | `test_otp_accepts_only_iranian_mobiles_and_is_rate_limited`                                                                                      |
| Overbooking or a seat sold twice at the 21:00 peak       | a hold locks the slot row and counts live bookings (ADR 0010); one active booking per application (partial unique index)         | `test_five_people_racing_for_two_seats_get_two_holds`, `test_an_expired_hold_cannot_be_confirmed`                                                |
| A forwarded SMS link opens someone's offer or documents  | single-purpose tokens (≥ 90 bits); offers and documents need an SMS code on a new device                                         | `test_the_applicant_answers_on_a_verified_device`, `test_tokens`                                                                                 |
| Answers kept before the phone is proven                  | apply sessions keep answers only after OTP verification                                                                          | `test_an_apply_session_keeps_answers_only_after_the_phone_is_verified`                                                                           |
| A branch manager reading another branch's people         | branch-scoped relations on every route and MCP tool                                                                              | `test_branch_managers_see_only_their_share`, `test_slot_listing_generation_and_shift_lead_scope`                                                 |
| Discriminatory ads (gender, age, looks, ethnicity…)      | a versioned Persian lexicon blocks publishing until fixed                                                                        | `test_a_discriminatory_term_blocks_publishing_until_fixed`                                                                                       |
| Employing a minor illegally or on night shifts           | legal-age rules cannot be switched off; young workers never get night-only shifts                                                | `test_young_workers_never_get_night_only_shifts`, `test_age_branch_and_shift_validation`                                                         |
| An AI agent rejecting people or sending offers           | MCP `send_offer` only prepares a batch; publishing waits for a person; reject needs a human token                                | `test_send_offer_only_prepares_a_batch_for_a_person`, `test_drafts_and_publishing_wait_for_a_person_when_an_agent_acts`                          |
| A bot impersonating a person, or a chat flooding the API | the bot uses a service token with `fori.public:bot`; the API limits per chat (`X-Fori-Chat`); the webhook checks a secret header | `test_the_bot_calls_public_endpoints_with_its_service_token`, `test_duplicates_rate_limits_and_the_secret`                                       |
| Malware in an uploaded document                          | Core scans every file before review; an infected file asks for the document again                                                | `test_an_infected_document_asks_for_it_again`                                                                                                    |
| Scam ads asking candidates for money                     | «report this ad» on every ad; «no employer asks for money» on every public page                                                  | `test_tracking_codes_beacons_reports_and_portal_links`                                                                                           |
| Open redirect through a form's `back` field              | `localePath` keeps redirects inside the app (`//host`, `/\host`, full URLs → home)                                               | `paths.test.ts`                                                                                                                                  |
| Waitlist abuse (holding seats without answering)         | 30-minute offers; three unanswered offers remove the person; a declined slot is never offered again                              | `test_unanswered_waitlist_offers_expire_and_three_remove_the_person`, `test_the_waitlist_is_first_in_first_out_and_a_decline_passes_the_seat_on` |
| Unfair screening going unnoticed                         | weekly four-fifths check, aggregate only, never per person                                                                       | `test_reports_count_the_funnel_attendance_channels_and_branch_health`                                                                            |

## Privacy

- `core.dsr.requested` is handled with export and erasure, then reported back to Core; covered by an
  integration test.
- Retention follows the product doc's "data retention" table (not hired 180 days, documents 30 days,
  voice 30 days, pool 12 months) in the `retention` CronJob
  (`test_deadlines_close_requisitions_and_retention_anonymises`); a person's own export and erasure
  need the same phone (`test_my_data_export_needs_the_same_phone_and_erasure_removes_everything`).
- Applicants are shown to branches by first name until the interview; phones are AES-GCM encrypted
  and matched by HMAC; logs and events carry ids, never names or numbers.
