"""Hand an applicant over to Kadr for an HQ role (README "Part of the Resana hire stack").

Use Kadr's jobs and transfers endpoints (contracts/kadr/transfers.openapi.yaml) with a
token Core issued to Fori for Kadr's API (client credentials with ``audience=kadr``: ``aud`` kadr,
``azp`` fori-api, five minutes; Kadr's manifest accepts ``kadr.transfers:write`` from Fori),
an ``Idempotency-Key`` and ``X-Resana-Org``. Only applicants who agreed to be kept for other
roles (``pool_opt_in``) can be handed over; the consent is a Core grant (purpose
``kadr.transfer``) whose id travels with the request. Off unless ``FORI_KADR_API_URL`` is set.
"""

from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.errors import Problem
from fori_api.models.candidates import Applicant, Application
from fori_api.platform import Platform
from fori_api.schemas.work import KadrJob, KadrJobPage
from fori_api.services.common import cipher, get
from fori_api.settings import get_settings

PURPOSE = "kadr.transfer"
SCOPE = "kadr.transfers:write"
TRANSFERABLE = ("eligible", "needs_review", "not_eligible", "interviewed", "on_hold", "rejected")


def enabled() -> str:
    url = get_settings().kadr_api_url
    if url is None:
        raise Problem(409, "integration-unavailable", "Integration not enabled", integration="kadr")
    return str(url).rstrip("/")


def consented(applicant: Applicant) -> bool:
    return (
        applicant.pool_opt_in
        and not applicant.anonymized_at
        and (applicant.pool_until is None or applicant.pool_until >= clock.now().date())
        and bool(applicant.phone_enc)
    )


def available(application: Application, applicant: Applicant) -> bool:
    return (
        get_settings().kadr_api_url is not None
        and consented(applicant)
        and application.status in TRANSFERABLE
        and "kadr_transferred" not in application.labels
    )


async def jobs(platform: Platform, org_id: str) -> list[KadrJob]:
    """Legacy list shape for clients that do not support paging."""
    return (await search_jobs(platform, org_id)).items


async def search_jobs(
    platform: Platform,
    org_id: str,
    *,
    q: str | None = None,
    cursor: str | None = None,
    limit: int = 100,
) -> KadrJobPage:
    """Pass the partner's opaque cursor unchanged. No applicant data leaves Fori."""
    base = enabled()
    params: dict[str, str] = {}
    if q and q.strip():
        params["q"] = q.strip()
    if cursor is not None:
        params["cursor"] = cursor
    if limit != 100:
        params["limit"] = str(limit)
    token = await platform.product_token(product="kadr", scope=SCOPE)
    async with httpx.AsyncClient(timeout=get_settings().platform_timeout_seconds) as http:
        try:
            response = await http.get(
                f"{base}/v1/transfers/jobs",
                params=params,
                headers={"Authorization": f"Bearer {token}", "X-Resana-Org": org_id},
            )
            if response.status_code == 400 and cursor is not None:
                raise Problem(400, "invalid-cursor", "Restart the job search")
            response.raise_for_status()
            payload = response.json()
            page = KadrJobPage.model_validate(payload)
            if any(row.get("confidential", False) for row in payload["items"]):
                raise Problem(503, "integration-unavailable", "Could not list Kadr jobs")
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise Problem(
                503, "integration-unavailable", "Could not list Kadr jobs", integration="kadr"
            ) from exc
        else:
            return page


async def check(session: AsyncSession, application: Application) -> Applicant:
    """What must hold before anyone asks: Kadr is connected and the person agreed."""
    enabled()
    applicant = await get(session, Applicant, application.applicant_id)
    if not consented(applicant):
        raise Problem(
            403,
            "consent-required",
            "The applicant has not agreed to be kept for other roles",
            application_id=application.id,
        )
    if application.status not in TRANSFERABLE:
        raise Problem(409, "invalid-transition", f"The application is {application.status}")
    if "kadr_transferred" in application.labels:
        raise Problem(409, "invalid-transition", "Already handed over to Kadr")
    return applicant


async def transfer(
    session: AsyncSession,
    platform: Platform,
    application: Application,
    *,
    job_id: str | None,
    key: str,
) -> dict[str, Any]:
    applicant = await check(session, application)
    base = enabled()
    if not job_id:
        raise Problem(422, "validation-error", "Choose a Kadr job")
    token = await platform.product_token(product="kadr", scope=SCOPE)
    phone = cipher().decrypt(applicant.tenant_id, applicant.phone_enc)
    grant_id = await platform.create_grant(
        subject=f"transfer:fori:{application.id}",
        contact=phone,
        audience=f"org:{application.tenant_id}",
        purpose=PURPOSE,
        data=["name", "phone"],
        org_id=application.tenant_id,
    )
    settings = get_settings()
    body = {
        "source": {"product": "fori", "ref": application.id},
        "job_id": job_id,
        "consent_basis": f"grant:{grant_id}",
        "candidate": {"name": applicant.name, "phone": phone},
    }
    async with httpx.AsyncClient(timeout=settings.platform_timeout_seconds) as http:
        try:
            response = await http.post(
                f"{base}/v1/transfers",
                json=body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": key,
                    "X-Resana-Org": application.tenant_id,
                    "User-Agent": "fori-api",
                },
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            await platform.revoke_grant(grant_id)
            raise Problem(
                503 if exc.response.status_code >= 500 else 409,
                "integration-unavailable",
                "Kadr did not take the hand-over",
                integration="kadr",
                upstream_status=exc.response.status_code,
            ) from exc
        except httpx.TransportError as exc:
            await platform.revoke_grant(grant_id)
            raise Problem(
                503, "integration-unavailable", "Kadr is unavailable", integration="kadr"
            ) from exc
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not (
        isinstance(answer, dict)
        and answer.get("job_id") == job_id
        and answer.get("candidate_id")
        and answer.get("application_id")
    ):
        await platform.revoke_grant(grant_id)
        raise Problem(503, "integration-unavailable", "Invalid Kadr receipt", integration="kadr")
    application.labels = [*application.labels, "kadr_transferred"]
    return {
        "application_id": application.id,
        "kadr_candidate_id": answer["candidate_id"],
        "kadr_application_id": answer["application_id"],
        "job_id": job_id,
        "status": "duplicate" if answer.get("duplicate") else "received",
        "consent_grant_id": grant_id,
    }
