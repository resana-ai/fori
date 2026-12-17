"""Requisitions, rules and lint, role templates, ad preview, allocations and policy reviews."""

import asyncio
import contextlib
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import func, select, true

from fori_api.access import Access, access
from fori_api.concurrency import check_if_match, set_etag
from fori_api.deps import PlatformDep, TenantDB
from fori_api.domain import lint as lint_domain
from fori_api.domain import roles as system_roles
from fori_api.domain.text import NO_MONEY, ad_text, polish_matches
from fori_api.errors import Problem, problem_responses
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.hiring import Opening, PolicyReview, Requisition, RoleTemplate, RuleSet
from fori_api.models.org import Branch
from fori_api.pagination import Cursor, Limit, Page, paginate, total_of
from fori_api.platform.prompts import AD_POLISH_ID
from fori_api.schemas.hiring import (
    AdPreviewIn,
    AdPreviewItem,
    AdPreviewOut,
    AllocationsIn,
    AllocationsOut,
    LintIn,
    LintOut,
    PolicyReviewIn,
    PolicyReviewOut,
    ReevaluateIn,
    ReevaluateOut,
    RequisitionIn,
    RequisitionListItem,
    RequisitionOut,
    RequisitionPatch,
    RoleTemplateIn,
    RoleTemplateOut,
    RoleTemplatePatch,
    RuleSetOut,
    RulesIn,
    RulesPreviewOut,
)
from fori_api.services import distribution, reference, requisitions, screening
from fori_api.services.common import get
from fori_api.services.events import audit
from fori_api.services.search import folded, matches_key

POLISH_WAIT = 18.0  # seconds the ad preview waits for its optional edit, for all texts together

router = APIRouter(tags=["requisitions"], route_class=IdempotentRoute)

Read = Annotated[Access, Depends(access("fori.requisitions:read", "branch_manager"))]
Draft = Annotated[Access, Depends(access("fori.requisitions:write", "region_manager"))]
HQ = Annotated[Access, Depends(access("fori.requisitions:write", "recruiter"))]
Publish = Annotated[Access, Depends(access("fori.publications:write", "region_manager"))]
Admin = Annotated[Access, Depends(access("fori.requisitions:write", "admin"))]
IfMatch = Annotated[str | None, Header(description="ETag of the copy you edited")]
ETAG_ERRORS = problem_responses(412, 428)


async def _requisition(
    session: Any, requisition_id: str, who: Access, *, lock: bool = False
) -> Requisition:
    requisition = await get(session, Requisition, requisition_id, lock=lock)
    scope = who.branches("branch_manager")
    if scope is not None:
        mine = await session.scalar(
            select(Opening.id).where(
                Opening.requisition_id == requisition_id, Opening.branch_id.in_(scope)
            )
        )
        if mine is None:
            raise Problem(403, "branch-scope-denied", "Outside your branches")
    return requisition


async def _require_region(session: Any, requisition: Requisition, who: Access, label: str) -> None:
    """Region managers act only when every branch of the requisition is in their region."""
    if who.is_hq:
        return
    branch_ids = [o.branch_id for o in await requisitions.openings_of(session, requisition.id)]
    who.require_all(label, branch_ids)


# --- role templates -----------------------------------------------------------------------------


def _template_out(row: RoleTemplate) -> RoleTemplateOut:
    rules = requisitions.checked_rules(row.default_rules, set())
    findings = requisitions.lint_findings(row.title, "", rules)
    return RoleTemplateOut(
        id=row.id,
        system=False,
        title=row.title,
        default_shifts=row.default_shifts,
        default_documents=row.default_documents,
        default_rules=row.default_rules,
        lint_version=row.lint_version,
        lint_findings=[f.as_dict() for f in findings],
        version=row.version,
    )


@router.get("/role-templates", tags=["role-templates"], summary="System and organisation templates")
async def list_role_templates(session: TenantDB, who: HQ) -> list[RoleTemplateOut]:
    system = [RoleTemplateOut(**system_roles.as_template(r)) for r in system_roles.SYSTEM_ROLES]
    own = (await session.scalars(select(RoleTemplate).order_by(RoleTemplate.title))).all()
    return system + [_template_out(r) for r in own]


@router.post(
    "/role-templates", tags=["role-templates"], status_code=201, summary="Create an org template"
)
async def create_role_template(
    body: RoleTemplateIn, session: TenantDB, who: HQ, response: Response
) -> RoleTemplateOut:
    requisitions.checked_rules(body.default_rules, set())  # only allowed rule types
    row = RoleTemplate(
        id=new_id("rlt"),
        tenant_id=who.tenant_id,
        title=body.title,
        default_shifts=requisitions.shifts_json(body.default_shifts),
        default_documents=list(body.default_documents),
        default_rules=[r.model_dump(exclude_none=True) for r in body.default_rules],
        lint_version=lint_domain.DICTIONARY_VERSION,
    )
    session.add(row)
    await session.flush()
    set_etag(response, row.version)
    return _template_out(row)


@router.patch(
    "/role-templates/{template_id}",
    tags=["role-templates"],
    summary="Edit an org template (system templates are read-only)",
    responses=ETAG_ERRORS,
)
async def update_role_template(
    template_id: str,
    body: RoleTemplatePatch,
    session: TenantDB,
    who: HQ,
    response: Response,
    if_match: IfMatch = None,
) -> RoleTemplateOut:
    if template_id in system_roles.BY_KEY:
        raise Problem(409, "invalid-transition", "System templates are read-only")
    row = await get(session, RoleTemplate, template_id, lock=True)
    check_if_match(if_match, row.version)
    if body.title is not None:
        row.title = body.title
    if body.default_shifts is not None:
        row.default_shifts = requisitions.shifts_json(body.default_shifts)
    if body.default_documents is not None:
        row.default_documents = list(body.default_documents)
    if body.default_rules is not None:
        requisitions.checked_rules(body.default_rules, set())
        row.default_rules = [r.model_dump(exclude_none=True) for r in body.default_rules]
    row.lint_version = lint_domain.DICTIONARY_VERSION
    row.version += 1
    set_etag(response, row.version)
    return _template_out(row)


@router.delete(
    "/role-templates/{template_id}", tags=["role-templates"], status_code=204, summary="Delete"
)
async def delete_role_template(template_id: str, session: TenantDB, who: HQ) -> Response:
    if template_id in system_roles.BY_KEY:
        raise Problem(409, "invalid-transition", "System templates are read-only")
    await session.delete(await get(session, RoleTemplate, template_id))
    return Response(status_code=204)


# --- requisitions -------------------------------------------------------------------------------


@router.get("/requisitions", summary="Requisitions (branch managers see those with their share)")
async def list_requisitions(
    session: TenantDB,
    who: Read,
    status: Annotated[str | None, Query(pattern="^(draft|open|paused|filled|closed)$")] = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    limit: Limit = 20,
    cursor: Cursor = None,
) -> Page[RequisitionListItem]:
    stmt = select(Requisition)
    scope = who.branches("branch_manager")
    if scope is not None:
        stmt = stmt.where(
            Requisition.id.in_(select(Opening.requisition_id).where(Opening.branch_id.in_(scope)))
        )
    if status:
        stmt = stmt.where(Requisition.status == status)
    if q:
        # PostgreSQL otherwise folds the same title for *each* query word.
        # Only authorized ids and titles reach this request-local projection.
        titles = (
            stmt.with_only_columns(Requisition.id, folded(Requisition.title).label("spelling"))
            .cte("visible_titles")
            .prefix_with("MATERIALIZED", dialect="postgresql")
        )
        matching = select(titles.c.id).where(matches_key(q, titles.c.spelling))
        stmt = stmt.where(Requisition.id.in_(matching))
    total = await total_of(session, stmt)
    rows, next_cursor = await paginate(
        session,
        stmt,
        created_at=Requisition.created_at,
        id_=Requisition.id,
        limit=limit,
        cursor=cursor,
    )
    totals = {
        rid: (n, h, f)
        for rid, n, h, f in (
            await session.execute(
                select(
                    Opening.requisition_id,
                    func.count(),
                    func.coalesce(func.sum(Opening.headcount), 0),
                    func.coalesce(func.sum(Opening.filled_count), 0),
                )
                .where(
                    Opening.requisition_id.in_([r.id for r in rows]),
                    Opening.branch_id.in_(scope) if scope is not None else true(),
                )
                .group_by(Opening.requisition_id)
            )
        ).all()
    }
    return Page(
        items=[
            RequisitionListItem(
                id=r.id,
                title=r.title,
                status=r.status,
                employment_type=r.employment_type,
                branches=int(totals.get(r.id, (0, 0, 0))[0]),
                headcount=int(totals.get(r.id, (0, 0, 0))[1]),
                filled=int(totals.get(r.id, (0, 0, 0))[2]),
                deadline=r.deadline,
                opened_at=r.opened_at,
                created_at=r.created_at,
            )
            for r in rows
        ],
        next_cursor=next_cursor,
        total=total,
    )


@router.post(
    "/requisitions",
    status_code=201,
    summary="Create a draft multi-branch requisition (invisible in every channel until opened)",
)
async def create_requisition(
    body: RequisitionIn, session: TenantDB, who: Draft, response: Response
) -> RequisitionOut:
    requisition = await requisitions.create(
        session,
        who,
        title=body.title,
        role_template_id=body.role_template_id,
        description=body.description,
        employment_type=body.employment_type,
        pay=body.pay,
        shifts=body.shifts,
        required_documents=body.required_documents,
        deadline=body.deadline,
        allocations=[(a.branch_id, a.headcount) for a in body.allocations],
        rules=body.rules,
        ordering=body.ordering,
        channels=body.channels,
    )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.created",
        target=requisition.id,
    )
    set_etag(response, requisition.version)
    response.headers["Location"] = f"/v1/requisitions/{requisition.id}"
    return RequisitionOut(**await requisitions.view(session, requisition, who))


@router.get("/requisitions/{requisition_id}", summary="One requisition with its branch shares")
async def get_requisition(
    requisition_id: str, session: TenantDB, who: Read, response: Response
) -> RequisitionOut:
    requisition = await _requisition(session, requisition_id, who)
    set_etag(response, requisition.version)
    return RequisitionOut(**await requisitions.view(session, requisition, who))


@router.patch(
    "/requisitions/{requisition_id}",
    summary="Edit fields; pay or shift changes mark posters stale",
    responses=ETAG_ERRORS,
)
async def update_requisition(
    requisition_id: str,
    body: RequisitionPatch,
    session: TenantDB,
    who: HQ,
    response: Response,
    if_match: IfMatch = None,
) -> RequisitionOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    check_if_match(if_match, requisition.version)
    await requisitions.update(session, requisition, body.model_dump(exclude_unset=True), who)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.updated",
        target=requisition.id,
    )
    set_etag(response, requisition.version)
    return RequisitionOut(**await requisitions.view(session, requisition, who))


@router.get("/requisitions/{requisition_id}/rules", summary="Current rule set (ETag = version)")
async def get_rules(
    requisition_id: str, session: TenantDB, who: Read, response: Response
) -> RuleSetOut:
    requisition = await _requisition(session, requisition_id, who)
    row = await screening.rule_set(session, requisition)
    if row is None:
        raise Problem(404, "not-found", "No rules yet")
    set_etag(response, row.version)
    return RuleSetOut(**requisitions.rule_set_out(row))


@router.put(
    "/requisitions/{requisition_id}/rules",
    summary="Save rules and ordering as a new version (only allowed types; linted)",
    responses=ETAG_ERRORS,
)
async def put_rules(
    requisition_id: str,
    body: RulesIn,
    session: TenantDB,
    who: HQ,
    response: Response,
    if_match: IfMatch = None,
) -> RuleSetOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    check_if_match(if_match, requisition.rule_set_version)
    row = await requisitions.put_rules(session, requisition, body.rules, body.ordering, who)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.rules_changed",
        target=requisition.id,
        details={"version": row.version},
    )
    set_etag(response, row.version)
    return RuleSetOut(**requisitions.rule_set_out(row))


@router.post(
    "/requisitions/{requisition_id}/rules/preview",
    summary="Effect of each rule on the last 90 days of applicants (counts only)",
)
async def preview_rules(
    requisition_id: str, body: RulesIn, session: TenantDB, who: HQ
) -> RulesPreviewOut:
    requisition = await get(session, Requisition, requisition_id)
    return RulesPreviewOut(**await requisitions.preview_rules(session, requisition, body.rules))


@router.get("/requisitions/{requisition_id}/rules/versions", summary="Rule set history")
async def rule_versions(requisition_id: str, session: TenantDB, who: HQ) -> list[RuleSetOut]:
    await get(session, Requisition, requisition_id)
    rows = await session.scalars(
        select(RuleSet)
        .where(RuleSet.requisition_id == requisition_id)
        .order_by(RuleSet.version.desc())
    )
    return [RuleSetOut(**requisitions.rule_set_out(r)) for r in rows.all()]


@router.post(
    "/requisitions/{requisition_id}/rules/reevaluate",
    summary="Re-evaluate open applications with the current rules (dry_run by default)",
)
async def reevaluate(
    requisition_id: str, body: ReevaluateIn, session: TenantDB, who: HQ
) -> ReevaluateOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    result = await requisitions.reevaluate(session, requisition, dry_run=body.dry_run)
    if not body.dry_run:
        audit(
            session,
            who.principal,
            tenant_id=who.tenant_id,
            action="requisition.reevaluated",
            target=requisition.id,
            details={"changed": result["changed"]},
        )
    return ReevaluateOut(**result)


@router.post("/requisitions/{requisition_id}/lint", summary="Lint title, text and rules (no save)")
async def lint(requisition_id: str, body: LintIn, session: TenantDB, who: HQ) -> LintOut:
    requisition = await get(session, Requisition, requisition_id)
    branch_ids = {o.branch_id for o in await requisitions.openings_of(session, requisition.id)}
    rules = (
        requisitions.checked_rules(body.rules, branch_ids)
        if body.rules is not None
        else (await screening.current_rules(session, requisition))[0]
    )
    findings = requisitions.lint_findings(
        body.title if body.title is not None else requisition.title,
        body.description if body.description is not None else requisition.description,
        rules,
        await reference.lint_extras(session),
    )
    return LintOut(
        dictionary_version=lint_domain.DICTIONARY_VERSION,
        findings=[f.as_dict() for f in findings],
        blocking=len(lint_domain.blocking(findings)),
    )


@router.post(
    "/requisitions/{requisition_id}/ad-preview",
    summary="Exact text per branch and channel; optional AI polishing must keep every fact",
)
async def ad_preview(
    requisition_id: str, body: AdPreviewIn, session: TenantDB, who: Read, platform: PlatformDep
) -> AdPreviewOut:
    requisition = await _requisition(session, requisition_id, who)
    openings = await requisitions.openings_of(session, requisition.id)
    if body.branch_ids:
        openings = [o for o in openings if o.branch_id in body.branch_ids]
    channels = body.channels or requisition.channels or ["resana"]
    items = []
    # one wait for the whole preview: the plain text is always complete, the edit is optional
    ends = asyncio.get_running_loop().time() + POLISH_WAIT
    for opening in openings[:20]:
        branch = await get(session, Branch, opening.branch_id)
        ad = await distribution.ad_input(
            session, platform, requisition, branch, distribution.public_url(opening)
        )
        for channel in channels:
            text = ad_text(ad, channel=channel)
            item = AdPreviewItem(branch_id=branch.id, channel=channel, text=text)
            if body.polish:
                polished = None
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout_at(ends):
                        polished = await platform.polish_text(
                            prompt=AD_POLISH_ID,
                            org_id=who.tenant_id,
                            text=text,
                            fields={"title": requisition.title, "branch": branch.name},
                        )
                ok = bool(polished) and polish_matches(
                    text,
                    polished or "",
                    [
                        ad.title,
                        ad.company,
                        ad.city,
                        branch.name,
                        ad.district,
                        ad.apply_url,
                        NO_MONEY,
                    ],
                )
                # the platform's own legal-age line is in both texts; only new terms block
                known = {
                    (f.category, f.term)
                    for f in lint_domain.blocking(lint_domain.lint_text(text, "polished"))
                }
                ok = ok and not any(
                    (f.category, f.term) not in known
                    for f in lint_domain.blocking(lint_domain.lint_text(polished or "", "polished"))
                )
                item.polished = polished if ok else None
                item.match_ok = ok
                if ok and polished:
                    item.changed_lines = [
                        line for line in polished.splitlines() if line not in text.splitlines()
                    ]
            items.append(item)
    return AdPreviewOut(items=items)


@router.post(
    "/requisitions/{requisition_id}/open",
    summary="Open and publish in every branch × channel (lint must be clean, pay checked)",
    responses=problem_responses(402),
)
async def open_requisition(
    requisition_id: str,
    session: TenantDB,
    who: Publish,
    platform: PlatformDep,
    response: Response,
    branch_ids: Annotated[list[str] | None, Query()] = None,
    channels: Annotated[list[str] | None, Query()] = None,
) -> RequisitionOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    await _require_region(session, requisition, who, "region_manager")
    await requisitions.open_requisition(
        session, platform, requisition, branch_ids=branch_ids, channels=channels
    )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.opened",
        target=requisition.id,
    )
    set_etag(response, requisition.version)
    return RequisitionOut(**await requisitions.view(session, requisition, who))


@router.post(
    "/requisitions/{requisition_id}/pause",
    summary="Pause: ad pages say paused, new applications closed, bookings stay",
)
async def pause_requisition(
    requisition_id: str, session: TenantDB, who: Publish, platform: PlatformDep
) -> RequisitionOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    await _require_region(session, requisition, who, "region_manager")
    await requisitions.pause_requisition(session, platform, requisition)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.paused",
        target=requisition.id,
    )
    return RequisitionOut(**await requisitions.view(session, requisition, who))


@router.post(
    "/requisitions/{requisition_id}/resume",
    summary="Resume after a pause",
    responses=problem_responses(402),
)
async def resume_requisition(
    requisition_id: str, session: TenantDB, who: HQ, platform: PlatformDep
) -> RequisitionOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    if requisition.status != "paused":
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    await requisitions.open_requisition(session, platform, requisition)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.resumed",
        target=requisition.id,
    )
    return RequisitionOut(**await requisitions.view(session, requisition, who))


@router.post(
    "/requisitions/{requisition_id}/close",
    summary="Close in every channel (fori.job.closed; manual ads get a removal task)",
)
async def close_requisition(
    requisition_id: str, session: TenantDB, who: Publish, platform: PlatformDep
) -> RequisitionOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    await _require_region(session, requisition, who, "region_manager")
    await requisitions.close_requisition(session, platform, requisition)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.closed",
        target=requisition.id,
    )
    return RequisitionOut(**await requisitions.view(session, requisition, who))


@router.post(
    "/requisitions/{requisition_id}/duplicate",
    status_code=201,
    summary="Copy for the next peak (rules re-linted, pay to be approved again)",
)
async def duplicate_requisition(
    requisition_id: str, session: TenantDB, who: HQ, response: Response
) -> RequisitionOut:
    requisition = await get(session, Requisition, requisition_id)
    copy = await requisitions.duplicate(session, requisition, who)
    response.headers["Location"] = f"/v1/requisitions/{copy.id}"
    set_etag(response, copy.version)
    return RequisitionOut(**await requisitions.view(session, copy, who))


@router.get("/requisitions/{requisition_id}/allocations", summary="Shares and their history")
async def get_allocations(requisition_id: str, session: TenantDB, who: Draft) -> AllocationsOut:
    requisition = await get(session, Requisition, requisition_id)
    view = await requisitions.view(session, requisition, who)
    return AllocationsOut(
        openings=view["openings"],
        history=await requisitions.allocation_history(session, requisition_id),
    )


@router.put(
    "/requisitions/{requisition_id}/allocations",
    summary="Set each branch's share; never below its filled count; history kept",
    responses=problem_responses(402, 412, 428),
)
async def put_allocations(
    requisition_id: str,
    body: AllocationsIn,
    session: TenantDB,
    who: Draft,
    platform: PlatformDep,
    response: Response,
    if_match: IfMatch = None,
) -> AllocationsOut:
    requisition = await get(session, Requisition, requisition_id, lock=True)
    check_if_match(if_match, requisition.version)
    tasks = await requisitions.put_allocations(
        session,
        platform,
        requisition,
        [(i.branch_id, i.headcount) for i in body.items],
        body.reason,
        who,
    )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="requisition.allocations_changed",
        target=requisition.id,
    )
    set_etag(response, requisition.version)
    view = await requisitions.view(session, requisition, who)
    return AllocationsOut(
        openings=view["openings"],
        history=await requisitions.allocation_history(session, requisition_id),
        reopen_tasks=tasks,
    )


def _review_out(row: PolicyReview) -> PolicyReviewOut:
    return PolicyReviewOut(
        id=row.id,
        requisition_id=row.requisition_id,
        condition=row.condition,
        legal_basis=row.legal_basis,
        status=row.status,
        requested_by=row.requested_by,
        reviewer_id=row.reviewer_id,
        decided_at=row.decided_at,
        note=row.note,
        created_at=row.created_at,
    )


@router.post(
    "/requisitions/{requisition_id}/policy-reviews",
    status_code=201,
    summary="Ask Resana's policy queue about a condition claimed to be legally required",
)
async def request_policy_review(
    requisition_id: str, body: PolicyReviewIn, session: TenantDB, who: Admin
) -> PolicyReviewOut:
    await get(session, Requisition, requisition_id)
    row = PolicyReview(
        id=new_id("pol"),
        tenant_id=who.tenant_id,
        requisition_id=requisition_id,
        condition=body.condition,
        legal_basis=body.legal_basis,
        requested_by=who.user_id,
    )
    session.add(row)
    await session.flush()
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="policy_review.requested",
        target=row.id,
    )
    return _review_out(row)


@router.get(
    "/requisitions/{requisition_id}/policy-reviews", summary="Policy reviews of a requisition"
)
async def list_policy_reviews(
    requisition_id: str, session: TenantDB, who: HQ
) -> list[PolicyReviewOut]:
    rows = await session.scalars(
        select(PolicyReview)
        .where(PolicyReview.requisition_id == requisition_id)
        .order_by(PolicyReview.created_at)
    )
    return [_review_out(r) for r in rows.all()]
