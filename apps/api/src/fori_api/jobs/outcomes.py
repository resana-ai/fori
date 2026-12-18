"""Outcome queue (hourly): rejected or never-offered applicants become «ready outcome
messages» after ``outcome_delay_hours``; nothing is sent until a person confirms."""

from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.candidates import Application
from fori_api.services import decisions


async def job(ctx: JobContext) -> int:
    async def work(session: AsyncSession, tenant_id: str) -> int:
        return await decisions.outcome_queue(session)

    return await each_tenant(ctx, Application.tenant_id, work)


if __name__ == "__main__":
    run_job("outcomes", job)
