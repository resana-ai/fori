# Architecture decision records

| #                                                      | Decision                                                                                                              | Status             |
| ------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------- | ------------------ |
| [0001](0001-record-architecture-decisions.md)          | Record architecture decisions                                                                                         | accepted           |
| [0002](0002-vendored-platform-packages.md)             | Vendor `@resana/ui` and `resana-service` until they are published                                                     | accepted           |
| [0003](0003-typescript-7-and-classic-tooling.md)       | TypeScript 7 for the apps, 6.0 only inside lint and codegen tools                                                     | accepted           |
| [0004](0004-migrations-inside-the-api-package.md)      | Alembic migrations ship inside the API package                                                                        | accepted           |
| [0005](0005-session-gate-in-next-proxy.md)             | The session gate lives in `src/proxy.ts`; the browser never sees a token                                              | accepted           |
| [0006](0006-in-process-core-stand-in.md)               | An in-process stand-in for Resana Core in dev, compose and tests                                                      | superseded by 0018 |
| [0007](0007-persian-first-locale.md)                   | Persian first: no Accept-Language redirect                                                                            | accepted           |
| [0008](0008-lean-runtime-images.md)                    | Lean runtime images                                                                                                   | accepted           |
| [0009](0009-python-services.md)                        | Python services, not Go                                                                                               | accepted           |
| [0010](0010-bookings-and-holds-in-postgres.md)         | Holds and bookings in PostgreSQL, not Redis                                                                           | accepted           |
| [0011](0011-scheduler-loops-in-postgres.md)            | Scheduler loops over PostgreSQL rows; no Redis queue, no gRPC                                                         | accepted           |
| [0012](0012-analytics-on-postgres.md)                  | Reports on PostgreSQL, ClickHouse later                                                                               | accepted           |
| [0013](0013-two-web-apps-and-no-javascript-apply.md)   | Two web apps on two hosts; apply works without JavaScript                                                             | accepted           |
| [0014](0014-one-schema-with-row-level-security.md)     | One schema with Row-Level Security for every module                                                                   | accepted           |
| [0015](0015-bot-on-the-messenger-apis.md)              | `fori-bot` talks to the Bale and Telegram Bot APIs directly                                                           | accepted           |
| [0016](0016-posters-rendered-in-the-api.md)            | QR posters are rendered in the API as SVG                                                                             | accepted           |
| [0017](0017-uploads-through-the-apply-server.md)       | Document uploads go through the apply server                                                                          | accepted           |
| [0018](0018-run-on-the-vendored-real-core.md)          | Fori runs against the vendored, real Resana Core; no stand-ins                                                        | accepted           |
| [0019](0019-agent-actions-decided-by-resana-policy.md) | Agent actions: Resana's policy decides, Fori acts once                                                                | accepted           |
| [0020](0020-resana-hire-stack.md)                      | Fori joins the Resana Hire Stack (Tier A); the Keycloak bundle part is superseded                                     | superseded in part |
| [0021](0021-board-ads-on-core-v2.md)                   | Ads in the company's channels and on job boards on Core v2; the old Core's hub and browser companion behind a setting | accepted           |
