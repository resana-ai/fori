"""Requisition deadlines (00:30): past the deadline → closed with ``reason = expired``."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.display import TEHRAN
from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.hiring import Requisition
from fori_api.services import config, requisitions


async def job(ctx: JobContext) -> int:
    today = clock.now().astimezone(TEHRAN).date()

    async def work(session: AsyncSession, tenant_id: str) -> int:
        settings = await config.effective(session)
        if not settings.scheduling.auto_close_on_deadline:
            return 0
        rows = (
            await session.scalars(
                select(Requisition)
                .where(Requisition.status.in_(("open", "paused")), Requisition.deadline < today)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for requisition in rows:
            await requisitions.close_requisition(
                session, ctx.platform, requisition, reason="expired"
            )
        return len(rows)

    return await each_tenant(ctx, Requisition.tenant_id, work)


if __name__ == "__main__":
    run_job("deadlines", job)
