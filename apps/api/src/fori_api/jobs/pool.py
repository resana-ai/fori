"""Pool renewal (monthly): 30 days before ``pool_until``, one message to people who opted in."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.display import day_month
from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.candidates import Applicant, Application
from fori_api.services import messaging, tokens
from fori_api.services.scheduling import apply_url


async def job(ctx: JobContext) -> int:
    soon = clock.now().date() + timedelta(days=30)

    async def work(session: AsyncSession, tenant_id: str) -> int:
        sent = 0
        for applicant in (
            await session.scalars(
                select(Applicant).where(
                    Applicant.pool_opt_in.is_(True), Applicant.pool_until <= soon
                )
            )
        ).all():
            application = await session.scalar(
                select(Application)
                .where(Application.applicant_id == applicant.id)
                .order_by(Application.applied_at.desc())
            )
            if application is None or applicant.pool_until is None:
                continue
            token = await tokens.issue(session, application, "portal")
            await messaging.queue(
                session,
                application=application,
                kind="pool_renewal",
                variables={
                    "until": day_month(applicant.pool_until),
                    "portal_url": apply_url(f"/me/{token}"),
                },
                key=f"{applicant.id}:pool:{applicant.pool_until.isoformat()}",
            )
            sent += 1
        return sent

    return await each_tenant(ctx, Applicant.tenant_id, work)


if __name__ == "__main__":
    run_job("pool", job)
