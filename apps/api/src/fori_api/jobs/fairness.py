"""Fairness watch (Saturday 06:00): the four-fifths ratio per organisation; a flag alerts
admins and HQ with aggregate numbers only."""

from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.candidates import SelfId
from fori_api.services import analytics, messaging


async def job(ctx: JobContext) -> int:
    async def work(session: AsyncSession, tenant_id: str) -> int:
        scope = analytics.Scope.build(
            branch_ids=None, requisition_id=None, from_date=None, to_date=None
        )
        report = await analytics.ANALYTICS.fairness(session, scope)
        flagged = [d for d, r in report["dimensions"].items() if r["flagged"]]
        if not flagged:
            return 0
        await messaging.notify_staff(
            ctx.platform,
            tenant_id=tenant_id,
            user_ids=await messaging.hq_users(ctx.platform, tenant_id),
            template="fairness_alert",
            data={"dimensions": flagged},
            channels=("email", "in_app"),
        )
        return len(flagged)

    return await each_tenant(ctx, SelfId.tenant_id, work)


if __name__ == "__main__":
    run_job("fairness", job)
