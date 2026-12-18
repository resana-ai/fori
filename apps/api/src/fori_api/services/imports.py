"""People who answered an ad somewhere else (a job board, a messenger), brought into that ad's
queue in Fori: one person the recruiter saw on a page, or a board ad's applicants read by the
browser the company paired in Core.

The person has not answered Fori's questions or seen its notice, so the application waits in the
review queue with no eligibility verdict and nothing is sent to them. The same page never makes
two applications, and neither does the same person on the same ad. A board applicant is
remembered by a hashed key (the board's id for them, their page, or their mobile), never by the
address or number itself.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.access import Access
from fori_api.domain import statuses
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import DocumentRequest, Note
from fori_api.models.hiring import Opening, Publication, Requisition
from fori_api.models.work import FunnelEvent
from fori_api.services.apply import parse_phone
from fori_api.services.common import cipher, phone_keys
from fori_api.services.events import publish
from fori_api.services.lifecycle import set_status
from fori_common.persian import normalize_text

IMPORTED = "imported"
SOURCE = "src:"
MAX_APPLICANTS = 200
FILE_ID = re.compile(r"file_[0-9A-Za-z]{10,40}")
RESUME_TYPES = frozenset(
    {
        "application/pdf",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "image/jpeg",
        "image/png",
    }
)


def source_label(url: str) -> str:
    """The page an applicant was read from, as a label; the address itself is not kept."""
    return f"{SOURCE}{hashlib.sha256(url.strip().encode()).hexdigest()[:24]}"


def board_label(board: str, item: dict[str, Any]) -> str | None:
    """A board applicant's key: the board's own id for them, else their page or résumé link,
    else their mobile; ``None`` when the board showed none of these."""
    external = str(item.get("external_id") or "").strip()[:120]
    page = next(
        (
            str(item[k]).split("#", 1)[0].strip()
            for k in ("profile_url", "resume_url")
            if str(item.get(k) or "").startswith(("https://", "http://"))
        ),
        "",
    )
    if external:
        return f"{SOURCE}{hashlib.sha256(f'{board}|id:{external}'.encode()).hexdigest()[:24]}"
    if page:
        return source_label(page)
    try:
        e164 = parse_phone(str(item.get("phone") or ""))
    except Problem:
        return None
    return f"{SOURCE}{hashlib.sha256(f'{board}|phone:{e164}'.encode()).hexdigest()[:24]}"


@dataclass(slots=True)
class Batch:
    created: int = 0
    updated: int = 0
    skipped: int = 0
    application_ids: list[str] = field(default_factory=list)
    problems: list[dict[str, Any]] = field(default_factory=list)


async def _publication(
    session: AsyncSession, opening: Opening, provider: str
) -> Publication | None:
    """The ad on that board, so the application counts for the channel that brought it."""
    rows = (
        await session.scalars(select(Publication).where(Publication.opening_id == opening.id))
    ).all()
    named = [p for p in rows if p.channel == f"board:{provider}"]
    return next(iter(named or [p for p in rows if p.mode == "guided_manual"]), None)


async def _seen(session: AsyncSession, requisition: Requisition, label: str) -> Application | None:
    found: Application | None = await session.scalar(
        select(Application).where(
            Application.requisition_id == requisition.id, Application.labels.contains([label])
        )
    )
    return found


async def _place(
    session: AsyncSession,
    *,
    opening: Opening,
    requisition: Requisition,
    publication: Publication | None,
    provider: str,
    name: str,
    e164: str,
    label: str,
    applied_at: datetime | None = None,
) -> tuple[Application, bool]:
    """The person's application on this ad: found by the label, or by the same mobile on the
    same ad, or created in the review queue."""
    seen = await _seen(session, requisition, label)
    if seen is not None:
        return seen, False
    phone_hash, phone_lookup = phone_keys(opening.tenant_id, e164)
    applicant = await session.scalar(
        select(Applicant).where(Applicant.phone_hash == phone_hash).with_for_update()
    )
    if applicant is None:
        applicant = Applicant(
            id=new_id("apc"),
            tenant_id=opening.tenant_id,
            phone_hash=phone_hash,
            phone_lookup=phone_lookup,
            phone_enc=cipher().encrypt(opening.tenant_id, e164),
            name=name,
            legal_age_band="adult",
        )
        session.add(applicant)
        await session.flush()
    existing = await session.scalar(
        select(Application).where(
            Application.applicant_id == applicant.id,
            Application.requisition_id == requisition.id,
            Application.status.not_in(tuple(statuses.FINAL_APPLICATION)),
        )
    )
    if existing is not None:
        existing.labels = [*existing.labels, label]
        return existing, False
    now = clock.now()
    application = Application(
        id=new_id("app"),
        tenant_id=opening.tenant_id,
        applicant_id=applicant.id,
        requisition_id=requisition.id,
        branch_prefs=[opening.branch_id],
        shift_availability=[],
        answers={},
        source_channel="board",
        publication_id=publication.id if publication else None,
        tracking_code=publication.tracking_code if publication else None,
        status="submitted",
        applied_at=applied_at if applied_at and applied_at <= now else now,
        notice_version="",
        needs_human_check=True,
        labels=[IMPORTED, f"from:{provider}"[:40], label],
    )
    session.add(application)
    await session.flush()
    await set_status(session, application, "needs_review")
    if publication is not None:
        await session.execute(
            update(Publication)
            .where(Publication.id == publication.id)
            .values(applies=Publication.applies + 1)
        )
    session.add(
        FunnelEvent(
            tenant_id=opening.tenant_id,
            kind="applied",
            requisition_id=requisition.id,
            opening_id=opening.id,
            branch_id=opening.branch_id,
            publication_id=publication.id if publication else None,
            channel="board",
        )
    )
    publish(
        session,
        "fori.application.received",
        tenant_id=opening.tenant_id,
        application_id=application.id,
        requisition_id=requisition.id,
        branch_ids=[opening.branch_id],
        source={"channel": "board", "publication_id": application.publication_id},
        eligibility="needs_review",
        resana_application_id=None,
        referral_ref=None,
    )
    return application, True


async def import_applicant(
    session: AsyncSession,
    who: Access,
    *,
    opening_id: str,
    name: str,
    phone: str,
    note: str | None,
    provider: str,
    url: str,
    author: str,
) -> tuple[Application, bool]:
    opening = await session.get(Opening, opening_id)
    if opening is None:
        raise Problem(404, "not-found", "Not found")
    who.require("shift_lead", opening.branch_id)
    requisition = await session.get(Requisition, opening.requisition_id)
    if requisition is None or requisition.status != "open" or opening.status != "open":
        raise Problem(410, "opening-closed", "This opening is closed")
    label = source_label(url)
    seen = await _seen(session, requisition, label)
    if seen is not None:
        return seen, False
    clean = normalize_text(name)[:120]
    if len(clean) < 2:
        raise Problem(422, "validation-error", "Invalid input", "name")
    application, created = await _place(
        session,
        opening=opening,
        requisition=requisition,
        publication=await _publication(session, opening, provider),
        provider=provider,
        name=clean,
        e164=parse_phone(phone),
        label=label,
    )
    if created and note and note.strip():
        session.add(
            Note(
                id=new_id("nte"),
                tenant_id=opening.tenant_id,
                application_id=application.id,
                author_id=author,
                body=note.strip()[:2000],
            )
        )
    return application, created


def _when(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None


def _resume(
    session: AsyncSession, application: Application, branch_id: str, item: dict[str, Any]
) -> None:
    """A résumé the browser uploaded to Core for this company: kept as the application's
    document, scanned like any other and erased with the person."""
    file_id = str(item.get("resume_file_id") or "")
    if not FILE_ID.fullmatch(file_id):
        return
    kind = str(item.get("resume_type") or "application/pdf")
    session.add(
        DocumentRequest(
            id=new_id("drq"),
            tenant_id=application.tenant_id,
            application_id=application.id,
            branch_id=branch_id,
            items=[
                {
                    "item_id": new_id("itm"),
                    "doc_type": "resume",
                    "files": [
                        {
                            "file_id": file_id,
                            "name": str(item.get("resume_name") or "resume")[:120],
                            "size": None,
                            "scan": "pending",
                            "content_type": kind if kind in RESUME_TYPES else "application/pdf",
                        }
                    ],
                    "status": "uploaded",
                    "expiry_date": None,
                    "renewing": False,
                    "review_note": None,
                    "suggestion": None,
                }
            ],
            requested_by="companion",
            due_at=clock.now(),
        )
    )


async def import_board_applicants(
    session: AsyncSession, *, publication: Publication, applicants: list[dict[str, Any]]
) -> Batch:
    """A board ad's applicants as the paired browser read them. Reading the same list again
    adds nobody twice; people without an Iranian mobile are skipped, since Fori reaches
    applicants by phone."""
    batch = Batch()
    opening = await session.get(Opening, publication.opening_id)
    requisition = await session.get(Requisition, opening.requisition_id) if opening else None
    if opening is None or requisition is None:
        return batch
    board = publication.channel.split(":", 1)[-1]
    seen: set[str] = set()
    for index, item in enumerate(applicants[:MAX_APPLICANTS]):
        name = normalize_text(str(item.get("name") or ""))[:120]
        label = board_label(board, item)
        if len(name) < 2 or label is None:
            batch.skipped += 1
            batch.problems.append({"index": index, "detail": "no name, link or mobile"})
            continue
        if label in seen:
            batch.skipped += 1
            continue
        seen.add(label)
        known = await _seen(session, requisition, label)
        if known is not None:
            batch.updated += 1
            continue
        try:
            e164 = parse_phone(str(item.get("phone") or ""))
        except Problem:
            batch.skipped += 1
            batch.problems.append({"index": index, "detail": "no Iranian mobile number"})
            continue
        application, created = await _place(
            session,
            opening=opening,
            requisition=requisition,
            publication=publication,
            provider=board,
            name=name,
            e164=e164,
            label=label,
            applied_at=_when(item.get("applied_at")),
        )
        if created:
            _resume(session, application, opening.branch_id, item)
            batch.created += 1
            batch.application_ids.append(application.id)
        else:
            batch.updated += 1
    return batch
