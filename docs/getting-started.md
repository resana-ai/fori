# Fori · Check capacity

[README](../README.md) · [Interactive guide](explore.html) · [API and tools](../apps/manager/public/reference/index.html) · [Agent permissions](agent-actions.md)

Open one hiring request for several branches, let applicants reserve a time and give each manager a shift roster.

> **راهنمای فارسی**
> برای چند شعبه درخواست نیرو بسازید، ظرفیت هر شیفت را مشخص کنید و حضور و نتیجهٔ مصاحبه را ثبت کنید. فایل [راهنمای تعاملی](explore.html) را از پوشهٔ پروژه در مرورگر باز کنید و «فارسی» را انتخاب کنید.

## Install for development

Use Docker with Compose v2.22 or newer for watch mode and Make. The development stack supplies its own Core, database, storage, workers and mail inbox. Stop other development stacks using the same host ports before starting this checkout.

```sh
make dev
```

Keep the foreground process running. In a second shell, open [the console](http://localhost:3000), [the applicant site](http://localhost:3002) and [Core](http://localhost:8080). The API uses port 8000. Use `docker compose ps` to inspect the development services. For isolated sample data only, run `make seed-demo` with the locked Python dependencies installed. The [demo roles](../DEVELOPMENT.md#quick-start) let you compare headquarters with a branch manager.

Check [Mailpit](http://localhost:8025) for the test codes. Keep bot tokens and delivery providers unset while testing. Press Ctrl+C to end watch mode. `docker compose stop` stops the services and retains their volumes.

## Fill the last seat at a branch

1. As a recruiter, create a requisition with two branches. Give one branch a single remaining interview place and choose the manager responsible for it.
2. Open the public application in a separate browser profile. Use a fictional mobile number and read its local verification code in Mailpit. Pick that branch and confirm one available time.
3. Refresh the branch day view and the applicant portal. Both should show the same appointment. A second applicant cannot confirm the same last place.
4. Record attendance and a decision. If you plan to refer the applicant to Kadr, verify separate permission to share contact details, inspect the selected role and confirm the handoff only once.

<details>
<summary>See the dark-mode interface</summary>

![Fori branch hiring and shift-booking home in dark mode](images/resana-dark.png)

</details>

## System design

```mermaid
flowchart LR
    HQ["HQ recruiter"] --> Manager["Branch console · 3000"]
    Phone["Applicant"] --> Apply["Mobile application · 3002"]
    Manager --> API["Fori API · 8000"]
    Apply --> API
    API --> Capacity["Seat holds and bookings"]
    Capacity --> PG[("PostgreSQL")]
    PG --> Relay["Outbox and reminders"]
    API --> Core["Core identity and approval"]
    Relay --> Core
    Core --> Inbox["Private development mailbox"]
    API -->|Consented transfer| Kadr["Kadr intake"]
```

The booking API owns the capacity check. Rendering an available time does not reserve a seat. A hold expires, and confirmation rechecks available capacity. Branch membership limits who can see the roster. A manager’s hiring decision does not by itself give permission to share a mobile number with another product.

## Connect to Core

Read [the registration](../deploy/resana/product.yaml) to check the browser callback, API audience, tools, scopes and events. The web origin, the service URL seen by Core and the Core URL seen by the service are separate settings. Verify every URL from the process that uses it. A server running inside a container resolves `localhost` to itself.

The bundled instance is suitable for an isolated branch exercise. In a connected workspace, Kadr can receive a referral only when the chosen role and the applicant’s contact permission are valid. Check the receipt and the destination before retrying.

## Follow a request

Open [the local walkthrough](explore.html) from the checkout. Choose **System design** to inspect the sign-in, API, storage and agent boundaries. In **Reference**, select a category, then press `/` to search. Follow a result to inspect its exact parameters and response. A listed operation can require an active installation, a particular role or separate provider configuration.

| Observation                                          | First check                                                                                                                         |
| ---------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| The app opens but sign-in returns to the wrong place | Compare the public issuer and exact callback with [the registration](../deploy/resana/product.yaml). Check the port and scheme.     |
| A record is missing                                  | Check the owning account, workspace, date range, status filters and visibility. Confirm the same user can open the original record. |
| The assistant cannot perform a task                  | Check the [action policy](agent-actions.md), enabled tools and granted scopes. Preserve the draft if a provider is unavailable.     |
| A response was interrupted                           | Reopen the record to check its status. Compare the action and receipt before repeating anything that can create a second request.   |

## Related guides

- [Search and filters](workspace-search.md)
- [Product behavior](product.md)
- [Privacy boundaries](threat-model.md)
