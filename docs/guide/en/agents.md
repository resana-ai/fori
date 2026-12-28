# Fori · AI agents

[Introduction](index.md) · [Features](features.md) · **AI agents** · [Interfaces](interfaces.md) · [Deployment](deployment.md) · [فارسی](../fa/agents.md)

Two branches share a weekend shift. Enter the required headcount for each branch, compare booked interviews with open slots and record attendance before making an offer or referring someone to Kadr.

<p align="center"><img src="../figures/ai.svg" alt="Request, assistant and review" width="496"></p>

## Try this request

> Review my branches in Fori. Show staffing gaps by branch and separate a scheduled interview from a confirmed start. Do not contact anyone.

Open Copilot and check the active account, product and workspace. Choose a record you can inspect yourself. If several records match, identify the intended one before continuing.

![Fori](../../images/assistant-guide.png)

## Find Fori branches

```mermaid
sequenceDiagram
    actor Person
    participant Run as Workflow
    participant P0 as Fori
    Person->>Run: fori_branches
    Note over Person,Run: Check account, permissions and inputs
    Run->>P0: list_branches
    P0-->>Run: Result or request for review
    Run-->>Person: Inspect the record and any outstanding decision
```

The diagram follows the published workflow definition. A free-form model request can choose a different route. Read the inputs and tool order below before starting.

Check the branch, shift and recipient on the approval card. Two independent eligible reviewers must agree on a high-impact local action. A first approval alone leaves it pending.

Check capacity before offering a slot. For a transfer to Kadr, verify consent and the receiving job. A first reviewer can leave the action pending. Only a separate eligible reviewer can complete the second decision.

## Registered workflows

### Review branches and recent hires

`staffing` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `fori.list_branches`
2. `niroo.list_hires`

### Find Fori branches

`fori_branches` · `resana.hire_copilot` · Tool sequence

**Inputs** —

1. `fori.list_branches`

### Review a branch hiring funnel

`fori_branch` · `resana.hire_copilot` · Tool sequence

**Inputs** `branch_id`

1. `fori.get_branch_funnel`

## Access and effects

<p align="center"><img src="../figures/access.svg" alt="Consent, scopes and restrictions" width="496"></p>

The list below describes registered tools. Product installation, consent, delegated scopes and the current role determine what a particular assistant can use. Direct product access and assistant access are checked separately.

`critical` × 18 · `outward` × 25 · `read` × 41 · `write` × 24

For a proposed change, compare the destination, contents, subject and effect with the source. Decline a stale proposal. After approval, open the resulting record in the product. For external actions, check the separate delivery or acceptance receipt.

[Interface and permission inventory](interfaces.md)

## Connect a model in Core

Configure inference on the Core service. Supply the credential through the server's secret manager. Keep it out of the browser, repository, image and logs. Free routes depend on provider capacity and the models currently in its catalogue.

```dotenv
CORE_AI_FREE_MODELS_ONLY=true
CORE_AI_OPENROUTER_DATA_COLLECTION=deny
CORE_AI_TRACE_CONTENT=false
```

For OpenRouter, provide `CORE_AI_OPENROUTER_API_KEY` on the server. Use a synthetic record and inspect the selected route, usage, cost, result and run identifier. A guided workflow may complete entirely through tools. Look for the actual inference receipt to confirm a model call.

## When a run stops

| Symptom | Next check |
| --- | --- |
| Tool unavailable | Check installation, account, scope and consent in that order. |
| Waiting for a decision | Inspect the revision, the eligible reviewer and required votes. |
| Incomplete model response | Keep the original draft. Inspect the finish reason and route capacity. |
| Unknown outcome after retry | Read the run history and target record before submitting another change. |

Watch public booking latency and rejected seat reservations separately. A busy interview window can stress the API while the manager UI stays fast. Verify the last free seat can only be assigned once.

[Introduction](index.md) · [Features](features.md) · **AI agents** · [Interfaces](interfaces.md) · [Deployment](deployment.md)
