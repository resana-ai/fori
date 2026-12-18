"""One-purpose candidate tokens behind SMS links (/me, /c, /w, /d, /o, /r) and device proofs.

A token is 16 base62 characters (≈ 95 bits); only its SHA-256 is stored, bound to one application,
one purpose and an expiry (spec §4 fori-apply). ``portal`` tokens (30 days) act for the whole
application; the others act only for their ``ref_id`` (a booking, waitlist entry, document request
or offer). ``device`` tokens prove that this browser passed an SMS code for the application, which
documents and offers ask for on a new device because an SMS may have been forwarded.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.tokens import hash_token, new_token
from fori_api.errors import Problem
from fori_api.models.candidates import Applicant, Application, CandidateToken
from fori_api.services.common import bind_tenant, find_across_tenants

TTL: dict[str, timedelta] = {
    "portal": timedelta(days=30),
    "confirm": timedelta(days=30),
    "waitlist": timedelta(minutes=120),
    "documents": timedelta(days=14),
    "offer": timedelta(days=10),
    "device": timedelta(days=30),
    "move": timedelta(days=2),
    "hold": timedelta(hours=1),
    "replace": timedelta(days=4),
}


async def issue(
    session: AsyncSession,
    application: Application,
    purpose: str,
    *,
    ref_id: str | None = None,
    expires_at: datetime | None = None,
) -> str:
    token = new_token()
    session.add(
        CandidateToken(
            token_hash=hash_token(token),
            tenant_id=application.tenant_id,
            application_id=application.id,
            purpose=purpose,
            ref_id=ref_id,
            expires_at=expires_at or clock.now() + TTL[purpose],
        )
    )
    return token


class Resolved:
    def __init__(
        self, token: CandidateToken, application: Application, applicant: Applicant
    ) -> None:
        self.token = token
        self.application = application
        self.applicant = applicant

    @property
    def tenant_id(self) -> str:
        return self.application.tenant_id

    @property
    def ref_id(self) -> str | None:
        return self.token.ref_id


async def resolve(
    session: AsyncSession, token: str, purposes: Iterable[str], *, lock: bool = False
) -> Resolved:
    """Find the token in any organisation, bind that organisation and load its application."""
    wanted = set(purposes)
    row = await find_across_tenants(
        session, select(CandidateToken).where(CandidateToken.token_hash == hash_token(token))
    )
    if row is None or row.purpose not in wanted or row.expires_at <= clock.now():
        raise Problem(404, "token-invalid", "Invalid or expired link")
    await bind_tenant(session, row.tenant_id)
    application = await session.get(
        Application, row.application_id, with_for_update=lock, populate_existing=lock
    )
    if application is None:
        raise Problem(404, "token-invalid", "Invalid or expired link")
    applicant = await session.get(Applicant, application.applicant_id)
    if applicant is None or applicant.anonymized_at is not None:
        raise Problem(404, "token-invalid", "Invalid or expired link")
    return Resolved(row, application, applicant)


async def device_verified(
    session: AsyncSession, application: Application, device: str | None
) -> bool:
    if not device:
        return False
    row = await session.get(CandidateToken, hash_token(device))
    return (
        row is not None
        and row.purpose == "device"
        and row.expires_at > clock.now()
        and row.application_id in await _applicant_applications(session, application)
    )


async def _applicant_applications(session: AsyncSession, application: Application) -> set[str]:
    rows = await session.scalars(
        select(Application.id).where(Application.applicant_id == application.applicant_id)
    )
    return set(rows.all())


async def revoke_all(session: AsyncSession, application_ids: Iterable[str]) -> None:
    await session.execute(
        delete(CandidateToken).where(CandidateToken.application_id.in_(list(application_ids)))
    )
