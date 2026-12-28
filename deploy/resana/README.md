# Fori deployment

Map the manager console on port 3000 to `FORI_WEB_URL`, the separate apply service on port 3000 to `FORI_APPLY_URL` and the API on port 8000 to `FORI_API_URL`. The API accepts requests at the root of its own origin. Set `FORI_MCP_ALLOWED_HOSTS` to a JSON array containing only the API hostnames Core uses. The manager OAuth redirect path is `/api/auth/callback`. The manager uses a public PKCE client.

Configure `FORI_DATABASE_URL`, `FORI_REDIS_URL`, `FORI_SESSION_SECRET`, `FORI_SECRET_KEY` and `CORE_CLIENT_SECRET_FORI_API`. Keep the service credential consistent with Core. The relay, consumer and scheduler share the same database and broker. Fori relies on Core for uploaded file checks and AI. Keep the production protection against unscanned documents enabled. Automatic board posting via the earlier browser companion stays disabled with Core v2.

Set the optional `FORI_KADR_API_URL` to the same value as Core’s `KADR_API_URL` for the cross-product transfer flow. The Kadr manifest must allow `fori` on `kadr.transfers:write` and the same organization must install both products. Companion links use `KADR_WEB_URL` and `NIROO_PUBLIC_URL`.

## Refer an applicant to Kadr

With the optional API URL unset, the manager hides the referral form and the Fori API returns `409 integration-unavailable` on referral. The rest of Fori operates independently of Kadr.

With both products installed, publish a Kadr job. In Fori, open a consenting applicant in an eligible state as an HQ recruiter. In **Refer to Kadr**, search by job title. Review the city and paused label before selecting a result. Changing the query or page clears the selection. The confirmation shows the exact destination and reminds you which details will be shared. Cancel to make another selection. No candidate data is sent during the search. A successful transfer removes the action. A failed partner call leaves it available.

- Use `GET /v1/applications/{id}/kadr-job-search` or the read-only `search_kadr_jobs` assistant tool. An HQ recruiter with `fori.applications:read` and a current applicant opt-in is required on every page. Kadr returns only the shared organization’s open and paused jobs that allow referrals. The optional `q` is a title query of at most 100 characters. The API defaults to 20 results and accepts `limit` from 1 through 100. Assistant results are capped at 20. Pass the opaque `next_cursor` as `cursor` for the same query until it is absent or null. Clear the cursor after changing the search or receiving a cursor error.
- The earlier `GET /v1/applications/{id}/kadr-jobs` and `list_kadr_jobs` retain the unpaged response for compatibility. Upgrade Kadr to the paginated transfer endpoint for title filtering and access beyond the first 100 jobs.
- Submit `POST /v1/applications/{id}/kadr-transfer` with `{"job_id":"…"}` and an `Idempotency-Key`. Send the same key to retry the same request. The receipt identifies the candidate, destination application, job and consent grant.
- An agent may propose a transfer using `propose_kadr_transfer` with `application_id` and `job_id`. A person approves the destination. The note is private to the review.

Fori checks opt-in, expiration and transfer status, creates the Core grant, and revokes it if Kadr refuses. Kadr checks service provenance and records the consent reference. Core v2 restricts grant checks to the issuer. Automatic revocation propagation to an already imported Kadr record remains open. The [wire contract](../../contracts/kadr/transfers.openapi.yaml) covers this flow.

## External Core launch

Use `compose.production.yaml` from this repository as the Coolify Compose path. The development Compose file starts a separate identity system. The production file expects an existing Resana Core v2, PostgreSQL, Redis or Valkey, and a Kafka-compatible broker on a private network. It exposes container ports to the deployment proxy. It does not publish database ports or configure DNS.

1. Copy `deploy/resana/product.yaml` to Core's product manifest directory and include it in `CORE_PRODUCT_MANIFESTS`. Set the same public URLs and matching OAuth secrets on Core and this application. Require HTTPS origins without a trailing slash. `CORE_PUBLIC_URL` must exactly match the token issuer. `CORE_INTERNAL_URL` must reach the same Core service, including `/oauth/token`, `/.well-known/jwks.json` and `/platform/v1`.
2. Provision the data services. Pass SQLAlchemy async URLs beginning with `postgresql+asyncpg://` to Python. Set `KAFKA_BOOTSTRAP` to the broker address and configure a dedicated Redis database. Protect all services with network controls. Supply the environment through the deployment secret manager. Use random, unrelated keys of at least 32 bytes. Never copy development credentials to a deployment.
3. Validate with `docker compose -f compose.production.yaml config --quiet` in a deployment sandbox. Run the migration service once, let the API health check pass, and verify sign-in, organization access and sign-out with an isolated account. Check the registered product URL and the MCP endpoint from Core. Verify webhook reachability and real message delivery with test recipients before enabling outbound channels.
4. The optional companion URLs configure links to the other tools. Build and run the web service with the same public URLs so pre-rendered pages and dynamic routes agree. Rebuild after a public URL change. No provider key belongs in a frontend build argument.

Read the acceptance criteria in the suite's `docs/hire` directory. The root integration report lists the evidence from OpenSandbox and remaining checks. The Compose definition has passed configuration validation. Deployment, resource sizing and third-party delivery remain unverified.

## Optional AI ad editing

The authenticated preview endpoint `POST /v1/requisitions/{id}/ad-preview` accepts `"polish": true`. The API registers `prompts/fori/ad_polish` when first used. Only the Fori service account needs `core.ai:write` and `core.ai:use`. Core checks the prompt namespace, deduplicates versions and attributes completions to the requesting organization. Configure the model and spending limits on Core. Keep the provider credential there.

The source announcement remains available when Core is unavailable, the response is malformed or the proposed text fails the numerical, location, URL or policy checks. These checks cannot detect every semantic change. Review a suggestion before publication. The endpoint does not publish anything.

## Prepare a branch handover

In **Applications**, open **Branch follow-ups**. Filters and saved views limit the planner to the current page. Review approaching or past appointments, decision and trial records, items flagged for review and applications pending for at least three days. Select a row to open its applicant. Checking an item hides it locally until **Restore** or a reload. **Copy counts only** copies the remaining action counts, excluding names, masked numbers, branch names and IDs.

On a requisition with openings, choose a branch in **Branch ad preview** to generate the original announcement. To compare an AI edit, explicitly select the checkbox before requesting another preview. No publication or messaging occurs. The text remains available for manual review when the model fails.

## Prepare a read-only Copilot review

The first dashboard section is **Hire Copilot**. Choose **AI hiring review** to request an AI recommendation based on aggregate hiring counts, or **Hiring activity** to see the counts and connected products without using a model. Both start with 30 days and also accept 7 or 90 days. **Market comparison** asks for a public role in Core. These options work with a linked organization even before the first hire. The command menu filters the same three options without sending typed searches to Copilot.

Choose **Find branch bottlenecks** on the dashboard or open **Branches**, then choose an active branch and select **Preview in Copilot**. The `fori_branch` playbook calls `fori.get_branch_funnel` for that branch. The link uses the opaque branch ID. The name and address stay in Fori.

The manager checks `GET /v1/me?include_mcp=true`. It displays the branch review only when the current organization belongs to the signed-in user and Core returns the MCP entitlement. Chain and Enterprise include MCP in the standard manifest. The MCP handler rechecks the plan and branch permissions when the user starts the playbook. Include the exact host and port used by Core in `FORI_MCP_ALLOWED_HOSTS` as a JSON array. Set `FORI_MCP_RESOURCE_URL` to the registered MCP endpoint.

Production Compose sets `RESANA_HIRE_COPILOT_URL` at runtime to the public Core origin plus `/copilot`. The launcher stays hidden without a valid endpoint. Outside local development this requires HTTPS. Configure Core with its Hire Copilot playbooks, registered MCP tools and a running agent worker. The link uses the signed-in organization, chosen language and playbook. The optional input travels in the URL fragment through sign-in. Verify the workspace and selected input in Core before choosing **Start**. Opening the link alone does not run a tool.
