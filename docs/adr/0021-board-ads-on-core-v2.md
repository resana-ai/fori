# 21. Ads in the company's channels and on job boards on Resana Core v2

- Status: accepted
- Date: 2026-12-17
- Related: [0018](0018-run-on-the-vendored-real-core.md), [0019](0019-agent-actions-decided-by-resana-policy.md),
  [0020](0020-resana-hire-stack.md)

## Context

Fori's ads went to the company's own messenger channel, to Divar and the job boards, and to the
QR poster. Two lines of work met here.

One built that against the old Core (`kadr_platform`): the company's bot was connected in an
integrations hub, and a browser the company paired (the browser companion) posted the ads on
boards that have no API with the company's own account, read their applicants and closed the ads.
It also added the tools `post_opening` and `import_applicant`, the "Job boards" group of the
requisition form and the per-opening channel state.

The other moved Fori onto Resana Core v2 (ADR 0018): the registration is a manifest, tests run on
the vendored Core, and nothing stands in for it. Core v2 has connections and connectors
(`/connections`, `/connectors/{provider}/{action}`, `/connectors/{connection_id}/messages`), and
read in its `connectors.py`:

- a Telegram, Bale or Eitaa channel is a connection of kind `messenger_channel`; the connector's
  `post` puts text in it with an "apply" button that opens a URL, and `update`, `remove` and
  `status` act on that post;
- any other provider answers `404 no_connection`: "has no API integration; use guided manual
  posting". There is no job-board connector, no integrations hub and no companion.

## Decision

- **Ads in a company channel** use Core v2's connector: Fori lists the active
  `messenger_channel` connections (`GET /connections`), `post`s with the tracking link as the
  button, keeps Core's post reference on the publication and, when the opening is filled or
  closed, `update`s that post to say so. `own_channel` is the first such channel and
  `board:telegram`, `board:bale` and `board:eitaa` name one each. A channel that is not connected,
  or no longer active, makes the publication `unavailable`, never an error for the other channels.
- **Job boards without an API** (Divar, Jobinja, e-Estekhdam, Karboom, JobVision, IranTalent,
  Quera) stay channels of their own (`board:<name>`), so the requisition form's "Job boards"
  group, the default channels and the `post_opening` tool read the same on every Core. On Core v2
  their mode is `guided_manual`: Fori writes the ad's text for the board, a tracking code and a
  task for a person ("I posted it", then "remove it" when the opening closes).
- **The old Core's two features stay as code and are off:** `FORI_LEGACY_CORE_INTEGRATIONS`
  (`LEGACY_CORE_INTEGRATIONS` for the console) turns on the hub (the company's bot, also Rubika)
  and the browser companion (mode `companion`, the `core.companion.*` events, the six-hour
  applicant reads, the settings page and its proxy). With it on, a board with no partner API is
  `companion`, as before. With it off, none of those calls is made, `GET /openings/{id}/companion`
  answers `available: false`, and a publication that was posted while it was on is closed in Fori
  with a note to close the ad on the board by hand. Their client lives in `platform/legacy.py`,
  apart from `platform/http.py`, whose every call is held to Core v2's route table by
  `tests/unit/test_core_scopes.py`.
- **The same switch covers what else calls the old Core's API:** the Copilot dock, the briefing,
  "Explain", the AI classifier and "Draft with AI" (`/platform/v1/copilot/*`) and the company's
  brand color (`/platform/v1/public/orgs/{org}/appearance`). Core v2's Copilot is a page of Core's
  own: the command menu still hands a question to it through `RESANA_COPILOT_URL`.
- **The tools** `post_opening` (outward) and `import_applicant` (write), with `pause_opening`,
  `list_branches`, `list_requisitions` and six report reads, run on the mechanics of ADR 0019:
  classes in `deploy/resana/product.yaml`, an idempotency key on every effectful call, and
  `post_opening` held for Resana's policy or a person before it posts.
- **`ecosystem/` is removed.** The bundle (version 0.5.0: compose, Helm and a Keycloak realm for
  the old Core and its brokered sign-in) describes a platform that no longer runs, and Resana
  Core v2 ships its own compose and Helm services. ADR 0020 keeps the reasons for the tiers.
  `FORI_CORE_REGISTER` and the PUT of the old manifest are gone with it.

## Consequences

- On Core v2 nobody can post a board ad for the company without a person: the text pack is the
  best Core v2 allows. The old Core's browser companion remains for installs that still run it;
  when Core v2 gets a board connector, `publish_channel` gains one `connector_action` branch.
- The tests of channel posts answer `GET /connections` and the connector's actions with Core v2's
  shapes (`apps/api/tests/oldcore.py`), because Core v2 verifies a bot token with Telegram or
  Bale when a channel is connected and this machine cannot reach them. This is the one place a
  test stands in for part of Core, a narrow exception to ADR 0018's rule for the last hop Fori
  does not control; everything else in those tests reaches the real Core. The old Core's hub and
  companion are tested against the same kind of answer, since that Core is not run any more.
- A job board's applicants arrive through the tracking link, or through `import_applicant`
  when an agent or a person reads a board page.
