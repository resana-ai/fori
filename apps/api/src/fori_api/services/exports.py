"""CSV/XLSX exports (spec §3 "exports"): Latin digits, Jalali and Gregorian dates; personal data
only for ``admin``, watermarked and audited; files in Core ``files`` for 7 days, links for 5 min.
Built asynchronously by ``fori-scheduler`` (the ``fori-int.exports`` work queue is the table).
"""

import csv
import io
from collections.abc import AsyncIterator, Callable
from datetime import date, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.db import SessionMaker, system_session, tenant_session
from fori_api.domain.display import TEHRAN
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import Offer
from fori_api.models.hiring import Requisition
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, Slot
from fori_api.models.work import ExportJob
from fori_api.platform import Platform
from fori_api.services import analytics, installs
from fori_api.services.common import cipher
from fori_common.jalali import to_jalali

log = structlog.get_logger()

MAX_ROWS = 200_000
PII_KINDS = {"applications", "hires"}
KINDS = ("applications", "hires", "attendance", "funnel")


def jalali(value: date | datetime | None) -> str:
    if value is None:
        return ""
    day = value.astimezone(TEHRAN).date() if isinstance(value, datetime) else value
    j = to_jalali(day)
    return f"{j.year}/{j.month:02d}/{j.day:02d}"


def gregorian(value: date | datetime | None) -> str:
    if value is None:
        return ""
    return (value.astimezone(TEHRAN).date() if isinstance(value, datetime) else value).isoformat()


async def _applications(session: AsyncSession, filters: dict[str, Any]) -> AsyncIterator[list[Any]]:
    yield [
        "application_id",
        "name",
        "phone",
        "requisition",
        "branch",
        "status",
        "source",
        "applied_jalali",
        "applied_gregorian",
    ]
    stmt = (
        select(Application, Applicant, Requisition)
        .join(Applicant, Applicant.id == Application.applicant_id)
        .join(Requisition, Requisition.id == Application.requisition_id)
    )
    if filters.get("requisition_id"):
        stmt = stmt.where(Application.requisition_id == filters["requisition_id"])
    branches = {b.id: b.name for b in (await session.scalars(select(Branch))).all()}
    for app, person, requisition in (await session.execute(stmt.limit(MAX_ROWS))).all():
        phone = cipher().decrypt(person.tenant_id, person.phone_enc) if person.phone_enc else ""
        yield [
            app.id,
            person.name,
            phone,
            requisition.title,
            branches.get((app.branch_prefs or [""])[0], ""),
            app.status,
            app.source_channel,
            jalali(app.applied_at),
            gregorian(app.applied_at),
        ]


async def _hires(session: AsyncSession, filters: dict[str, Any]) -> AsyncIterator[list[Any]]:
    yield [
        "application_id",
        "name",
        "phone",
        "branch",
        "role",
        "start_jalali",
        "start_gregorian",
        "start_status",
    ]
    branches = {b.id: b.name for b in (await session.scalars(select(Branch))).all()}
    stmt = (
        select(Offer, Applicant)
        .join(Application, Application.id == Offer.application_id)
        .join(Applicant, Applicant.id == Application.applicant_id)
        .where(Offer.status == "accepted")
    )
    for offer, person in (await session.execute(stmt.limit(MAX_ROWS))).all():
        phone = cipher().decrypt(person.tenant_id, person.phone_enc) if person.phone_enc else ""
        yield [
            offer.application_id,
            person.name,
            phone,
            branches.get(offer.branch_id, ""),
            offer.role_title,
            jalali(offer.start_date),
            gregorian(offer.start_date),
            offer.start_status,
        ]


async def _attendance(session: AsyncSession, filters: dict[str, Any]) -> AsyncIterator[list[Any]]:
    yield ["branch", "slot_jalali", "slot_gregorian", "kind", "booked", "attended", "no_show"]
    branches = {b.id: b.name for b in (await session.scalars(select(Branch))).all()}
    slots = (
        await session.scalars(select(Slot).where(Slot.starts_at < clock.now()).limit(MAX_ROWS))
    ).all()
    counts: dict[str, dict[str, int]] = {}
    for slot_id, status in (await session.execute(select(Booking.slot_id, Booking.status))).all():
        entry = counts.setdefault(slot_id, {})
        entry[status] = entry.get(status, 0) + 1
    for slot in slots:
        c = counts.get(slot.id, {})
        yield [
            branches.get(slot.branch_id, ""),
            jalali(slot.starts_at),
            slot.starts_at.isoformat(),
            slot.kind,
            sum(c.get(s, 0) for s in ("booked", "confirmed", "attended", "no_show")),
            c.get("attended", 0),
            c.get("no_show", 0),
        ]


async def _funnel(session: AsyncSession, filters: dict[str, Any]) -> AsyncIterator[list[Any]]:
    scope = analytics.Scope.build(
        branch_ids=None,
        requisition_id=filters.get("requisition_id"),
        from_date=date.fromisoformat(filters["from"]) if filters.get("from") else None,
        to_date=date.fromisoformat(filters["to"]) if filters.get("to") else None,
    )
    report = await analytics.ANALYTICS.funnel(session, scope, "none")
    yield ["stage", "count"]
    for stage, value in report["stages"].items():
        yield [stage, value]


BUILDERS: dict[str, Callable[[AsyncSession, dict[str, Any]], AsyncIterator[list[Any]]]] = {
    "applications": _applications,
    "hires": _hires,
    "attendance": _attendance,
    "funnel": _funnel,
}


async def build(session: AsyncSession, platform: Platform, job: ExportJob) -> None:
    rows: list[list[Any]] = [row async for row in BUILDERS[job.kind](session, job.filters)]
    if job.contains_pii:
        stamp = (
            f"محرمانه، خروجی‌گیرنده: {job.requested_by}، "
            f"{clock.now().astimezone(TEHRAN):%Y-%m-%d %H:%M}"
        )
        rows.insert(0, [stamp])
    if job.format == "xlsx":
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        for row in rows:
            sheet.append(row)
        buffer = io.BytesIO()
        book.save(buffer)
        data = buffer.getvalue()
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        text = io.StringIO()
        csv.writer(text).writerows(rows)
        data = ("﻿" + text.getvalue()).encode()
        content_type = "text/csv"
    job.file_id = await platform.store_file(
        filename=f"fori-{job.kind}-{job.id}.{job.format}",
        content_type=content_type,
        data=data,
        purpose="fori_export",
        org_id=job.tenant_id,
    )
    job.row_count = max(0, len(rows) - 1 - int(job.contains_pii))
    job.status = "ready"
    job.expires_at = clock.now() + timedelta(days=7)


async def process_queued(sessionmaker: SessionMaker, platform: Platform) -> int:
    async with system_session(sessionmaker) as session:
        queued = (
            await session.execute(
                select(ExportJob.id, ExportJob.tenant_id)
                .where(ExportJob.status == "queued", installs.serving(ExportJob.tenant_id))
                .limit(20)
            )
        ).all()
    built = 0
    for job_id, tenant_id in queued:
        async with tenant_session(sessionmaker, tenant_id) as session:
            job = await session.scalar(
                select(ExportJob)
                .where(ExportJob.id == job_id, ExportJob.status == "queued")
                .with_for_update(skip_locked=True)
            )
            if job is None:
                continue
            try:
                await build(session, platform, job)
                built += 1
            except Exception as exc:  # recorded on the job; the person sees "failed"
                job.status = "failed"
                job.error = type(exc).__name__
                log.exception("export_failed", export_id=job.id)
    return built
