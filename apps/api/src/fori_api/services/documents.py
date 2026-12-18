"""Document requests (spec §3 "documents"): only after an ``offer`` or ``trial`` decision and only
from the requisition's declared list; uploaded on Fori's own page (never in a chat), virus-scanned
by Core ``files``, reviewed by a person, viewed through 5-minute signed links that are audited.
"""

from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.rules import DOCUMENT_TYPES
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Application
from fori_api.models.decisions import Decision, DocumentRequest
from fori_api.models.hiring import Requisition
from fori_api.models.org import Branch
from fori_api.models.work import Task
from fori_api.platform import Platform
from fori_api.services import messaging, scheduling, tokens
from fori_api.services.common import get

MAX_FILES = 5
VIEW_TTL_SECONDS = 300
ALLOWED_AFTER = ("trial", "offered", "hired")


async def allowed(session: AsyncSession, application: Application) -> bool:
    if application.status in ALLOWED_AFTER:
        return True
    decision = await session.scalar(
        select(Decision.id).where(
            Decision.application_id == application.id,
            Decision.type.in_(("offer", "trial")),
            Decision.undone_at.is_(None),
        )
    )
    return decision is not None


def _item(doc_type: str) -> dict[str, Any]:
    return {
        "item_id": new_id("itm"),
        "doc_type": doc_type,
        "files": [],
        "status": "requested",
        "expiry_date": None,
        "renewing": False,
        "review_note": None,
        "suggestion": None,
    }


async def request(
    session: AsyncSession,
    *,
    application: Application,
    doc_types: list[str],
    branch_id: str,
    user_id: str,
    due_days: int = 3,
) -> DocumentRequest:
    if not await allowed(session, application):
        raise Problem(
            409,
            "documents-not-allowed",
            "Documents cannot be requested now",
            "مدارک را فقط بعد از پیشنهاد کار یا روز آزمایشی می‌شود خواست.",
        )
    requisition = await get(session, Requisition, application.requisition_id)
    extra = sorted(set(doc_types) - set(requisition.required_documents))
    if extra or not doc_types:
        raise Problem(
            409,
            "documents-not-allowed",
            "Documents cannot be requested now",
            "فقط مدارکی را می‌شود خواست که در درخواست نیرو نوشته شده‌اند.",
            not_declared=extra,
        )
    row = await session.scalar(
        select(DocumentRequest)
        .where(DocumentRequest.application_id == application.id, DocumentRequest.status == "open")
        .with_for_update()
    )
    now = clock.now()
    if row is None:
        row = DocumentRequest(
            id=new_id("drq"),
            tenant_id=application.tenant_id,
            application_id=application.id,
            branch_id=branch_id,
            items=[_item(d) for d in dict.fromkeys(doc_types)],
            requested_by=user_id,
            due_at=now + timedelta(days=due_days),
        )
        session.add(row)
        await session.flush()
    else:
        have = {i["doc_type"] for i in row.items}
        row.items = [*row.items, *[_item(d) for d in doc_types if d not in have]]
        row.version += 1
    token = await tokens.issue(
        session, application, "documents", ref_id=row.id, expires_at=row.due_at + timedelta(days=7)
    )
    await _send(session, application, row, token, key=f"{row.id}:doc_request:{row.version}")
    return row


async def _send(
    session: AsyncSession, application: Application, row: DocumentRequest, token: str, *, key: str
) -> None:
    from fori_api.domain.display import day_month, local

    pending = [i for i in row.items if i["status"] in ("requested", "resend")]
    names = "، ".join(DOCUMENT_TYPES.get(i["doc_type"], i["doc_type"]) for i in pending)
    await messaging.queue(
        session,
        application=application,
        kind="doc_request",
        variables={
            "due": day_month(local(row.due_at).date()),
            "docs": names or "مدارک",
            "documents_url": scheduling.apply_url(f"/d/{token}"),
        },
        key=key,
        ref_id=row.id,
    )


def view(row: DocumentRequest, *, staff: bool) -> dict[str, Any]:
    return {
        "id": row.id,
        "application_id": row.application_id,
        "branch_id": row.branch_id,
        "status": row.status,
        "due_at": row.due_at,
        "reminders_sent": row.reminders_sent,
        "items": [
            {
                "item_id": i["item_id"],
                "doc_type": i["doc_type"],
                "label": DOCUMENT_TYPES.get(i["doc_type"], i["doc_type"]),
                "status": i["status"],
                "expiry_date": i.get("expiry_date"),
                "renewing": i.get("renewing", False),
                "review_note": i.get("review_note"),
                "suggestion": i.get("suggestion") if staff else None,
                "files": [
                    {
                        "file_id": f["file_id"] if staff else None,
                        "name": f["name"],
                        "size": f["size"],
                        "scan": f["scan"],
                    }
                    for f in i["files"]
                ],
            }
            for i in row.items
        ],
        "version": row.version,
    }


def _find_item(row: DocumentRequest, item_id: str) -> dict[str, Any]:
    for item in row.items:
        if item["item_id"] == item_id:
            return dict(item)
    raise Problem(404, "not-found", "Not found")


def _replace_item(row: DocumentRequest, item: dict[str, Any]) -> None:
    row.items = [item if i["item_id"] == item["item_id"] else i for i in row.items]
    row.version += 1


async def create_upload(
    session: AsyncSession,
    platform: Platform,
    *,
    row: DocumentRequest,
    item_id: str,
    filename: str,
    content_type: str,
    size: int,
) -> dict[str, Any]:
    if row.status != "open":
        raise Problem(409, "invalid-transition", "This request is closed")
    item = _find_item(row, item_id)
    if item["status"] not in ("requested", "resend", "uploaded", "ready_for_review"):
        raise Problem(409, "invalid-transition", "This document was already accepted")
    if len(item["files"]) >= MAX_FILES:
        raise Problem(422, "validation-error", "Invalid input", f"At most {MAX_FILES} files")
    upload = await platform.create_upload(
        filename=filename,
        content_type=content_type,
        size=size,
        purpose="fori_document",
        org_id=row.tenant_id,
    )
    item["files"] = [
        *item["files"],
        {"file_id": upload.file_id, "name": filename[:120], "size": size, "scan": "pending"},
    ]
    item["status"] = "uploaded"
    _replace_item(row, item)
    return {
        "file_id": upload.file_id,
        "upload_url": upload.upload_url,
        "expires_at": upload.expires_at,
    }


async def scanned(
    session: AsyncSession, platform: Platform, *, file_id: str, result: str
) -> DocumentRequest | None:
    """``core.file.scanned``: clean → ready for review (task + suggestion); infected → resend."""
    rows = (
        await session.scalars(
            select(DocumentRequest).where(
                DocumentRequest.status == "open",
                DocumentRequest.items.contains([{"files": [{"file_id": file_id}]}]),
            )
        )
    ).all()
    for row in rows:
        for item in row.items:
            if not any(f["file_id"] == file_id for f in item["files"]):
                continue
            item = dict(item)
            if result == "clean":
                item["files"] = [
                    {**f, "scan": "clean"} if f["file_id"] == file_id else f for f in item["files"]
                ]
                parsed = await platform.parse_document(
                    file_id=file_id, kind=item["doc_type"], org_id=row.tenant_id
                )
                item["suggestion"] = {
                    # Core says ``parsed`` when it found text. No text in a scan or photo does not
                    # prove that a person cannot read it, so that stays open.
                    "legible": True if parsed.get("status") == "parsed" else None,
                    "expiry_date": (parsed.get("fields") or {}).get("expiry_date"),
                }
                if all(f["scan"] == "clean" for f in item["files"]):
                    item["status"] = "ready_for_review"
                    await _review_task(session, row)
            else:
                item["files"] = [f for f in item["files"] if f["file_id"] != file_id]
                item["status"] = "resend"
                item["review_note"] = "فایل سالم نبود؛ لطفاً دوباره بفرستید."
                await platform.delete_file(file_id, org_id=row.tenant_id)
            _replace_item(row, item)
            return row
    return None


async def _review_task(session: AsyncSession, row: DocumentRequest) -> None:
    exists = await session.scalar(
        select(Task.id).where(
            Task.kind == "review_document", Task.ref == row.id, Task.status == "open"
        )
    )
    if exists:
        return
    managers = await messaging.branch_staff(session, row.branch_id, region=False)
    session.add(
        Task(
            id=new_id("tsk"),
            tenant_id=row.tenant_id,
            branch_id=row.branch_id,
            kind="review_document",
            ref=row.id,
            title="بررسی مدارک جدید متقاضی",
            assignee_id=managers[0] if managers else None,
            due_at=clock.now() + timedelta(days=1),
            data={"application_id": row.application_id},
        )
    )


async def review(
    session: AsyncSession,
    *,
    row: DocumentRequest,
    item_id: str,
    action: str,
    note: str | None,
    expiry_date: date | None,
    renewing: bool,
    new_due: date | None,
) -> DocumentRequest:
    """A person accepts a document or asks for it again (with a reason)."""
    item = _find_item(row, item_id)
    if action == "accept":
        if not item["files"] or any(f["scan"] != "clean" for f in item["files"]):
            raise Problem(409, "invalid-transition", "Nothing clean to accept yet")
        today = clock.now().date()
        if expiry_date is not None and expiry_date < today and not (renewing and new_due):
            raise Problem(
                422,
                "validation-error",
                "Expired document",
                "مدرکی که تاریخش گذشته پذیرفته نمی‌شود؛ "
                "مگر «در حال تمدید» باشد و تاریخ جدیدش را بنویسید.",
            )
        kept = new_due if renewing and new_due else expiry_date
        item.update(
            status="accepted",
            expiry_date=kept.isoformat() if kept else None,
            renewing=renewing,
            review_note=note,
        )
    else:
        if not note:
            raise Problem(422, "validation-error", "Invalid input", "A reason is required")
        item.update(status="resend", review_note=note)
    _replace_item(row, item)
    if all(i["status"] == "accepted" for i in row.items):
        row.status = "complete"
        for task in (
            await session.scalars(
                select(Task).where(
                    Task.ref == row.id, Task.kind == "review_document", Task.status == "open"
                )
            )
        ).all():
            task.status = "done"
            task.completed_at = clock.now()
    if action == "resend":
        application = await get(session, Application, row.application_id)
        token = await tokens.issue(
            session,
            application,
            "documents",
            ref_id=row.id,
            expires_at=row.due_at + timedelta(days=7),
        )
        await _send(session, application, row, token, key=f"{row.id}:resend:{row.version}")
    return row


async def remind(session: AsyncSession, row: DocumentRequest, *, manual: bool) -> None:
    now = clock.now()
    if row.status != "open":
        raise Problem(409, "invalid-transition", "This request is closed")
    if manual and row.last_reminded_at and now - row.last_reminded_at < timedelta(hours=24):
        raise Problem(409, "reminder-too-soon", "Manual reminder at most once per 24 hours")
    application = await get(session, Application, row.application_id)
    token = await tokens.issue(
        session, application, "documents", ref_id=row.id, expires_at=row.due_at + timedelta(days=7)
    )
    row.reminders_sent += 1
    row.last_reminded_at = now
    await _send(session, application, row, token, key=f"{row.id}:remind:{row.reminders_sent}")


async def file_link(platform: Platform, row: DocumentRequest, item_id: str, file_id: str) -> str:
    item = _find_item(row, item_id)
    if not any(f["file_id"] == file_id and f["scan"] == "clean" for f in item["files"]):
        raise Problem(404, "not-found", "Not found")
    return await platform.file_url(file_id, ttl_seconds=VIEW_TTL_SECONDS, org_id=row.tenant_id)


async def branch_name(session: AsyncSession, branch_id: str) -> str:
    branch = await session.get(Branch, branch_id)
    return branch.name if branch else ""
