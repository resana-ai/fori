"""Agent actions follow Core policy and the local independent-review requirement.

An agent (or a person through an MCP client) asks for something that leaves Fori — publishing an
ad, booking people into interviews and texting them, asking for a voice screening, handing someone
to Kadr, sending offers, recording a first day. Fori validates the request with the caller's own
permissions and keeps it as an ``AgentAction``. Resana's policy (Core ``/policies/check``) decides
for an agent: ``allow`` — a person approved this very call in Resana (Core's MCP gateway asks
before it calls Fori) or gave the agent that autonomy — runs ordinary actions with the caller's
permissions. High-impact actions still need two independent local reviewers.
``deny`` refuses it; ``approval`` keeps it pending until a person approves it in Fori, which runs
it with the **approver's** permissions (the approver must be allowed to do it themselves). Every
step is audited with the agent and its run id and published as ``fori.agent_action.decided``.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.agents import AgentAction
from fori_api.platform import Platform
from fori_api.security import Principal
from fori_api.services import action_reviews
from fori_api.services.events import audit, publish
from fori_api.settings import get_settings


@dataclass(frozen=True, slots=True)
class Execution:
    """What an executor gets: the approver's access, the stored arguments and the approval's
    extra answers (e.g. a step-up code for a large offer list)."""

    session: AsyncSession
    platform: Platform
    who: Access
    action: AgentAction
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def arguments(self) -> dict[str, Any]:
        return {k: v for k, v in self.action.arguments.items() if k != "_review"}


Executor = Callable[[Execution], Awaitable[dict[str, Any]]]
EXECUTORS: dict[str, Executor] = {}


def executor(tool: str) -> Callable[[Executor], Executor]:
    """Register what runs when a person approves ``tool``."""

    def register(fn: Executor) -> Executor:
        EXECUTORS[tool] = fn
        return fn

    return register


def requester_type(principal: Principal) -> str:
    return "agent" if principal.agent else principal.kind


async def request(
    session: AsyncSession,
    principal: Principal,
    *,
    tool: str,
    authority: str,
    arguments: dict[str, Any],
    summary: dict[str, Any],
) -> AgentAction:
    """Keep the request for a person; the caller gets ``pending_approval`` and its id."""
    now = clock.now()
    action = AgentAction(
        id=new_id("aga"),
        tenant_id=principal.org_id or "",
        tool=tool,
        authority=authority,
        status="pending",
        approvals_required=(
            2
            if action_reviews.requires_two(tool, summary)
            else get_settings().agent_approvals_required
        ),
        arguments=arguments,
        summary=summary,
        requested_by=principal.sub,
        requested_by_type=requester_type(principal),
        agent=principal.agent,
        run_id=principal.run_id,
        client_id=principal.client_id,
        expires_at=now + timedelta(hours=get_settings().agent_action_hours),
    )
    if action_reviews.requires_two(tool, summary):
        action.arguments = {**arguments, "_review": await action_reviews.source(session, action)}
    session.add(action)
    await session.flush()
    audit(
        session,
        principal,
        tenant_id=action.tenant_id,
        action="agent_action.requested",
        target=action.id,
        details={"tool": tool, "authority": authority},
    )
    return action


def _decided(session: AsyncSession, action: AgentAction) -> None:
    if "call" in action.arguments:  # a kept request may hold a phone number; it is done with
        action.arguments = {}
    elif "_review" in action.arguments:
        action.arguments = {k: v for k, v in action.arguments.items() if k != "_review"}
    publish(
        session,
        "fori.agent_action.decided",
        tenant_id=action.tenant_id,
        action_id=action.id,
        tool=action.tool,
        authority=action.authority,
        status=action.status,
        agent=action.agent,
        run_id=action.run_id,
        decided_at=action.decided_at or clock.now(),
    )


def _open(action: AgentAction) -> None:
    if action.status != "pending":
        raise Problem(
            409, "invalid-transition", f"The action is {action.status}", action_status=action.status
        )
    if action.expires_at <= clock.now():
        raise Problem(410, "action-expired", "Nobody decided in time; ask the agent again")


def human(who: Access) -> None:
    if not who.principal.is_human:
        raise Problem(403, "human-action-required", "A person must decide", requires_human=True)


def _binding(action: AgentAction, reviewed: dict[str, str] | None) -> str:
    """Bind the two decisions to one tenant, request, call, expiry and offer revision set."""
    payload = [
        action.tenant_id,
        action.id,
        action.tool,
        action.authority,
        action.arguments,
        action.summary,
        action.expires_at.isoformat(),
        action.requested_by,
        action.requested_by_type,
        action.agent,
        action.run_id,
        action.client_id,
        action.approvals_required,
        reviewed,
    ]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _require_final(who: Access, action: AgentAction, reviewed: dict[str, str] | None) -> None:
    if action.approvals_required != 2:
        return
    human(who)
    who.require("admin")
    if (
        not action.first_reviewer
        or action.first_reviewer == who.user_id
        or not action_reviews.independent(action, who.user_id)
        or not action_reviews.independent(action, action.first_reviewer)
        or action.review_fingerprint != _binding(action, reviewed)
    ):
        raise Problem(409, "list-changed", "A different administrator must review the same request")


async def _review_offers(
    session: AsyncSession, platform: Platform, action: AgentAction, reviewed: dict[str, str] | None
) -> None:
    """Do not count an incomplete or stale first review. Final delivery still checks step-up."""
    from fori_api.models.decisions import Offer, OfferBatch
    from fori_api.services import offers
    from fori_api.services.common import get

    batch = await get(session, OfferBatch, action.arguments["batch_id"], lock=True)
    ids = set(action.arguments["offer_ids"])
    if (
        not reviewed
        or set(reviewed) != ids
        or set(batch.offer_ids) != ids
        or batch.status != "draft"
    ):
        raise Problem(409, "list-changed", "Review the full offer batch again")
    rows = (
        await session.scalars(
            select(Offer).where(Offer.id.in_(ids)).order_by(Offer.id).with_for_update()
        )
    ).all()
    snapshots = await offers.reviews(session, platform, rows, lock=True, batch=batch)
    if set(snapshots) != ids or any(
        not snap.preview["available"]
        or snap.preview["revision"] != reviewed[key]
        or not snap.preview["notice"]
        or not snap.preview["channels"]
        for key, snap in snapshots.items()
    ):
        raise Problem(409, "list-changed", "Review the full offer batch again")


async def review(
    session: AsyncSession,
    platform: Platform,
    who: Access,
    action: AgentAction,
    *,
    expected: int | None,
    reviewed: dict[str, str] | None,
) -> bool:
    """Called under the action's row lock, after checking the person's exact tool scope.

    True permits the ordinary final approval path. False records a first vote only.
    Core policy calls never pass through this local review route (ADR 0019).
    """
    human(who)
    if action.approvals_required == 1:
        if action_reviews.requires_two(action.tool, action.summary):
            raise Problem(409, "list-changed", "Submit a new request for two independent reviews")
        return True
    who.require("admin")
    if not (action.status == "approved" and action.decided_by == who.user_id):
        _open(action)
    if not action_reviews.independent(action, who.user_id):
        raise Problem(403, "forbidden", "The submitter or editor cannot approve this request")
    if expected != int(action.first_reviewer is not None):
        raise Problem(409, "list-changed", "Refresh the review count before deciding")
    await action_reviews.verify(session, action)
    if action.first_reviewer is None:
        if action.tool == "send_offer":
            await _review_offers(session, platform, action, reviewed)
        action.first_reviewer = who.user_id
        action.review_fingerprint = _binding(action, reviewed)
        audit(
            session,
            who.principal,
            tenant_id=action.tenant_id,
            action="agent_action.first_review",
            target=action.id,
            details={"tool": action.tool, "authority": action.authority},
        )
        return False
    _require_final(who, action, reviewed)
    for role in ("owner", "admin"):
        if await platform.authz_check(
            subject=f"user:{action.first_reviewer}", relation=role, object=f"org:{action.tenant_id}"
        ):
            return True
    raise Problem(409, "list-changed", "The first reviewer is no longer an administrator")


async def _run(
    session: AsyncSession,
    platform: Platform,
    who: Access,
    action: AgentAction,
    extra: dict[str, Any] | None = None,
) -> None:
    """Run the action with ``who``'s permissions. A problem while running (the opening closed, a
    seat filled) fails the action; a missing permission or step-up is raised and changes nothing."""
    run = EXECUTORS.get(action.tool)
    if run is None:
        raise Problem(409, "invalid-transition", "Fori cannot run this action any more")
    try:
        async with session.begin_nested():
            result = await run(Execution(session, platform, who, action, extra or {}))
    except Problem as exc:
        # A stale or incomplete human offer review needs another look. It has
        # neither approved nor permanently failed the underlying agent request.
        retry_review = (
            action.tool == "send_offer"
            and exc.slug in {"otp-invalid", "list-changed", "offer-contact-unavailable"}
            and extra is not None
            and "reviewed" in extra
        )
        if exc.status in (401, 403) or exc.slug == "step-up-required" or retry_review:
            raise
        action.status, action.error = "failed", {"type": exc.slug, "title": exc.title}
        if exc.detail:
            action.error["detail"] = exc.detail
    else:
        action.status, action.result = "executed", to_jsonable_python(result)


def claim(action: AgentAction, who: Access, *, note: str | None) -> dict[str, Any]:
    """A kept REST call starts to run (``mcp.page_actions``): nobody else can start it. A claim
    whose process died can be taken again after five minutes; the action's id is its
    idempotency key."""
    if who.principal.is_human:
        _require_final(who, action, None)
    elif action_reviews.requires_two(action.tool, action.summary):
        raise Problem(409, "invalid-transition", "Two independent reviews are required")
    elif action.first_reviewer:
        raise Problem(409, "invalid-transition", "A local review is already underway")
    stale = clock.now() - timedelta(minutes=5)
    if not (action.status == "approved" and action.decided_at and action.decided_at < stale):
        _open(action)
    action.status = "approved"
    action.decided_by, action.decided_at, action.decision_note = who.user_id, clock.now(), note
    return dict(action.arguments["call"])


def settle(
    session: AsyncSession,
    who: Access,
    action: AgentAction,
    *,
    result: dict[str, Any],
    problem: Problem | None,
) -> None:
    """The outcome of a claimed call: a missing right or a server fault leaves it pending."""
    if problem is not None and (problem.status in (401, 403) or problem.status >= 500):
        action.status = "pending"
        action.decided_by = action.decided_at = action.decision_note = None
        return
    if problem is not None:
        action.status, action.error = "failed", {"type": problem.slug, "title": problem.title}
        if problem.detail:
            action.error["detail"] = problem.detail
    else:
        action.status, action.result = "executed", to_jsonable_python(result)
    if not who.principal.is_human:
        action.approvals_required = 1  # Core allowed it directly; no two-person vote occurred.
    audit(
        session,
        who.principal,
        tenant_id=action.tenant_id,
        action="agent_action.approved",
        target=action.id,
        details={
            "tool": action.tool,
            "status": action.status,
            "agent": action.agent,
            "agent_run": action.run_id,
        },
    )
    _decided(session, action)


async def approve(
    session: AsyncSession,
    platform: Platform,
    who: Access,
    action: AgentAction,
    *,
    note: str | None,
    extra: dict[str, Any] | None = None,
) -> AgentAction:
    """A person approves: run the action with their permissions and keep the outcome. A problem
    while running (the opening closed, a seat filled) fails the action, not the approval call;
    a missing permission of the approver fails the call and leaves the action pending."""
    human(who)
    _open(action)
    _require_final(who, action, (extra or {}).get("reviewed"))
    await _run(session, platform, who, action, extra)
    action.decided_by, action.decided_at, action.decision_note = who.user_id, clock.now(), note
    audit(
        session,
        who.principal,
        tenant_id=action.tenant_id,
        action="agent_action.approved",
        target=action.id,
        details={
            "tool": action.tool,
            "status": action.status,
            "agent": action.agent,
            "agent_run": action.run_id,
        },
    )
    _decided(session, action)
    return action


async def decided_in_resana(
    session: AsyncSession,
    platform: Platform,
    who: Access,
    action: AgentAction,
    *,
    decision: str,
    reason: str,
) -> AgentAction:
    """Resana's policy answered for an agent's request: ``allow`` runs it now with the caller's
    own permissions (the agent acts for that person), ``deny`` refuses it; anything else, or a
    run that needs a person (a missing permission, a step-up code), leaves it pending in Fori."""
    note = f"Resana: {reason}" if reason else "Resana"
    if decision == "deny":
        action.status, action.decided_at, action.decision_note = "rejected", clock.now(), note
    elif decision == "allow":
        if action.first_reviewer or action_reviews.requires_two(action.tool, action.summary):
            return action
        try:
            await _run(session, platform, who, action)
        except Problem:
            return action
        action.decided_by, action.decided_at, action.decision_note = who.user_id, clock.now(), note
    else:
        return action
    if action.first_reviewer is None:
        action.approvals_required = 1
    audit(
        session,
        who.principal,
        tenant_id=action.tenant_id,
        action=f"agent_action.{'allowed' if decision == 'allow' else 'denied'}_by_resana",
        target=action.id,
        details={
            "tool": action.tool,
            "status": action.status,
            "agent": action.agent,
            "agent_run": action.run_id,
            "reason": reason,
        },
    )
    _decided(session, action)
    return action


async def reject(
    session: AsyncSession, who: Access, action: AgentAction, *, note: str | None
) -> AgentAction:
    human(who)
    _open(action)
    if action.approvals_required == 2:
        who.require("admin")
    action.status = "rejected"
    action.decided_by, action.decided_at, action.decision_note = who.user_id, clock.now(), note
    audit(
        session,
        who.principal,
        tenant_id=action.tenant_id,
        action="agent_action.rejected",
        target=action.id,
        details={"tool": action.tool, "agent": action.agent, "agent_run": action.run_id},
    )
    _decided(session, action)
    return action


async def lapse(session: AsyncSession, action: AgentAction) -> None:
    """Nobody decided before ``expires_at`` (retention housekeeping)."""
    action.status, action.decided_at = "expired", clock.now()
    _decided(session, action)


def view(
    action: AgentAction, *, viewer: Access | None = None, eligible: bool = False
) -> dict[str, Any]:
    """What people and agents see: no applicant's name or number, only ids, counts and titles."""
    manager = str(get_settings().manager_url).rstrip("/")
    return {
        "action_id": action.id,
        "approvals_required": action.approvals_required,
        "approvals_received": (
            int(action.first_reviewer is not None)
            + int(
                action.first_reviewer is not None
                and action.status in {"approved", "executed", "failed"}
            )
            if action.approvals_required == 2
            else None
        ),
        "approved_by_me": bool(viewer and viewer.user_id == action.first_reviewer),
        "review_eligible": eligible,
        "tool": action.tool,
        "authority": action.authority,
        "status": action.status,
        "arguments": {k: v for k, v in action.arguments.items() if k not in {"call", "_review"}},
        "summary": action.summary,
        "requested_by": {
            "type": action.requested_by_type,
            "id": action.requested_by,
            "agent": action.agent,
            "run_id": action.run_id,
        },
        "requested_at": action.created_at,
        "expires_at": action.expires_at,
        "decided_by": action.decided_by,
        "decided_at": action.decided_at,
        "decision_note": action.decision_note,
        "result": action.result or None,
        "error": action.error or None,
        "review_url": f"{manager}/agent-actions/{action.id}",
    }


def visible_to(who: Access, action: AgentAction) -> bool:
    """HQ sees every action; others the ones about branches they hold."""
    branches = who.branches("branch_manager")
    wanted = action.summary.get("branch_ids") or []
    return branches is None or (bool(wanted) and set(wanted) <= branches)
