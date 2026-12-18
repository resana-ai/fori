"""Scope the local two-person rule independently of Core's permission check."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.errors import Problem
from fori_api.models.agents import AgentAction
from fori_api.models.candidates import Application
from fori_api.models.decisions import Offer
from fori_api.models.hiring import Opening, Requisition

PUBLICATION = frozenset(
    {
        "publish_opening",
        "post_opening",
        "update_requisition",
        "change_requisition",
        "change_opening",
        "set_opening_headcount",
        "take_down_ad",
        "set_allocations",
    }
)
TERMS = frozenset({"send_offer", "withdraw_offer", "extend_offer", "record_start"})
PERMANENT = frozenset(
    {
        "propose_kadr_transfer",
        "delete_item",
        "resolve_review_request",
        "confirm_outcomes",
    }
)


def requires_two(tool: str, summary: dict[str, Any]) -> bool:
    if tool in PUBLICATION or tool in TERMS or tool in PERMANENT:
        return True
    values = summary.get("values")
    if tool == "decide_application":
        decision: object = values.get("type") if isinstance(values, dict) else None
        return decision != "hold"
    if tool == "update_many_applications":
        action: object = values.get("action") if isinstance(values, dict) else None
        return action not in ("hold", "request_documents", "invite_to_book")
    return False


def independent(action: AgentAction, user_id: str) -> bool:
    source = action.arguments.get("_review") or {}
    return user_id != action.requested_by and user_id not in source.get("authors", [])


def _stale() -> Problem:
    return Problem(409, "list-changed", "Refresh the source and submit a new request")


async def source(
    session: AsyncSession, action: AgentAction, *, lock: bool = False
) -> dict[str, Any]:
    """Keep editor identities and source versions off the public action response."""
    tenant = action.tenant_id
    values = action.summary.get("values") or {}
    args = action.arguments
    authors: set[str] = set()
    versions: dict[str, int] = {}
    if action.tool in PUBLICATION:
        rid = args.get("requisition_id") or values.get("requisition_id")
        opening_id = args.get("opening_id") or values.get("opening_id")
        if opening_id:
            opening_query = select(Opening).where(
                Opening.tenant_id == tenant, Opening.id == opening_id
            )
            op = await session.scalar(opening_query.with_for_update() if lock else opening_query)
            if not op:
                raise _stale()
            rid = op.requisition_id
            versions[op.id] = op.version
        if rid:
            req_query = select(Requisition).where(
                Requisition.tenant_id == tenant, Requisition.id == rid
            )
            req = await session.scalar(req_query.with_for_update() if lock else req_query)
            if not req:
                raise _stale()
            authors.add(req.created_by)
            authors.update(req.review_editors)
            versions[req.id] = req.version
    elif action.tool in TERMS:
        ids = set(args.get("offer_ids") or [args.get("offer_id") or values.get("offer_id")])
        offer_query = (
            select(Offer).where(Offer.tenant_id == tenant, Offer.id.in_(ids)).order_by(Offer.id)
        )
        offers = (
            await session.scalars(offer_query.with_for_update() if lock else offer_query)
        ).all()
        if len(offers) != len(ids):
            raise _stale()
        for offer in offers:
            authors.add(offer.created_by)
            if action.tool != "send_offer":
                versions[offer.id] = offer.version
    elif action.tool == "propose_kadr_transfer":
        application_query = select(Application).where(
            Application.tenant_id == tenant, Application.id == args.get("application_id")
        )
        app = await session.scalar(
            application_query.with_for_update() if lock else application_query
        )
        if not app:
            raise _stale()
        versions[app.id] = app.version
    return {"authors": sorted(authors), "versions": versions}


async def verify(session: AsyncSession, action: AgentAction) -> None:
    saved = action.arguments.get("_review")
    if saved is None and not requires_two(action.tool, action.summary):
        return
    if saved != await source(session, action, lock=True):
        raise _stale()
