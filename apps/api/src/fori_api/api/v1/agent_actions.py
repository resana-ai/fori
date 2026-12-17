"""Agent actions: the ``outward`` and ``critical`` requests agents made through MCP (ADR 0019).

People see the requests about their branches, approve them (Fori then runs them with the
approver's own permissions) or reject them. Only a person decides; an agent reads the outcome
with the ``get_agent_action`` tool. Approving needs the scope of the tool the agent called.
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from fori_api.access import Access, access
from fori_api.deps import PlatformDep, TenantDB, get_sessionmaker
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.mcp import actions, catalog, page_actions  # noqa: F401 — they register what runs
from fori_api.mcp.tools import AgentActionOut, scope_of
from fori_api.models.agents import AgentAction
from fori_api.pagination import Cursor, Limit, Page, paginate
from fori_api.services import action_reviews, agent_actions
from fori_api.services.common import get

router = APIRouter(tags=["agent-actions"], route_class=IdempotentRoute)
Person = Annotated[Access, Depends(access("fori.profile:read", "shift_lead", human=True))]


class AgentActionDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_approvals: int | None = Field(
        None,
        ge=0,
        le=1,
        strict=True,
        description="Current count shown on two-person reviews. Required for those approvals.",
    )
    note: str | None = Field(None, max_length=500)
    step_up_otp_id: str | None = Field(
        None, max_length=64, description="Sending more than 20 offers: the code's id"
    )
    reviewed: dict[str, str] | None = Field(
        None, max_length=100, description="Reviewed offer revisions for the requested batch"
    )
    step_up_code: str | None = Field(None, max_length=12)


async def _action(session: Any, who: Access, action_id: str, *, lock: bool = False) -> AgentAction:
    action = await get(session, AgentAction, action_id, lock=lock)
    if not agent_actions.visible_to(who, action) and action.requested_by != who.user_id:
        raise Problem(404, "not-found", "Not found")
    return action


def _view(who: Access, action: AgentAction) -> AgentActionOut:
    eligible = action.status == "pending" and (
        action.approvals_required == 1
        or (who.is_admin and action_reviews.independent(action, who.user_id))
    )
    if eligible:
        try:
            eligible = scope_of(action.tool) in who.principal.scopes
        except KeyError:
            eligible = False
    return AgentActionOut.model_validate(agent_actions.view(action, viewer=who, eligible=eligible))


def _may_decide(who: Access, action: AgentAction) -> None:
    needed = scope_of(action.tool)
    if needed not in who.principal.scopes:
        raise Problem(403, "insufficient-scope", "Missing scope", required_scope=needed)


@router.get("/agent-actions", summary="Agents' requests waiting for a person, and past ones")
async def list_agent_actions(
    session: TenantDB,
    who: Person,
    status: Annotated[
        Literal["pending", "executed", "failed", "rejected", "expired"] | None, Query()
    ] = "pending",
    tool: Annotated[str | None, Query(max_length=60)] = None,
    limit: Limit = 20,
    cursor: Cursor = None,
) -> Page[AgentActionOut]:
    stmt = select(AgentAction)
    if status:
        stmt = stmt.where(AgentAction.status == status)
    if tool:
        stmt = stmt.where(AgentAction.tool == tool)
    branches = who.branches("branch_manager")
    if branches is not None:
        about = AgentAction.summary["branch_ids"]
        held = about.contained_by(list(branches)) & (func.jsonb_array_length(about) > 0)
        stmt = stmt.where(held | (AgentAction.requested_by == who.user_id))
    rows, next_cursor = await paginate(
        session,
        stmt,
        created_at=AgentAction.created_at,
        id_=AgentAction.id,
        limit=limit,
        cursor=cursor,
    )
    return Page(
        items=[_view(who, r) for r in rows],
        next_cursor=next_cursor,
    )


@router.get("/agent-actions/{action_id}", summary="One agent request")
async def get_agent_action(action_id: str, session: TenantDB, who: Person) -> AgentActionOut:
    return _view(who, await _action(session, who, action_id))


@router.post(
    "/agent-actions/{action_id}/approve",
    summary="Review a local request. Only the last required approval executes it",
    responses=problem_responses(409, 410),
)
async def approve_agent_action(
    action_id: str,
    body: AgentActionDecisionIn,
    session: TenantDB,
    who: Person,
    platform: PlatformDep,
    request: Request,
) -> AgentActionOut:
    action = await _action(session, who, action_id, lock=True)
    _may_decide(who, action)
    if body.reviewed is not None and action.tool != "send_offer":
        raise Problem(409, "list-changed", "This action does not send offers")
    if not await agent_actions.review(
        session, platform, who, action, expected=body.expected_approvals, reviewed=body.reviewed
    ):
        return _view(who, action)
    if action.tool in page_actions.PAGE_TOOLS:
        await session.commit()  # the route opens its own transaction; none is held meanwhile
        return AgentActionOut.model_validate(
            await page_actions.carry_out(get_sessionmaker(request), who, action_id, note=body.note)
        )
    extra = body.model_dump(
        include={"reviewed", "step_up_otp_id", "step_up_code"}, exclude_none=True
    )
    await agent_actions.approve(session, platform, who, action, note=body.note, extra=extra)
    return _view(who, action)


@router.post(
    "/agent-actions/{action_id}/reject",
    summary="Reject: nothing happens; the agent is told",
    responses=problem_responses(409, 410),
)
async def reject_agent_action(
    action_id: str, body: AgentActionDecisionIn, session: TenantDB, who: Person
) -> AgentActionOut:
    action = await _action(session, who, action_id, lock=True)
    _may_decide(who, action)
    await agent_actions.reject(session, who, action, note=body.note)
    return _view(who, action)
