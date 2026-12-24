from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resana_core import audit, outbox
from resana_core.errors import ProblemError, conflict, forbidden, invalid, not_found
from resana_core.kit.ids import new_id
from resana_core.kit.text import normalize_fa, search_key
from resana_core.models import Grant, MarketApplication, MarketJob, Org, Product, StoredFile, User
from resana_core.services import consent

FIELDS = (
    "title",
    "title_en",
    "description_fa",
    "description_en",
    "city",
    "remote_type",
    "employment_type",
    "seniority",
    "apply_url",
)
OPEN = ("published",)
ALIASES = {"description": "description_en", "careers_url": "apply_url"}
STATUS_ORDER = (
    "submitted",
    "viewed",
    "in_review",
    "interview",
    "offer",
    "hired",
    "rejected",
    "withdrawn",
)


def _search_text(job: MarketJob, org: Org) -> str:
    parts = [
        job.title,
        job.title_en,
        job.city,
        org.name,
        org.name_en,
        " ".join(job.skills),
        (job.description_en or "")[:2000],
        job.description_fa[:2000],
    ]
    return search_key(" ".join(p for p in parts if p))


def _edits(body: dict[str, Any]) -> list[str]:
    """The fields of a job ``body`` that would change it (``_apply_fields`` reads the same)."""
    edits = [k for k, v in body.items() if v is not None and ALIASES.get(k, k) in FIELDS]
    edits += [k for k in ("salary",) if isinstance(body.get(k), dict)]
    edits += [k for k in ("skills", "questions") if isinstance(body.get(k), list)]
    return edits


def _not_open(job: MarketJob) -> ProblemError:
    return ProblemError(
        409, "job_not_open", "this job is not accepting applications", job_status=job.status
    )


def _org_closed() -> ProblemError:
    return ProblemError(
        409,
        "org_closed",
        "the organization is closed: its jobs can only be closed (PATCH status=closed)",
    )


async def _emit_closed(session: AsyncSession, job: MarketJob, reason: str) -> None:
    await outbox.emit(
        session,
        "core.job.closed",
        key=job.id,
        org_id=job.org_id,
        data={
            "job_id": job.id,
            "external_id": job.external_id,
            "product": job.product,
            "reason": reason,
        },
    )


def _apply_fields(job: MarketJob, body: dict[str, Any]) -> None:
    for key, value in body.items():
        target = ALIASES.get(key, key)
        if target in FIELDS and value is not None:
            setattr(
                job,
                target,
                str(value).strip() or None
                if target not in ("title", "description_fa")
                else str(value).strip(),
            )
    salary = body.get("salary")
    if isinstance(salary, dict):
        job.salary_min = int(salary["min"]) if salary.get("min") else None
        job.salary_max = int(salary["max"]) if salary.get("max") else None
        job.salary_visible = bool(salary.get("visible"))
    if isinstance(body.get("skills"), list):
        job.skills = [str(s)[:60] for s in body["skills"]][:30]
    if isinstance(body.get("questions"), list):
        job.questions = [q for q in body["questions"] if isinstance(q, dict)][:10]


def job_url(public_url: str, job_id: str) -> str:
    """The job's public page on Resana's job board."""
    return f"{public_url.rstrip('/')}/jobs/{job_id}"


async def upsert_job(
    session: AsyncSession, *, org_id: str, product: str, body: dict[str, Any], public_url: str
) -> MarketJob:
    external_id = str(body.get("external_id") or "")
    if not external_id:
        raise invalid("external_id is required")
    org = await session.get(Org, org_id)
    if org is None:
        raise not_found("organization")
    if org.deleted_at is not None:
        raise _org_closed()
    if org.verified_at is None:
        raise ProblemError(
            403, "company_not_verified", "only verified companies can publish on Resana"
        )
    job = await session.scalar(
        select(MarketJob).where(MarketJob.product == product, MarketJob.external_id == external_id)
    )
    if job is not None and job.org_id != org_id:
        # the product's id names a job of another org: never move or rewrite it from here
        raise not_found("job")
    now = datetime.now(UTC)
    created = job is None
    if job is None:
        job = MarketJob(
            id=new_id("mjob"),
            org_id=org_id,
            product=product,
            external_id=external_id,
            title="",
            description_fa="",
            skills=[],
            questions=[],
        )
        session.add(job)
    elif job.org_id != org_id:
        raise forbidden("this job belongs to another organization")
    _apply_fields(job, body)
    described = max(len(job.description_fa.strip()), len((job.description_en or "").strip()))
    if len(job.title.strip()) < 3 or described < 30:
        raise invalid("title and a description of at least 30 characters are required")
    target = str(body.get("status") or "published")
    if target not in ("published", "paused", "closed"):
        raise invalid("unknown status", field="status")
    was_open = job.status in OPEN and not created
    job.status = target
    if target == "published" and job.published_at is None:
        job.published_at = now
    job.search_text = _search_text(job, org)
    await session.flush()
    if target == "published" and not was_open:
        await outbox.emit(
            session,
            "core.job.published",
            key=job.id,
            org_id=org_id,
            data={
                "job_id": job.id,
                "product": product,
                "external_id": external_id,
                "url": job_url(public_url, job.id),
            },
        )
    elif not created:
        await outbox.emit(
            session,
            "core.job.updated",
            key=job.id,
            org_id=org_id,
            data={
                "job_id": job.id,
                "external_id": external_id,
                "product": product,
                "status": job.status,
                "url": job_url(public_url, job.id),
            },
        )
    return job


async def patch_job(
    session: AsyncSession, *, org_id: str, job_id: str, body: dict[str, Any]
) -> MarketJob:
    job = await session.get(MarketJob, job_id)
    if job is None or job.org_id != org_id:
        raise not_found("job")
    org = await session.get(Org, org_id)
    status = body.get("status")
    closing = status in (None, "closed") and not _edits(body)
    if org is not None and org.deleted_at is not None and not closing:
        # a closed org's jobs can still be withdrawn, never published or edited
        raise _org_closed()
    _apply_fields(job, body)
    if status is not None:
        if status not in ("published", "paused", "closed"):
            raise invalid("unknown status", field="status")
        if job.status == "closed" and status != "closed":
            raise conflict("a closed job cannot be reopened; publish it again")
        previous = job.status
        job.status = str(status)
        if status == "closed" and previous != "closed":
            job.closed_at = datetime.now(UTC)
            await _emit_closed(session, job, "product")
    if org is not None:
        job.search_text = _search_text(job, org)
    return job


async def close_org_jobs(session: AsyncSession, *, org_id: str) -> int:
    """The org is closing: every job of it still published or paused closes, each with its
    ``core.job.closed`` (reason ``org_closed``), in the caller's transaction."""
    jobs = (
        await session.scalars(
            select(MarketJob)
            .where(MarketJob.org_id == org_id, MarketJob.status != "closed")
            .order_by(MarketJob.created_at)
            .with_for_update()
        )
    ).all()
    now = datetime.now(UTC)
    for job in jobs:
        job.status = "closed"
        job.closed_at = now
        await _emit_closed(session, job, "org_closed")
    return len(jobs)


async def backfill_closed_org_jobs(sessionmaker: async_sessionmaker[AsyncSession]) -> int:
    """Close the jobs an org left open when it closed before ``close_org`` closed them too: each
    gets ``core.job.closed`` (reason ``org_closed``) and the org's audit trail the count. One
    transaction per org; a second run finds nothing to do. Returns the jobs closed."""
    async with sessionmaker() as session:
        org_ids = (
            await session.scalars(
                select(Org.id)
                .join(MarketJob, MarketJob.org_id == Org.id)
                .where(Org.deleted_at.is_not(None), MarketJob.status != "closed")
                .distinct()
            )
        ).all()
    closed = 0
    for org_id in org_ids:
        async with sessionmaker() as session, session.begin():
            count = await close_org_jobs(session, org_id=org_id)
            if count:
                await audit.record(
                    session,
                    org_id=org_id,
                    product="core",
                    actor={"type": "system", "id": "backfill"},
                    action="jobs.closed",
                    meta={"jobs_closed": count, "reason": "org_closed"},
                )
            closed += count
    return closed


async def search(
    session: AsyncSession,
    *,
    q: str | None,
    city: str | None,
    remote: str | None,
    page: int,
    per_page: int = 20,
) -> tuple[list[tuple[MarketJob, Org]], int]:
    # a closed org's jobs stay off the board even if one was left open (closed before this
    # release closed its jobs with it)
    query = (
        select(MarketJob, Org)
        .join(Org, Org.id == MarketJob.org_id)
        .where(MarketJob.status.in_(OPEN), Org.deleted_at.is_(None))
    )
    if q:
        terms = [t for t in search_key(q).split() if t]
        for term in terms[:6]:
            query = query.where(MarketJob.search_text.contains(term))
    if city:
        query = query.where(
            or_(MarketJob.city == city, func.lower(MarketJob.city) == normalize_fa(city).lower())
        )
    if remote in ("remote", "hybrid", "onsite"):
        query = query.where(MarketJob.remote_type == remote)
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await session.execute(
            query.order_by(MarketJob.published_at.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
    ).all()
    return [(job, org) for job, org in rows], int(total)


async def cities(session: AsyncSession) -> list[str]:
    rows = await session.scalars(
        select(MarketJob.city)
        .join(Org, Org.id == MarketJob.org_id)
        .where(MarketJob.status.in_(OPEN), MarketJob.city.is_not(None), Org.deleted_at.is_(None))
        .distinct()
        .limit(50)
    )
    return sorted(c for c in rows.all() if c)


async def apply(
    session: AsyncSession,
    *,
    job: MarketJob,
    user: User,
    file: StoredFile | None,
    cover_letter: str | None,
    answers: list[dict[str, Any]],
    phone: str | None,
) -> MarketApplication:
    if job.status not in OPEN:
        raise _not_open(job)
    existing = await session.scalar(
        select(MarketApplication).where(
            MarketApplication.job_id == job.id, MarketApplication.user_id == user.id
        )
    )
    if existing is not None and existing.status != "withdrawn":
        raise conflict("you have already applied to this job", application_id=existing.id)
    if file is not None and (file.owner_user_id != user.id or file.uploaded_at is None):
        raise forbidden("use a résumé you uploaded")
    grant = await consent.create_grant(
        session,
        org_id=job.org_id,
        product=job.product,
        purpose="application",
        resource=job.id,
        user_id=user.id,
        scope=["profile.basic", "contact", "resume"],
    )
    now = datetime.now(UTC)
    applicant = {
        "name": user.name,
        "emails": [user.email],
        "phones": [p for p in (phone or user.phone,) if p],
        "locale": user.locale,
    }
    if existing is not None:
        await session.delete(existing)
        await session.flush()
    application = MarketApplication(
        id=new_id("mapp"),
        job_id=job.id,
        org_id=job.org_id,
        user_id=user.id,
        grant_id=grant.id,
        applicant=applicant,
        file_id=file.id if file else None,
        cover_letter=(cover_letter or "").strip()[:5000] or None,
        answers=answers,
        status="submitted",
        timeline=[{"status": "submitted", "at": now.isoformat()}],
    )
    session.add(application)
    await session.flush()
    await outbox.emit(
        session,
        "core.application.created",
        key=application.id,
        org_id=job.org_id,
        data={
            "application_id": application.id,
            "job_id": job.id,
            "external_job_id": job.external_id,
            "product": job.product,
            "grant_id": grant.id,
        },
    )
    return application


async def refer(
    session: AsyncSession,
    *,
    job: MarketJob,
    user: User,
    grant: Grant,
    source: str,
    note: str | None = None,
) -> MarketApplication:
    """An application another product hands over under the candidate's grant (Moaref). Only an
    open (published) job takes one: a closed or paused job answers 409 ``job_not_open``."""
    if job.status not in OPEN:
        raise _not_open(job)
    existing = await session.scalar(
        select(MarketApplication).where(
            MarketApplication.job_id == job.id,
            MarketApplication.user_id == user.id,
            MarketApplication.status != "withdrawn",
        )
    )
    if existing is not None:
        return existing
    now = datetime.now(UTC)
    application = MarketApplication(
        id=new_id("mapp"),
        job_id=job.id,
        org_id=job.org_id,
        user_id=user.id,
        grant_id=grant.id,
        applicant={
            "name": user.name,
            "emails": [user.email],
            "phones": [user.phone] if user.phone and user.phone_verified_at else [],
            "locale": user.locale,
        },
        file_id=user.default_resume_file_id,
        cover_letter=(note or "").strip()[:2000] or None,
        answers=[],
        status="submitted",
        timeline=[{"status": "submitted", "at": now.isoformat(), "source": source}],
        source=source,
    )
    session.add(application)
    await session.flush()
    await outbox.emit(
        session,
        "core.application.created",
        key=application.id,
        org_id=job.org_id,
        data={
            "application_id": application.id,
            "job_id": job.id,
            "external_job_id": job.external_id,
            "product": job.product,
            "grant_id": grant.id,
            "source": source,
        },
    )
    return application


async def withdraw(session: AsyncSession, *, application: MarketApplication, user: User) -> None:
    if application.user_id != user.id:
        raise forbidden()
    if application.status in ("withdrawn", "hired", "rejected"):
        raise conflict("this application can no longer be withdrawn")
    now = datetime.now(UTC)
    job = await session.get(MarketJob, application.job_id)
    application.status = "withdrawn"
    application.withdrawn_at = now
    application.timeline = [*application.timeline, {"status": "withdrawn", "at": now.isoformat()}]
    await outbox.emit(
        session,
        "core.application.withdrawn",
        key=application.id,
        org_id=application.org_id,
        data={"application_id": application.id, "product": job.product if job else None},
    )


async def sync_status(
    session: AsyncSession,
    *,
    product: str,
    application_id: str,
    product_status: str,
    product_ref: str | None,
) -> bool:
    application = await session.get(MarketApplication, application_id)
    if application is None:
        return False
    manifest = await session.get(Product, product)
    mapping = manifest.status_map if manifest else {}
    status = mapping.get(product_status, product_status)
    if status not in STATUS_ORDER:
        return False
    if product_ref:
        application.product_ref = product_ref
    if application.status in ("withdrawn",) or application.status == status:
        return False
    application.status = status
    application.timeline = [
        *application.timeline,
        {"status": status, "at": datetime.now(UTC).isoformat()},
    ]
    await outbox.emit(
        session,
        "core.application.status_changed",
        key=application.id,
        org_id=application.org_id,
        data={"application_id": application.id, "status": status, "product": product},
    )
    return True


async def product_view(
    session: AsyncSession, *, application_id: str, org_id: str | None, grant_id: str | None
) -> dict[str, Any]:
    application = await session.get(MarketApplication, application_id)
    if application is None or (org_id and application.org_id != org_id):
        raise not_found("application")
    grant = await consent.check(session, application.grant_id)
    if grant is None:
        raise ProblemError(403, "grant_revoked", "the applicant revoked access to this application")
    if grant_id and grant_id != application.grant_id:
        raise ProblemError(403, "grant_mismatch", "the grant does not cover this application")
    file = await session.get(StoredFile, application.file_id) if application.file_id else None
    job = await session.get(MarketJob, application.job_id)
    return {
        "id": application.id,
        "job_id": application.job_id,
        "external_job_id": job.external_id if job else None,
        "org_id": application.org_id,
        "user_id": application.user_id,
        "grant_id": application.grant_id,
        "applicant": application.applicant,
        "file_id": application.file_id,
        "file_name": file.name if file else None,
        "content_type": file.content_type if file else None,
        "cover_letter": application.cover_letter,
        "answers": application.answers,
        "status": application.status,
        "created_at": application.created_at.isoformat() if application.created_at else None,
    }
