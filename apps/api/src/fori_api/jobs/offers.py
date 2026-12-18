"""Offer expiry (every 5 minutes): ``sent`` past the deadline → ``expired``, branch told.

The 12-hour reminder is a queued message planned when the offer is sent.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.decisions import Offer
from fori_api.services import offers


async def job(ctx: JobContext) -> int:
    async def work(session: AsyncSession, tenant_id: str) -> int:
        rows = (
            await session.scalars(
                select(Offer)
                .where(Offer.status == "sent", Offer.expires_at <= clock.now())
                .with_for_update(skip_locked=True)
            )
        ).all()
        for offer in rows:
            await offers.expire(session, ctx.platform, offer)
        return len(rows)

    return await each_tenant(ctx, Offer.tenant_id, work)


if __name__ == "__main__":
    run_job("offers", job)
