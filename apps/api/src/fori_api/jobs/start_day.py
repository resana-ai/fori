"""Day one (12:00): «did they start?» to the branch manager of every start today."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.display import TEHRAN
from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.decisions import Offer
from fori_api.services import messaging


async def job(ctx: JobContext) -> int:
    today = clock.now().astimezone(TEHRAN).date()

    async def work(session: AsyncSession, tenant_id: str) -> int:
        rows = (
            await session.scalars(
                select(Offer).where(
                    Offer.status == "accepted",
                    Offer.start_status == "pending",
                    Offer.start_date == today,
                )
            )
        ).all()
        for offer in rows:
            await messaging.notify_staff(
                ctx.platform,
                tenant_id=tenant_id,
                user_ids=await messaging.branch_staff(session, offer.branch_id, region=False),
                template="start_day",
                data={"offer_id": offer.id, "application_id": offer.application_id},
                channels=("push", "in_app"),
                key=f"{offer.id}:start_day",
            )
        return len(rows)

    return await each_tenant(ctx, Offer.tenant_id, work)


if __name__ == "__main__":
    run_job("start_day", job)
