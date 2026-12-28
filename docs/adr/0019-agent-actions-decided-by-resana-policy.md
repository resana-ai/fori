# 19. Agent actions: Resana's policy decides, Fori acts once

- Status: accepted
- Date: 2026-12-08

## Context

Fori's MCP tools have a class: `read`, `write`, `outward` or `critical` (the manifest's `tools`,
README "AI and agents"). `outward` and `critical` tools reach people or money: they publish an
ad, text applicants, send an offer or hand someone to Kadr. An agent should not do these things
on its own.

Agents reach Fori in two ways:

- **Through Resana Core's MCP gateway.** Core exchanges the person's token for one for Fori
  (RFC 8693, `act` = Core and the agent). For an `outward` or `critical` tool, Core holds the
  call in its approvals until a person decides, before it calls Fori.
- **Directly at Fori's `/mcp`**, with a token Core issued for that resource.

Core also answers `POST /policies/check`. The answer is `allow` when a person approved this
call in Resana or gave the agent that autonomy, `approval` when a person must decide, and
`deny` when the agent may not do it.

Before this ADR, Fori always held these tools for a person in fori-manager. That meant a call a
person had already approved in Resana waited a second time in Fori, and Fori never asked Resana
what an organisation allows its agents to do.

## Decision

- Every `outward` or `critical` call is checked with the caller's own permissions and kept as an
  `AgentAction`, which records the agent, the agent run, the arguments and a summary.
- For an agent, Fori then asks Resana's policy:
  - `allow`: Fori runs the call now, with the permissions of the person the agent acts for, and
    records it as executed. Core allows an approved call once, so the same call again waits for
    a person again.
  - `deny`: Fori rejects the action.
  - `approval`, any other answer, or a run that needs a person (a missing permission, a step-up
    code): the action stays pending, and a person approves or rejects it in fori-manager. On
    approval it runs with the approver's permissions.
- If Core cannot be reached, the action waits for a person. Fori never acts outward because a
  check failed.
- A person calling the tool directly (no agent) keeps the old flow: the action waits in
  fori-manager.
- Every decision is audited with the agent and run, and published as
  `fori.agent_action.decided`. The idempotency key makes a retried tool call return the same
  action instead of acting twice.

## Consequences

- An approval in Resana is the only approval an agent's call needs, and Fori acts on it exactly
  once. `apps/api/tests/integration/test_mcp_gateway.py` covers this end to end, through Core's
  gateway with the MCP SDK client and Core's own sign-in and consent pages.
- What an organisation lets its agents do is set in Resana, not in each product.
- A tool's answer can be `executed`, `failed` or `rejected` as well as `pending_approval`.
- Core gap: while Core holds a call, its gateway answers with its own structured content
  (`status`, `tool`, `message`, `approval_id`), but it advertises Fori's output schema for the
  tool. MCP clients check results against that schema. Until Core describes held calls in the
  schema it advertises, Fori's `PendingApproval` also allows Core's shape: `action_id` is
  nullable, and `approval_id`, `tool` and `message` are optional fields. This has been reported
  to Core. Fori will tighten the schema again once Core fixes the gateway.
