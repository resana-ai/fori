"""Fori's MCP tools: the hiring lifecycle for agents (README "AI and agents", ADR 0019).

Every tool mirrors REST: the same scope, organisation relation, branch scope and rules, and the
plan's ``mcp`` feature. Tools return ids, counts, statuses and the rules' plain-language reasons
— never an applicant's name or phone number.

- ``read`` tools are paginated (``limit`` ≤ 100 and an opaque ``cursor``) and explain themselves
  (each verdict carries the rule and the reason the applicant saw).
- ``write`` tools act at once inside Fori (a draft requisition, re-running the rules).
- ``outward`` and ``critical`` tools never act, whoever calls them: they check the request with
  the caller's permissions and keep it as an agent action a person approves or rejects
  (``pending_approval``); Fori then runs it with the approver's permissions.
- Effectful tools act once per ``Idempotency-Key`` (``once.py``; the hidden argument
  ``idempotency_key`` is for callers from before the header): a retry with the same key and
  arguments returns the first answer and acts once; the same key with other arguments is
  ``idempotency-key-reused``.
"""

import hashlib
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal, NamedTuple

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from sqlalchemy import select, text, true
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access, core_roles, load_access
from fori_api.db import tenant_session
from fori_api.domain.display import TEHRAN
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.mcp import Authority, ToolDeps, ToolError, authorize, hold_for_person
from fori_api.mcp.pay import PayToman, in_words
from fori_api.models.agents import AgentAction, McpToolCall
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import Decision, Offer, OfferBatch, Replacement
from fori_api.models.hiring import Opening, Requisition
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, Slot
from fori_api.pagination import Page, paginate
from fori_api.platform import Platform
from fori_api.ratelimit import check
from fori_api.schemas.hiring import OpeningListItem, RequisitionListItem, RuleIn, ShiftIn
from fori_api.security import Principal
from fori_api.services import (
    agent_actions,
    analytics,
    billing,
    config,
    distribution,
    imports,
    kadr,
    offers,
    replacements,
    requisitions,
    scheduling,
    staffing,
    tombstones,
    voice,
)
from fori_api.services.common import get
from fori_api.services.events import audit
from fori_api.settings import get_settings


class Entry(NamedTuple):
    authority: Authority
    scope: str | None  # None: the scope of the tool the agent action is for


# name → (class, scope); the README tool table and the manifest's ``tools`` follow this.
CATALOG: dict[str, Entry] = {
    "search_records": Entry(Authority.READ, "fori.branches:read"),
    "list_branches": Entry(Authority.READ, "fori.branches:read"),
    "list_branch_openings": Entry(Authority.READ, "fori.openings:read"),
    "list_slots": Entry(Authority.READ, "fori.slots:read"),
    "get_branch_funnel": Entry(Authority.READ, "fori.reports:read"),
    "list_applications": Entry(Authority.READ, "fori.applications:read"),
    "get_application": Entry(Authority.READ, "fori.applications:read"),
    "list_offers": Entry(Authority.READ, "fori.offers:write"),
    "find_replacements": Entry(Authority.READ, "fori.offers:write"),
    "list_requisitions": Entry(Authority.READ, "fori.requisitions:read"),
    "get_dashboard_summary": Entry(Authority.READ, "fori.reports:read"),
    "get_branch_health": Entry(Authority.READ, "fori.reports:read"),
    "get_staffing_board": Entry(Authority.READ, "fori.reports:read"),
    "get_attendance_report": Entry(Authority.READ, "fori.reports:read"),
    "get_channel_report": Entry(Authority.READ, "fori.reports:read"),
    "get_time_to_hire": Entry(Authority.READ, "fori.reports:read"),
    "get_agent_action": Entry(Authority.READ, None),
    "create_opening": Entry(Authority.WRITE, "fori.requisitions:write"),
    "screen_applications": Entry(Authority.WRITE, "fori.requisitions:write"),
    "pause_opening": Entry(Authority.WRITE, "fori.publications:write"),
    "import_applicant": Entry(Authority.WRITE, "fori.applications:write"),
    "publish_opening": Entry(Authority.OUTWARD, "fori.publications:write"),
    "post_opening": Entry(Authority.OUTWARD, "fori.publications:write"),
    "book_interviews": Entry(Authority.OUTWARD, "fori.slots:write"),
    "request_voice_screening": Entry(Authority.OUTWARD, "fori.applications:write"),
    "propose_kadr_transfer": Entry(Authority.OUTWARD, "fori.applications:write"),
    "send_offer": Entry(Authority.CRITICAL, "fori.offers:write"),
    "record_start": Entry(Authority.CRITICAL, "fori.offers:write"),
}

HINTS: dict[Authority, dict[str, bool]] = {
    Authority.READ: {"read_only_hint": True, "destructive_hint": False, "open_world_hint": False},
    Authority.WRITE: {"read_only_hint": False, "destructive_hint": False, "open_world_hint": False},
    Authority.OUTWARD: {
        "read_only_hint": False,
        "destructive_hint": False,
        "open_world_hint": True,
    },
    Authority.CRITICAL: {
        "read_only_hint": False,
        "destructive_hint": True,
        "open_world_hint": True,
    },
}

Limit = Annotated[int, Field(ge=1, le=100, description="Page size (default 20, max 100)")]
Cursor = Annotated[str | None, Field(max_length=200, description="next_cursor of the last page")]
Key = Annotated[
    str,
    Field(
        min_length=8,
        max_length=255,
        pattern=r"^[A-Za-z0-9._:-]+$",
        description="Your idempotency key: a retry with the same key and arguments acts once",
    ),
]
Id = Annotated[str, Field(min_length=3, max_length=64)]


def scope_of(tool: str) -> str:
    """The scope a person needs to approve an action of ``tool`` (and the agent to see it)."""
    scope = CATALOG[tool].scope
    if scope is None:  # pragma: no cover - only get_agent_action, which is never an action
        raise KeyError(tool)
    return scope


# --- outputs ---------------------------------------------------------------------------------


class PendingApproval(BaseModel):
    """An outward or critical request. ``pending_approval``: nothing happened yet, a person
    decides in fori-manager (``review_url``). ``executed`` or ``failed``: Resana's policy let it
    run now (``result`` or ``error``). ``rejected``: Resana's policy refused it.

    Through Resana's MCP gateway the call can also be held at Resana before it reaches Fori: then
    only ``status`` (``pending_approval``), ``approval_id``, ``tool`` and ``message`` are set, as
    Resana Core answers, and the same call runs once a person approves it there."""

    status: Literal["pending_approval", "executed", "failed", "rejected"] = "pending_approval"
    action_id: str | None = Field(
        default=None, description="Fori's agent action; null while Resana holds the call"
    )
    authority: Literal["outward", "critical"] | None = None
    expires_at: datetime | None = None
    review_url: str | None = None
    summary: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    decision_note: str | None = Field(default=None, description="Why Resana decided so")
    approval_id: str | None = Field(
        default=None, description="Resana's approval that holds the call (Core's MCP gateway)"
    )
    tool: str | None = Field(default=None, description="The tool, as Resana names it (fori.<tool>)")
    message: str | None = Field(default=None, description="Resana's note for a held call")


class Reason(BaseModel):
    branch_id: str
    result: Literal["eligible", "not_eligible", "unknown"]
    rule_type: str | None = Field(description="The rule that decided; null when all rules hold")
    reason: str = Field(description="What the applicant was told (Persian)")


class ApplicationBrief(BaseModel):
    application_id: str
    applicant_id: str
    requisition_id: str
    title: str
    status: str
    branch_ids: list[str] = Field(description="The branches the applicant chose, in order")
    eligible_branch_ids: list[str]
    applied_at: datetime
    source_channel: str
    booking: dict[str, Any] | None
    needs_human_check: bool
    reasons: list[Reason]


class BookingBrief(BaseModel):
    booking_id: str
    status: str
    slot_id: str
    kind: str
    starts_at: datetime


class DecisionBrief(BaseModel):
    type: str
    reason_code: str | None
    decided_at: datetime
    undone: bool


class OfferBrief(BaseModel):
    offer_id: str
    application_id: str
    branch_id: str
    opening_id: str
    role_title: str
    status: str
    pay_display: str
    start_date: date
    expires_at: datetime | None
    start_status: str | None
    batch_id: str | None


class ApplicationDetail(ApplicationBrief):
    rule_set_version: int
    answers: dict[str, Any] = Field(description="The screening answers the rules read")
    bookings: list[BookingBrief]
    offer: OfferBrief | None
    decisions: list[DecisionBrief]


class SlotItem(BaseModel):
    slot_id: str
    branch_id: str
    kind: str
    starts_at: datetime
    display: str
    capacity: int
    effective_capacity: int
    booked: int
    confirmed: int
    free: int


class Funnel(BaseModel):
    stages: dict[str, int]
    rates: dict[str, Any]
    median_time_to_hire_days: float | None
    by_channel: list[dict[str, Any]]
    series: list[dict[str, Any]] | None = None


class CreatedOpening(BaseModel):
    requisition_id: str
    status: Literal["draft"]
    opening_ids: list[str]
    lint_findings: list[dict[str, Any]]
    pay_in_words: dict[str, str] | None = None
    console_url: str


class ScreeningChange(BaseModel):
    application_id: str
    from_status: str
    to_status: str
    booking_flagged: bool
    reasons: list[Reason]


class Screened(BaseModel):
    dry_run: bool
    rule_set_version: int
    evaluated: int
    changed: int
    to_eligible: int
    to_not_eligible: int
    to_needs_review: int
    flagged_bookings: int
    changes: list[ScreeningChange] = Field(description="The applications whose verdict changed")


class ReplacementPerson(BaseModel):
    application_id: str
    status: str
    facts: dict[str, Any] = Field(description="All that the order of the list is made of")


class ReplacementBrief(BaseModel):
    replacement_id: str
    opening_id: str
    branch_id: str
    role_title: str
    reason: Literal["declined", "expired", "no_start", "manual"]
    shift_key: str
    start_date: date
    asked: int
    said_no: int
    people: list[ReplacementPerson] = Field(description="Who a manager could ask next")
    review_url: str


class AgentActionOut(BaseModel):
    action_id: str
    approvals_required: int = Field(
        default=1, ge=1, le=2, description="Local Fori requirement while pending"
    )
    approvals_received: int | None = Field(
        default=None, ge=0, le=2, description="Review progress on two-person requests only"
    )
    approved_by_me: bool = False
    review_eligible: bool = False
    tool: str
    authority: Literal["outward", "critical"]
    status: Literal["pending", "approved", "executed", "failed", "rejected", "expired"]
    summary: dict[str, Any]
    requested_by: dict[str, Any]
    requested_at: datetime
    expires_at: datetime
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    review_url: str


class Allocation(BaseModel):
    branch_id: Id
    headcount: int = Field(ge=1, le=500)


class BranchBrief(BaseModel):
    branch_id: str
    code: str
    name: str
    city: str | None
    district: str | None
    region_id: str | None


class FoundApplicant(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)


class FoundOn(BaseModel):
    provider: str = Field(min_length=2, max_length=24, pattern=r"^[a-z0-9-]+$")
    url: str = Field(min_length=8, max_length=1000, pattern=r"^https?://")


class ChannelPick(BaseModel):
    channel: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9:_-]+$")
    mode: Literal["companion", "guided_manual"] | None = None


class ImportedApplicant(BaseModel):
    application_id: str
    created: bool = Field(description="false: this page or this person was already imported")
    application_status: str
    console_url: str


class OpeningPaused(BaseModel):
    opening_id: str
    status: str
    branch: dict[str, Any]


class BookingRequest(BaseModel):
    application_id: Id
    slot_id: Id


def reasons_of(verdicts: list[dict[str, Any]]) -> list[Reason]:
    return [
        Reason(
            branch_id=v["branch_id"],
            result=v["result"],
            rule_type=v.get("rule_type"),
            reason=v.get("candidate_text") or "",
        )
        for v in verdicts
    ]


def offer_brief(offer: Offer) -> OfferBrief:
    return OfferBrief(
        offer_id=offer.id,
        application_id=offer.application_id,
        branch_id=offer.branch_id,
        opening_id=offer.opening_id,
        role_title=offer.role_title,
        status=offer.status,
        pay_display=offers.pay_display(offers.pay_of(offer)),
        start_date=offer.start_date,
        expires_at=offer.expires_at,
        start_status=offer.start_status,
        batch_id=offer.batch_id,
    )


# --- the call: authentication, plan, rate limit, idempotency, audit ---------------------------


@dataclass
class Call:
    principal: Principal
    who: Access
    session: AsyncSession
    tool: str
    platform: Platform
    key: str | None = None
    fingerprint: str | None = None
    replayed: dict[str, Any] | None = None

    def keep[M: BaseModel](self, result: M) -> M:
        """Remember an effectful answer under the caller's idempotency key."""
        if self.key is not None and self.fingerprint is not None:
            self.session.add(
                McpToolCall(
                    id=new_id("mtc"),
                    tenant_id=self.who.tenant_id,
                    tool=self.tool,
                    subject=self.principal.sub,
                    agent=self.principal.agent,
                    run_id=self.principal.run_id,
                    idempotency_key=self.key,
                    fingerprint=self.fingerprint,
                    result=result.model_dump(mode="json"),
                )
            )
        return result

    async def hold(self, arguments: dict[str, Any], summary: dict[str, Any]) -> PendingApproval:
        authority = CATALOG[self.tool].authority
        pending = await hold_for_person(
            self.session,
            self.platform,
            self.who,
            tool=self.tool,
            authority=authority,
            arguments=arguments,
            summary=summary,
        )
        return self.keep(PendingApproval.model_validate(pending))


def fingerprint(arguments: dict[str, Any]) -> str:
    canonical = json.dumps(arguments, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


async def remembered(call: Call, key: str, arguments: dict[str, Any]) -> None:
    """Serialise calls with the same key; a retry replays the first answer."""
    call.key, call.fingerprint = key, fingerprint(arguments)
    await call.session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"mcp|{call.who.tenant_id}|{call.principal.sub}|{call.tool}|{key}"},
    )
    seen = await call.session.scalar(
        select(McpToolCall).where(
            McpToolCall.subject == call.principal.sub,
            McpToolCall.tool == call.tool,
            McpToolCall.idempotency_key == key,
        )
    )
    if seen is None:
        return
    if seen.fingerprint != call.fingerprint:
        raise Problem(422, "idempotency-key-reused", "Idempotency key reused with other arguments")
    call.replayed = dict(seen.result)


@asynccontextmanager
async def acting(
    ctx: Context,
    deps: ToolDeps,
    tool: str,
    *,
    key: str | None = None,
    arguments: dict[str, Any] | None = None,
) -> AsyncIterator[Call]:
    """Authenticate like REST, check the plan, rate limit per agent run, open the caller's
    tenant session with their branch scope and, for effectful tools, replay a retried call.
    Problems become tool errors carrying the RFC 9457 slug."""
    entry = CATALOG[tool]
    principal = await authorize(ctx, deps, scope=entry.scope)
    request = ctx.request_context.request
    try:
        if request is not None and getattr(request.app.state, "limiter", None) is not None:
            await check(request, None, "mcp", principal.run_id or principal.agent or principal.sub)
        await billing.require_feature(deps.platform, principal.org_id or "", "mcp")
        roles = await core_roles(deps.platform, principal)
        async with tenant_session(deps.sessionmaker, principal.org_id or "") as session:
            await tombstones.refuse_gone(session, user_id=principal.sub, org_id=principal.org_id)
            who = await load_access(session, principal, roles)
            call = Call(principal, who, session, tool, deps.platform)
            if entry.authority is not Authority.READ:
                await remembered(call, key or "", arguments or {})
            yield call
            audit(
                session,
                principal,
                tenant_id=principal.org_id,
                action=f"mcp.{tool}",
                target=tool,
                details={
                    "agent": principal.agent,
                    "authority": entry.authority.value,
                    "replayed": call.replayed is not None,
                },
            )
    except Problem as exc:
        raise ToolError(exc.slug, exc.detail or exc.title) from exc


def register(server: MCPServer[Any], tool_deps: ToolDeps) -> None:
    def tool(name: str, title: str, description: str) -> Callable[[Any], Any]:
        entry = CATALOG[name]
        scope = entry.scope or "the scope of the action's tool"
        return server.tool(
            name=name,
            title=title,
            description=f"{description}\n\nClass: {entry.authority.value}. Scope: {scope}.",
            annotations=ToolAnnotations(
                title=title, idempotent_hint=True, **HINTS[entry.authority]
            ),
            meta={"resana/class": entry.authority.value, "resana/scope": entry.scope},
        )

    # --- read ------------------------------------------------------------------------------

    @tool(
        "search_records",
        "Find a branch",
        "Search active branches within the caller's access and open their management pages.",
    )
    async def search_records(
        ctx: Context,
        q: Annotated[str, Field(min_length=2, max_length=80)],
        limit: Annotated[int, Field(ge=1, le=20)] = 6,
    ) -> dict[str, Any]:
        from fori_api.api.v1.branches import list_branches as rest_list_branches

        async with acting(ctx, tool_deps, "search_records") as call:
            call.who.require("shift_lead")
            page = await rest_list_branches(
                session=call.session, who=call.who, status="active", q=q, limit=limit
            )
            base = str(get_settings().manager_url).rstrip("/")
            return {
                "total": page.total,
                "items": [
                    {
                        "id": row.id,
                        "kind": "branch",
                        "title": row.name,
                        "note": row.city or "",
                        "url": f"{base}/branches/{row.id}",
                    }
                    for row in page.items
                ],
            }

    @tool(
        "list_branches",
        "Branches",
        "List active branches by default or select archived branches within your scope. "
        "Search by name, code, city or district in Persian or English. "
        "Only use active branch IDs to allocate openings.",
    )
    async def list_branches(
        ctx: Context,
        q: Annotated[str | None, Field(max_length=80)] = None,
        status: Literal["active", "archived"] = "active",
        region_id: Id | None = None,
        limit: Limit = 20,
        cursor: Cursor = None,
    ) -> Page[BranchBrief]:
        from fori_api.api.v1.branches import list_branches as rest_list_branches

        async with acting(ctx, tool_deps, "list_branches") as call:
            call.who.require("shift_lead")
            page = await rest_list_branches(
                session=call.session,
                who=call.who,
                region_id=region_id,
                status=status,
                q=q,
                limit=limit,
                cursor=cursor,
            )
            return Page(
                items=[
                    BranchBrief(
                        branch_id=b.id,
                        code=b.code,
                        name=b.name,
                        city=b.city,
                        district=b.district,
                        region_id=b.region_id,
                    )
                    for b in page.items
                ],
                next_cursor=page.next_cursor,
                total=page.total,
            )

    @tool(
        "list_branch_openings",
        "Openings per branch",
        "Openings per branch with headcount, filled count, free interview seats in the next 7 "
        "days and channel states. Counts only.",
    )
    async def list_branch_openings(
        ctx: Context,
        branch_ids: list[Id] | None = None,
        region_id: Id | None = None,
        requisition_id: Id | None = None,
        status: Literal["open", "paused", "filled", "closed"] = "open",
        limit: Limit = 20,
        cursor: Cursor = None,
    ) -> Page[OpeningListItem]:
        from fori_api.api.v1.openings import list_openings

        async with acting(ctx, tool_deps, "list_branch_openings") as call:
            if not (call.who.is_hq or call.who.level() >= 3):
                raise Problem(403, "forbidden", "Not allowed")
            return await list_openings(
                session=call.session,
                who=call.who,
                branch_ids=branch_ids,
                region_id=region_id,
                requisition_id=requisition_id,
                status=status,
                limit=limit,
                cursor=cursor,
            )

    @tool(
        "list_slots",
        "Interview slots",
        "Interview and trial slots in a window (default the next 7 days, at most 31) with "
        "capacity, booked, confirmed and free seats — counts only.",
    )
    async def list_slots(
        ctx: Context,
        branch_ids: list[Id] | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        kind: Literal["group_interview", "trial_shift"] | None = None,
        only_free: bool = False,
        limit: Limit = 20,
        cursor: Cursor = None,
    ) -> Page[SlotItem]:
        from fori_api.api.v1.slots import list_slots as rest_list_slots

        async with acting(ctx, tool_deps, "list_slots") as call:
            start = from_date or clock.now().astimezone(TEHRAN).date()
            end = to_date or start + timedelta(days=7)
            if end < start or (end - start).days > 31:
                raise Problem(422, "validation-error", "Invalid input", "At most 31 days")
            items: list[SlotItem] = []
            wanted: list[str | None] = list(branch_ids) if branch_ids else [None]
            for branch_id in wanted:
                rows = await rest_list_slots(
                    session=call.session,
                    who=call.who,
                    branch_id=branch_id,
                    from_date=start,
                    to_date=end,
                    kind=kind,
                    only_free=only_free,
                )
                items += [
                    SlotItem(
                        slot_id=r.id,
                        branch_id=r.branch_id,
                        kind=r.kind,
                        starts_at=r.starts_at,
                        display=r.display,
                        capacity=r.capacity,
                        effective_capacity=r.effective_capacity,
                        booked=r.booked,
                        confirmed=r.confirmed,
                        free=r.free,
                    )
                    for r in rows
                ]
            items.sort(key=lambda s: (s.starts_at, s.slot_id))
            offset = _offset(cursor)
            page = items[offset : offset + limit]
            more = offset + limit < len(items)
            return Page(items=page, next_cursor=str(offset + limit) if more else None)

    @tool(
        "get_branch_funnel",
        "Hiring funnel",
        "Funnel of a branch, region or requisition over a period: stage counts, conversion "
        "rates, median days to hire, per channel and optionally per day or week.",
    )
    async def get_branch_funnel(
        ctx: Context,
        branch_id: Id | None = None,
        region_id: Id | None = None,
        requisition_id: Id | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        group_by: Literal["none", "day", "week"] = "none",
    ) -> Funnel:
        from fori_api.api.v1.reports import _scope

        async with acting(ctx, tool_deps, "get_branch_funnel") as call:
            if not (branch_id or region_id or requisition_id):
                raise Problem(422, "validation-error", "branch_id, region_id or requisition_id")
            scope = await _scope(
                call.session, call.who, branch_id, region_id, requisition_id, from_date, to_date
            )
            report = await analytics.ANALYTICS.funnel(call.session, scope, group_by)
            return Funnel.model_validate(report)

    @tool(
        "list_applications",
        "Applications",
        "Applications in your branches in the declared order, each with its status and the "
        "rules' verdict per chosen branch (rule and reason). No names or phone numbers.",
    )
    async def list_applications(
        ctx: Context,
        branch_id: Id | None = None,
        requisition_id: Id | None = None,
        status: Literal[
            "submitted",
            "eligible",
            "not_eligible",
            "needs_review",
            "waitlisted",
            "booked",
            "interviewed",
            "trial",
            "on_hold",
            "offered",
            "hired",
            "rejected",
            "withdrawn",
        ]
        | None = None,
        sort: Literal["order", "newest"] = "order",
        limit: Limit = 20,
        cursor: Cursor = None,
    ) -> Page[ApplicationBrief]:
        from fori_api.api.v1.applications import list_applications as rest_list

        async with acting(ctx, tool_deps, "list_applications") as call:
            call.who.require("shift_lead")
            page = await rest_list(
                session=call.session,
                who=call.who,
                branch_id=branch_id,
                requisition_id=requisition_id,
                status=status,
                q=None,
                sort=sort,
                limit=limit,
                cursor=cursor,
            )
            scope = call.who.branches("shift_lead")
            verdicts: dict[str, list[dict[str, Any]]] = dict(
                (
                    await call.session.execute(
                        select(Application.id, Application.verdicts).where(
                            Application.id.in_([i.id for i in page.items] or [""])
                        )
                    )
                ).all()
            )
            return Page(
                items=[
                    ApplicationBrief(
                        application_id=i.id,
                        applicant_id=i.applicant_id,
                        requisition_id=i.requisition_id,
                        title=i.title,
                        status=i.status,
                        branch_ids=[b["id"] for b in i.branch_prefs],
                        eligible_branch_ids=i.eligible_branch_ids,
                        applied_at=i.applied_at,
                        source_channel=i.source_channel,
                        booking=i.booking,
                        needs_human_check=i.needs_human_check,
                        reasons=reasons_of(
                            [
                                v
                                for v in verdicts.get(i.id) or []
                                if scope is None or v["branch_id"] in scope
                            ]
                        ),
                    )
                    for i in page.items
                ],
                next_cursor=page.next_cursor,
                total=page.total,
            )

    @tool(
        "get_application",
        "One application",
        "One application: the answers the rules read, every verdict with its rule and reason, "
        "bookings, the offer and decisions. No name or phone number.",
    )
    async def get_application(ctx: Context, application_id: Id) -> ApplicationDetail:
        from fori_api.api.v1.applications import items, load

        async with acting(ctx, tool_deps, "get_application") as call:
            call.who.require("shift_lead")
            application = await load(call.session, call.who, application_id)
            scope = call.who.branches("shift_lead")
            [item] = await items(call.session, [application], call.who)
            bookings = (
                await call.session.execute(
                    select(Booking, Slot)
                    .join(Slot, Slot.id == Booking.slot_id)
                    .where(
                        Booking.application_id == application.id,
                        Slot.branch_id.in_(scope) if scope is not None else true(),
                    )
                    .order_by(Booking.created_at)
                )
            ).all()
            offer = await call.session.scalar(
                select(Offer)
                .where(
                    Offer.application_id == application.id,
                    Offer.branch_id.in_(scope) if scope is not None else true(),
                )
                .order_by(Offer.created_at.desc())
            )
            decided = (
                await call.session.scalars(
                    select(Decision)
                    .where(
                        Decision.application_id == application.id,
                        Decision.branch_id.in_(scope) if scope is not None else true(),
                    )
                    .order_by(Decision.decided_at)
                )
            ).all()
            return ApplicationDetail(
                application_id=application.id,
                applicant_id=application.applicant_id,
                requisition_id=application.requisition_id,
                title=item.title,
                status=application.status,
                branch_ids=[b["id"] for b in item.branch_prefs],
                eligible_branch_ids=item.eligible_branch_ids,
                applied_at=application.applied_at,
                source_channel=application.source_channel,
                booking=item.booking,
                needs_human_check=application.needs_human_check,
                reasons=reasons_of(
                    [v for v in application.verdicts if scope is None or v["branch_id"] in scope]
                ),
                rule_set_version=application.rule_set_version,
                answers=dict(application.answers),
                bookings=[
                    BookingBrief(
                        booking_id=b.id,
                        status=b.status,
                        slot_id=s.id,
                        kind=s.kind,
                        starts_at=s.starts_at,
                    )
                    for b, s in bookings
                ],
                offer=offer_brief(offer) if offer else None,
                decisions=[
                    DecisionBrief(
                        type=d.type,
                        reason_code=d.reason_code,
                        decided_at=d.decided_at,
                        undone=d.undone_at is not None,
                    )
                    for d in decided
                ],
            )

    @tool(
        "list_offers",
        "Offers",
        "Drafted and sent offers in your branches, newest first, with status, pay as shown to "
        "the applicant, start date and day-one outcome.",
    )
    async def list_offers(
        ctx: Context,
        status: Literal["draft", "sent", "accepted", "declined", "expired", "withdrawn"]
        | None = None,
        branch_id: Id | None = None,
        batch_id: Id | None = None,
        limit: Limit = 20,
        cursor: Cursor = None,
    ) -> Page[OfferBrief]:
        async with acting(ctx, tool_deps, "list_offers") as call:
            call.who.require("branch_manager")
            stmt = select(Offer)
            scope = call.who.branches("branch_manager")
            if scope is not None:
                stmt = stmt.where(Offer.branch_id.in_(scope or [""]))
            if status:
                stmt = stmt.where(Offer.status == status)
            if branch_id:
                stmt = stmt.where(Offer.branch_id == branch_id)
            if batch_id:
                batch = await get(call.session, OfferBatch, batch_id)
                stmt = stmt.where(Offer.id.in_(batch.offer_ids or [""]))
            rows, next_cursor = await paginate(
                call.session,
                stmt,
                created_at=Offer.created_at,
                id_=Offer.id,
                limit=limit,
                cursor=cursor,
            )
            return Page(items=[offer_brief(r) for r in rows], next_cursor=next_cursor)

    @tool(
        "find_replacements",
        "Seats that need another person",
        "Seats in your branches that are free again (an offer was declined or ran out, or the "
        "person did not start) and who could take each: application ids with the facts their order "
        "is made of (shift, interviewed, chose this branch, distance, applied). Nobody is asked: "
        "a manager picks the people and sends the question at review_url.",
    )
    async def find_replacements(
        ctx: Context,
        branch_id: Id | None = None,
        people: Annotated[int, Field(ge=0, le=20, description="People per seat")] = 5,
    ) -> list[ReplacementBrief]:
        async with acting(ctx, tool_deps, "find_replacements") as call:
            call.who.require("branch_manager", branch_id)
            base = str(get_settings().manager_url).rstrip("/")
            found = []
            for item in await replacements.listed(call.session, call.who, status="open"):
                if branch_id and item["branch"]["id"] != branch_id:
                    continue
                row = await get(call.session, Replacement, item["id"])
                could = await replacements.candidates(call.session, row, limit=people)
                found.append(
                    ReplacementBrief(
                        replacement_id=row.id,
                        opening_id=row.opening_id,
                        branch_id=row.branch_id,
                        role_title=item["role_title"],
                        reason=item["reason"],
                        shift_key=row.shift_key,
                        start_date=row.start_date,
                        asked=item["asked"],
                        said_no=item["said_no"],
                        people=[
                            ReplacementPerson(
                                application_id=c["application"].id,
                                status=c["application"].status,
                                facts=c["facts"],
                            )
                            for c in could
                        ],
                        review_url=f"{base}/replacements/{row.id}",
                    )
                )
            return found

    @tool(
        "list_requisitions",
        "Requisitions",
        "Hiring needs in your scope: id, title, status, employment type, how many branches "
        "share it, total headcount and how many are filled, deadline and when it opened. q "
        "matches the title. Use the id with publish_opening, get_branch_funnel or "
        "list_applications.",
    )
    async def list_requisitions(
        ctx: Context,
        status: Literal["draft", "open", "paused", "filled", "closed"] | None = None,
        q: Annotated[str | None, Field(max_length=80)] = None,
        limit: Limit = 20,
        cursor: Cursor = None,
    ) -> Page[RequisitionListItem]:
        from fori_api.api.v1.requisitions import list_requisitions as rest_list_requisitions

        async with acting(ctx, tool_deps, "list_requisitions") as call:
            call.who.require("branch_manager")
            return await rest_list_requisitions(
                session=call.session,
                who=call.who,
                status=status,
                q=q,
                limit=limit,
                cursor=cursor,
            )

    @tool(
        "get_dashboard_summary",
        "Dashboard",
        "What a manager sees on the home page, for every branch in your scope or for one "
        "branch: open needs, open ads, offers ready to send, outcome messages waiting for a "
        "person, overdue tasks and today's interviews. Counts only.",
    )
    async def get_dashboard_summary(ctx: Context, branch_id: Id | None = None) -> dict[str, Any]:
        async with acting(ctx, tool_deps, "get_dashboard_summary") as call:
            call.who.require("shift_lead")
            scope = call.who.branches("shift_lead")
            if branch_id:
                call.who.require("shift_lead", branch_id)
                scope = frozenset({branch_id})
            return await analytics.dashboard(call.session, scope)

    @tool(
        "get_branch_health",
        "Branch health",
        "Where hiring is in trouble: per branch the shortfall against headcount, empty "
        "interview slots, managers who have not been active and overdue tasks. Counts only; "
        "pass region_id to narrow it.",
    )
    async def get_branch_health(ctx: Context, region_id: Id | None = None) -> dict[str, Any]:
        from fori_api.api.v1.reports import _scope

        async with acting(ctx, tool_deps, "get_branch_health") as call:
            call.who.require("viewer")
            scope = await _scope(call.session, call.who, None, region_id, None, None, None)
            return await analytics.ANALYTICS.branch_health(call.session, scope)

    @tool(
        "get_staffing_board",
        "Staffing board",
        "Where seats are still open: for every branch and open requisition the headcount, the "
        "filled seats, the gap and how many people are in the pipeline for it (waiting, "
        "interviewing, offered), plus each branch's free interview seats in the next 7 days. "
        "risk is a plain rule: covered (no gap), empty (a gap and nobody in the pipeline), "
        "thin (fewer people than missing seats) or on_track. Counts only; narrow it with "
        "region_id, branch_id or requisition_id, or only_short=true.",
    )
    async def get_staffing_board(
        ctx: Context,
        region_id: Id | None = None,
        branch_id: Id | None = None,
        requisition_id: Id | None = None,
        only_short: bool = False,
    ) -> dict[str, Any]:
        from fori_api.api.v1.reports import _scope

        async with acting(ctx, tool_deps, "get_staffing_board") as call:
            call.who.require("viewer")
            scope = await _scope(call.session, call.who, branch_id, region_id, None, None, None)
            board = await staffing.board(
                call.session,
                branch_ids=scope.branch_ids,
                requisition_id=requisition_id,
                only_short=only_short,
            )
            return dict(json.loads(json.dumps(board, default=str, ensure_ascii=False)))

    @tool(
        "get_attendance_report",
        "Attendance",
        "Who turned up to interviews and trial shifts: attendance and no-show rates by "
        "branch, weekday, slot hour and channel over a period. Counts only.",
    )
    async def get_attendance_report(
        ctx: Context,
        branch_id: Id | None = None,
        region_id: Id | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> dict[str, Any]:
        from fori_api.api.v1.reports import _scope

        async with acting(ctx, tool_deps, "get_attendance_report") as call:
            call.who.require("viewer")
            scope = await _scope(
                call.session, call.who, branch_id, region_id, None, from_date, to_date
            )
            return await analytics.ANALYTICS.no_show(call.session, scope)

    @tool(
        "get_channel_report",
        "Channels",
        "Which channels bring people: applies, hires and declared cost per hire by channel "
        "and tracking code, for a branch or a requisition. Counts only.",
    )
    async def get_channel_report(
        ctx: Context, branch_id: Id | None = None, requisition_id: Id | None = None
    ) -> dict[str, Any]:
        from fori_api.api.v1.reports import _scope

        async with acting(ctx, tool_deps, "get_channel_report") as call:
            call.who.require("viewer")
            scope = await _scope(
                call.session, call.who, branch_id, None, requisition_id, None, None
            )
            return await analytics.ANALYTICS.channels(call.session, scope)

    @tool(
        "get_time_to_hire",
        "Time to hire",
        "How long hiring takes: median days from applying to accepting an offer, for a "
        "branch or a requisition over a period.",
    )
    async def get_time_to_hire(
        ctx: Context,
        branch_id: Id | None = None,
        requisition_id: Id | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> dict[str, Any]:
        from fori_api.api.v1.reports import _scope

        async with acting(ctx, tool_deps, "get_time_to_hire") as call:
            call.who.require("viewer")
            scope = await _scope(
                call.session, call.who, branch_id, None, requisition_id, from_date, to_date
            )
            return await analytics.ANALYTICS.time_to_hire(call.session, scope)

    @tool(
        "get_agent_action",
        "Agent action",
        "The state of an outward or critical request: pending, executed (with its result), "
        "failed (with the problem), rejected or expired, and who decided.",
    )
    async def get_agent_action(ctx: Context, action_id: Id) -> AgentActionOut:
        async with acting(ctx, tool_deps, "get_agent_action") as call:
            action = await get(call.session, AgentAction, action_id)
            if scope_of(action.tool) not in call.principal.scopes:
                raise Problem(
                    403, "insufficient-scope", "Missing scope", required_scope=scope_of(action.tool)
                )
            if action.requested_by != call.principal.sub and not agent_actions.visible_to(
                call.who, action
            ):
                raise Problem(404, "not-found", "Not found")
            return AgentActionOut.model_validate(agent_actions.view(action))

    # --- write -----------------------------------------------------------------------------

    @tool(
        "create_opening",
        "Draft a requisition",
        "Create a draft multi-branch requisition (never published). Discriminatory wording is "
        "flagged in lint_findings and blocks publishing until fixed. Pay is in whole toman; "
        "the answer repeats it in words (pay_in_words): tell the person those words.",
    )
    async def create_opening(
        ctx: Context,
        idempotency_key: Key,
        employment_type: Literal["full_time", "part_time", "seasonal", "temporary"],
        pay: PayToman,
        allocations: Annotated[list[Allocation], Field(min_length=1, max_length=200)],
        title: Annotated[str | None, Field(max_length=120)] = None,
        role_template_id: Id | None = None,
        shifts: list[ShiftIn] | None = None,
        required_documents: list[str] | None = None,
        rules: list[RuleIn] | None = None,
        deadline: date | None = None,
    ) -> CreatedOpening:
        arguments = {
            "employment_type": employment_type,
            "pay": pay.model_dump(mode="json"),
            "allocations": [a.model_dump() for a in allocations],
            "title": title,
            "role_template_id": role_template_id,
            "shifts": [s.model_dump(mode="json") for s in shifts or []],
            "required_documents": required_documents or [],
            "rules": [r.model_dump(mode="json") for r in rules or []] if rules else None,
            "deadline": deadline,
        }
        async with acting(
            ctx, tool_deps, "create_opening", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return CreatedOpening.model_validate(call.replayed)
            call.who.require("region_manager")
            if not (title or role_template_id):
                raise Problem(422, "validation-error", "title or role_template_id is required")
            stored = pay.rials()
            requisition = await requisitions.create(
                call.session,
                call.who,
                title=title,
                role_template_id=role_template_id,
                description="",
                employment_type=employment_type,
                pay=stored,
                shifts=shifts or [],
                required_documents=required_documents or [],
                deadline=deadline,
                allocations=[(a.branch_id, a.headcount) for a in allocations],
                rules=rules,
                ordering=None,
                channels=None,
                created_via="mcp",
            )
            openings = await requisitions.openings_of(call.session, requisition.id)
            manager = str(get_settings().manager_url).rstrip("/")
            return call.keep(
                CreatedOpening(
                    requisition_id=requisition.id,
                    status="draft",
                    opening_ids=[o.id for o in openings],
                    lint_findings=requisition.lint_findings,
                    pay_in_words=in_words(stored),
                    console_url=f"{manager}/hq/requisitions/{requisition.id}",
                )
            )

    @tool(
        "screen_applications",
        "Screen applications",
        "Run the requisition's explainable rules on all its open applications (bulk screening). "
        "Rules only sort into eligible / not eligible / needs review — nobody is rejected, and "
        "a booked person is flagged for a person to check, never cancelled. dry_run shows the "
        "changes without saving them.",
    )
    async def screen_applications(
        ctx: Context,
        idempotency_key: Key,
        requisition_id: Id,
        dry_run: bool = False,
    ) -> Screened:
        arguments = {"requisition_id": requisition_id, "dry_run": dry_run}
        async with acting(
            ctx, tool_deps, "screen_applications", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return Screened.model_validate(call.replayed)
            call.who.require("recruiter")
            requisition = await get(call.session, Requisition, requisition_id, lock=True)
            result = await requisitions.reevaluate(
                call.session, requisition, dry_run=dry_run, explain=True
            )
            if not dry_run:
                audit(
                    call.session,
                    call.principal,
                    tenant_id=call.who.tenant_id,
                    action="requisition.reevaluated",
                    target=requisition.id,
                    details={"changed": result["changed"], "via": "mcp"},
                )
            return call.keep(Screened.model_validate(result))

    @tool(
        "pause_opening",
        "Pause an ad",
        "Pause one branch's ad: it stops taking new applicants in every channel and can be "
        "published again later with publish_opening. People who already applied are not "
        "affected. Use the opening id from list_branch_openings.",
    )
    async def pause_opening(ctx: Context, idempotency_key: Key, opening_id: Id) -> OpeningPaused:
        from fori_api.api.v1.openings import _opening, _set_status, opening_out

        arguments = {"opening_id": opening_id}
        async with acting(
            ctx, tool_deps, "pause_opening", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return OpeningPaused.model_validate(call.replayed)
            opening = await _opening(
                call.session, opening_id, call.who, "branch_manager", lock=True
            )
            if opening.status != "open":
                raise Problem(409, "invalid-transition", f"The ad is {opening.status}, not open")
            requisition = await get(call.session, Requisition, opening.requisition_id)
            await _set_status(call.session, call.platform, requisition, opening, "paused")
            audit(
                call.session,
                call.principal,
                tenant_id=call.who.tenant_id,
                action="opening.paused",
                target=opening.id,
            )
            out = await opening_out(call.session, opening)
            return call.keep(
                OpeningPaused(opening_id=out.id, status=out.status, branch=dict(out.branch))
            )

    @tool(
        "import_applicant",
        "Import an applicant",
        "Bring a person who answered this ad somewhere else (a job board, a messenger) into "
        "the ad's queue: applicant is their name and mobile as shown there, source is the "
        "site and the address of the page. They wait in the review queue, nothing is sent to "
        "them, and the same page or the same person never makes a second application. A "
        "mobile is required, because Fori knows an applicant by it. Returns the application "
        "id and whether it is new, never the person's details.",
    )
    async def import_applicant(
        ctx: Context,
        idempotency_key: Key,
        opening_id: Id,
        applicant: FoundApplicant,
        source: FoundOn,
    ) -> ImportedApplicant:
        arguments = {
            "opening_id": opening_id,
            "applicant": applicant.model_dump(),
            "source": source.model_dump(),
        }
        async with acting(
            ctx, tool_deps, "import_applicant", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return ImportedApplicant.model_validate(call.replayed)
            if not (applicant.phone or "").strip():
                raise Problem(
                    422, "validation-error", "Invalid input", "a mobile number is required"
                )
            application, created = await imports.import_applicant(
                call.session,
                call.who,
                opening_id=opening_id,
                name=applicant.name,
                phone=str(applicant.phone),
                note=applicant.note,
                provider=source.provider,
                url=source.url,
                author=call.principal.sub,
            )
            if created:
                audit(
                    call.session,
                    call.principal,
                    tenant_id=call.who.tenant_id,
                    action="application.imported",
                    target=application.id,
                    details={"provider": source.provider, "agent": call.principal.agent},
                )
            manager = str(get_settings().manager_url).rstrip("/")
            return call.keep(
                ImportedApplicant(
                    application_id=application.id,
                    created=created,
                    application_status=application.status,
                    console_url=f"{manager}/applications/{application.id}",
                )
            )

    # --- outward ---------------------------------------------------------------------------

    @tool(
        "publish_opening",
        "Publish an opening",
        "Publish a draft or paused requisition in the chosen branches and channels. Outward: "
        "it goes live only after two independent local administrators approve it.",
    )
    async def publish_opening(
        ctx: Context,
        idempotency_key: Key,
        requisition_id: Id,
        branch_ids: list[Id] | None = None,
        channels: list[Annotated[str, Field(max_length=40)]] | None = None,
    ) -> PendingApproval:
        arguments = {
            "requisition_id": requisition_id,
            "branch_ids": branch_ids,
            "channels": channels,
        }
        async with acting(
            ctx, tool_deps, "publish_opening", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return PendingApproval.model_validate(call.replayed)
            requisition = await get(call.session, Requisition, requisition_id)
            targets = await publish_targets(call.session, call.who, requisition, branch_ids)
            if requisition.status not in ("draft", "paused"):
                raise Problem(409, "invalid-transition", f"The requisition is {requisition.status}")
            requisitions.ensure_publishable(requisition)
            return await call.hold(
                arguments,
                {
                    "requisition_id": requisition.id,
                    "title": requisition.title,
                    "branch_ids": targets,
                    "channels": channels or requisition.channels,
                    "pay": in_words(requisitions.pay_of(requisition))["fa"],
                },
            )

    @tool(
        "post_opening",
        "Post an ad on more channels",
        "Post one branch's open ad on more channels: the company channel ('own_channel'), a "
        "Telegram, Bale or Eitaa channel the company connected in Resana ('board:telegram', "
        "'board:bale', 'board:eitaa'), a job board ('jobinja' or 'board:jobinja': posted by the "
        "company's paired browser where the old Core is in use, otherwise a guided post a "
        "person finishes by hand; mode 'guided_manual' asks for that by name) or the QR poster "
        "('qr'). A channel the ad is already live on is left as it is. Use the opening id from "
        "list_branch_openings. Outward: two independent local administrators must approve.",
    )
    async def post_opening(
        ctx: Context,
        idempotency_key: Key,
        opening_id: Id,
        channels: Annotated[list[ChannelPick], Field(min_length=1, max_length=10)],
    ) -> PendingApproval:
        arguments = {"opening_id": opening_id, "channels": [c.model_dump() for c in channels]}
        async with acting(
            ctx, tool_deps, "post_opening", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return PendingApproval.model_validate(call.replayed)
            opening, requisition, branch, picked = await post_targets(
                call.session, call.who, opening_id, channels
            )
            return await call.hold(
                arguments,
                {
                    "opening_id": opening.id,
                    "title": requisition.title,
                    "branch": branch.name,
                    "branch_ids": [opening.branch_id],
                    "channels": list(picked),
                },
            )

    @tool(
        "book_interviews",
        "Book interviews",
        "Book applicants into interview slots and message them (up to 50). Every pair is "
        "checked now (eligibility for the slot's branch, cut-off, night hours under 18); "
        "outward: returns pending_approval and books after a person approves.",
    )
    async def book_interviews(
        ctx: Context,
        idempotency_key: Key,
        bookings: Annotated[list[BookingRequest], Field(min_length=1, max_length=50)],
    ) -> PendingApproval:
        arguments = {"bookings": [b.model_dump() for b in bookings]}
        async with acting(
            ctx, tool_deps, "book_interviews", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return PendingApproval.model_validate(call.replayed)
            seen: set[str] = set()
            branches: set[str] = set()
            slots: set[str] = set()
            for item in bookings:
                if item.application_id in seen:
                    raise Problem(
                        422, "validation-error", "Invalid input", "One slot per application"
                    )
                seen.add(item.application_id)
                slot = await bookable(call.session, call.who, item)
                branches.add(slot.branch_id)
                slots.add(slot.id)
            return await call.hold(
                arguments,
                {
                    "count": len(bookings),
                    "branch_ids": sorted(branches),
                    "slot_ids": sorted(slots),
                    "application_ids": [b.application_id for b in bookings],
                },
            )

    @tool(
        "request_voice_screening",
        "Request a voice screening",
        "Ask a legacy voice dispatcher to collect missing answers after approval. "
        "Unavailable on Core v2. Outward: returns pending_approval.",
    )
    async def request_voice_screening(
        ctx: Context,
        idempotency_key: Key,
        application_id: Id,
        language: Literal["fa", "en"] = "fa",
    ) -> PendingApproval:
        from fori_api.api.v1.applications import load

        arguments = {"application_id": application_id, "language": language}
        async with acting(
            ctx, tool_deps, "request_voice_screening", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return PendingApproval.model_validate(call.replayed)
            voice.enabled()
            application = await load(call.session, call.who, application_id)
            branch_ids = list(application.branch_prefs)
            call.who.require("branch_manager", branch_ids[0] if branch_ids else None)
            requisition = await get(call.session, Requisition, application.requisition_id)
            if await voice.active(call.session, application.id) is not None:
                raise Problem(409, "invalid-transition", "A voice screening is already waiting")
            questions = await voice.open_questions(call.session, application, requisition)
            if not questions:
                raise Problem(409, "invalid-transition", "Nothing is missing from this application")
            return await call.hold(
                arguments,
                {
                    "application_id": application.id,
                    "branch_ids": branch_ids,
                    "question_ids": [q["question_id"] for q in questions],
                    "language": language,
                },
            )

    @tool(
        "propose_kadr_transfer",
        "Hand over to Kadr",
        "Hand an applicant who agreed to be kept for other roles over to Kadr for an HQ role. "
        "Specify the Kadr job_id. The optional note is for the reviewer only. "
        "Outward: returns pending_approval. Available when Kadr is connected.",
    )
    async def propose_kadr_transfer(
        ctx: Context,
        idempotency_key: Key,
        application_id: Id,
        job_id: Id | None = None,
        note: Annotated[str | None, Field(max_length=500)] = None,
    ) -> PendingApproval:
        from fori_api.api.v1.applications import load

        arguments = {"application_id": application_id, "note": note, "job_id": job_id}
        async with acting(
            ctx, tool_deps, "propose_kadr_transfer", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return PendingApproval.model_validate(call.replayed)
            call.who.require("recruiter")
            application = await load(call.session, call.who, application_id)
            await kadr.check(call.session, application)
            if not job_id:
                raise Problem(422, "validation-error", "Choose a Kadr job")
            return await call.hold(
                arguments,
                {
                    "application_id": application.id,
                    "branch_ids": list(application.branch_prefs),
                    "to": "kadr",
                    "job_id": job_id,
                    "note": note,
                },
            )

    # --- critical --------------------------------------------------------------------------

    @tool(
        "send_offer",
        "Send offers",
        "Send drafted offers (a person's hire decision drafts them). Critical: never sent from "
        "here — a person reviews the list and sends it; more than 20 needs their one-time code.",
    )
    async def send_offer(
        ctx: Context,
        idempotency_key: Key,
        offer_ids: Annotated[list[Id], Field(min_length=1, max_length=100)],
        channels: Annotated[list[Literal["sms", "bale", "telegram"]], Field(min_length=1)],
    ) -> PendingApproval:
        wanted = list(channels)
        ids = list(dict.fromkeys(offer_ids))
        arguments = {"offer_ids": ids, "channels": wanted}
        async with acting(
            ctx, tool_deps, "send_offer", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return PendingApproval.model_validate(call.replayed)
            rows = (
                await call.session.scalars(select(Offer).where(Offer.id.in_(ids)).with_for_update())
            ).all()
            if len(rows) != len(ids):
                raise Problem(404, "not-found", "Unknown offers")
            policy = (await config.effective(call.session)).offer_policy.sender
            for offer in rows:
                if not offers.may_send(call.who, offer.branch_id, policy):
                    raise Problem(
                        403,
                        "offer-policy-denied" if policy == "hq_only" else "branch-scope-denied",
                        "Not allowed to send this offer",
                        offer_id=offer.id,
                    )
                if offer.status != "draft":
                    raise Problem(409, "invalid-transition", f"{offer.id} is {offer.status}")
            batch = OfferBatch(
                id=new_id("ofb"),
                tenant_id=call.who.tenant_id,
                offer_ids=ids,
                channels=wanted,
                created_by_type=agent_actions.requester_type(call.principal),
                created_by_id=call.principal.sub,
                agent=call.principal.agent,
            )
            call.session.add(batch)
            for offer in rows:
                offer.batch_id = batch.id
            await call.session.flush()
            return await call.hold(
                {**arguments, "batch_id": batch.id},
                {
                    "batch_id": batch.id,
                    "count": len(ids),
                    "pay": sorted({in_words(offers.pay_kept(o))["fa"] for o in rows}),
                    "branch_ids": sorted({o.branch_id for o in rows}),
                    "step_up": len(ids) > offers.STEP_UP_ABOVE,
                },
            )

    @tool(
        "record_start",
        "Record day one",
        "Record whether a hire came to work on their first day (fori.candidate.started; "
        "onboarding and payroll follow it). Critical: returns pending_approval.",
    )
    async def record_start(
        ctx: Context,
        idempotency_key: Key,
        offer_id: Id,
        started: bool,
    ) -> PendingApproval:
        arguments = {"offer_id": offer_id, "started": started}
        async with acting(
            ctx, tool_deps, "record_start", key=idempotency_key, arguments=arguments
        ) as call:
            if call.replayed is not None:
                return PendingApproval.model_validate(call.replayed)
            offer = await get(call.session, Offer, offer_id)
            call.who.require("branch_manager", offer.branch_id)
            if offer.status != "accepted" or offer.start_status != "pending":
                raise Problem(
                    409,
                    "invalid-transition",
                    f"The offer is {offer.status} ({offer.start_status})",
                )
            return await call.hold(
                arguments,
                {
                    "offer_id": offer.id,
                    "application_id": offer.application_id,
                    "branch_ids": [offer.branch_id],
                    "started": started,
                    "start_date": offer.start_date.isoformat(),
                },
            )


# --- shared checks (the tool with the caller's access, the executor with the approver's) ------


def _offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    if not cursor.isdigit() or len(cursor) > 6:
        raise Problem(400, "invalid-cursor", "Invalid cursor")
    return int(cursor)


async def publish_targets(
    session: AsyncSession, who: Access, requisition: Requisition, branch_ids: list[str] | None
) -> list[str]:
    openings = await requisitions.openings_of(session, requisition.id)
    targets = [o.branch_id for o in openings if not branch_ids or o.branch_id in branch_ids]
    if branch_ids and set(branch_ids) - set(targets):
        raise Problem(
            422,
            "validation-error",
            "Invalid input",
            "A branch is not part of this requisition",
            branch_ids=sorted(set(branch_ids) - set(targets)),
        )
    who.require_all("region_manager", targets)
    return targets


async def post_targets(
    session: AsyncSession,
    who: Access,
    opening_id: str,
    channels: list[ChannelPick],
    *,
    lock: bool = False,
) -> tuple[Opening, Requisition, Branch, dict[str, Literal["companion", "guided_manual"] | None]]:
    """The ad may be posted on these channels by this person now (else a problem)."""
    from fori_api.api.v1.openings import _opening

    opening = await _opening(session, opening_id, who, "recruiter", lock=lock)
    if opening.status != "open":
        raise Problem(409, "opening-closed", "This opening is closed")
    picked = {distribution.channel_key(c.channel): c.mode for c in channels}
    for channel, mode in picked.items():
        distribution.mode_of(channel, mode)
    requisition = await get(session, Requisition, opening.requisition_id)
    branch = await get(session, Branch, opening.branch_id)
    return opening, requisition, branch, picked


async def bookable(session: AsyncSession, who: Access, item: BookingRequest) -> Slot:
    """The person may book this application into this slot right now (else a problem)."""
    from fori_api.api.v1.applications import load

    application = await load(session, who, item.application_id)
    slot = await get(session, Slot, item.slot_id)
    who.require("branch_manager", slot.branch_id)
    applicant = await get(session, Applicant, application.applicant_id)
    await scheduling.check_bookable(
        session,
        application=application,
        applicant=applicant,
        slot=slot,
        settings=await config.effective(session, slot.branch_id),
    )
    current = await scheduling.active_booking(session, application.id)
    if current is not None and current.status != "held":
        raise Problem(
            409, "active-booking-exists", "An active booking already exists", booking_id=current.id
        )
    return slot
