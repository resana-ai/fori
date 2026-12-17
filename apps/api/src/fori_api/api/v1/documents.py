"""Document review queue for branches: accept or ask again, view through audited 5-minute links."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from fori_api import clock
from fori_api.access import Access, access
from fori_api.deps import PlatformDep, TenantDB
from fori_api.errors import Problem
from fori_api.idempotency import IdempotentRoute
from fori_api.models.decisions import DocumentRequest
from fori_api.schemas.common import PlausibleDate
from fori_api.services import documents
from fori_api.services.common import get
from fori_api.services.events import audit

router = APIRouter(tags=["documents"], route_class=IdempotentRoute)

Manager = Annotated[Access, Depends(access("fori.applications:write", "branch_manager"))]
ManagerRead = Annotated[Access, Depends(access("fori.applications:read", "branch_manager"))]


class ItemReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "resend"]
    note: str | None = Field(None, max_length=300)
    expiry_date: PlausibleDate | None = None
    renewing: bool = False
    new_due: PlausibleDate | None = Field(
        None, description="Renewal due date for an expired document"
    )


async def _load(
    session: Any, who: Access, request_id: str, *, lock: bool = False
) -> DocumentRequest:
    row = await get(session, DocumentRequest, request_id, lock=lock)
    who.require("branch_manager", row.branch_id)
    return row


@router.get("/document-requests", summary="Document review queue by branch and status")
async def list_requests(
    session: TenantDB,
    who: ManagerRead,
    branch_id: str | None = None,
    status: Annotated[str, Query(pattern="^(open|complete|cancelled)$")] = "open",
) -> list[dict[str, Any]]:
    stmt = select(DocumentRequest).where(DocumentRequest.status == status)
    scope = who.branches("branch_manager")
    if scope is not None:
        stmt = stmt.where(DocumentRequest.branch_id.in_(scope))
    if branch_id:
        stmt = stmt.where(DocumentRequest.branch_id == branch_id)
    rows = (await session.scalars(stmt.order_by(DocumentRequest.due_at))).all()
    return [documents.view(r, staff=True) for r in rows]


@router.patch(
    "/document-requests/{request_id}/items/{item_id}",
    summary="Accept a document or ask for it again with a reason",
)
async def review_item(
    request_id: str, item_id: str, body: ItemReviewIn, session: TenantDB, who: Manager
) -> dict[str, Any]:
    row = await _load(session, who, request_id, lock=True)
    await documents.review(
        session,
        row=row,
        item_id=item_id,
        action=body.action,
        note=body.note,
        expiry_date=body.expiry_date,
        renewing=body.renewing,
        new_due=body.new_due,
    )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action=f"document.{body.action}",
        target=row.id,
        details={"item_id": item_id},
    )
    return documents.view(row, staff=True)


@router.get(
    "/document-requests/{request_id}/items/{item_id}/view",
    summary="Signed 5-minute link, watermarked with the viewer and time; recorded in audit",
)
async def view_item(
    request_id: str,
    item_id: str,
    file_id: str,
    session: TenantDB,
    who: ManagerRead,
    platform: PlatformDep,
    download: bool = False,
) -> dict[str, Any]:
    row = await _load(session, who, request_id)
    if download and not who.is_admin:
        raise Problem(403, "forbidden", "Only admins download documents")
    url = await documents.file_link(platform, row, item_id, file_id)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="document.downloaded" if download else "document.viewed",
        target=row.id,
        details={"item_id": item_id, "file_id": file_id},
    )
    watermark = f"{who.principal.name or who.user_id} · {clock.now():%Y-%m-%d %H:%M}"
    return {
        "url": url,
        "expires_in": documents.VIEW_TTL_SECONDS,
        "watermark": watermark,
        "download": download,
    }


@router.post("/document-requests/{request_id}/remind", summary="Manual reminder (once per 24 h)")
async def remind(request_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    row = await _load(session, who, request_id, lock=True)
    await documents.remind(session, row, manual=True)
    return documents.view(row, staff=True)


@router.post("/document-requests/{request_id}/cancel", summary="Cancel the request")
async def cancel(request_id: str, session: TenantDB, who: Manager) -> dict[str, Any]:
    row = await _load(session, who, request_id, lock=True)
    row.status = "cancelled"
    row.version += 1
    return documents.view(row, staff=True)
