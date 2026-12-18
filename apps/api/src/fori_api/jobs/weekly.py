"""Weekly report (Saturday 08:00): funnel summary and branches at risk, emailed to HQ."""

from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.hiring import Requisition
from fori_api.services import analytics, messaging


async def job(ctx: JobContext) -> int:
    async def work(session: AsyncSession, tenant_id: str) -> int:
        scope = analytics.Scope.build(
            branch_ids=None, requisition_id=None, from_date=None, to_date=None
        )
        funnel = await analytics.ANALYTICS.funnel(session, scope, "none")
        health = await analytics.ANALYTICS.branch_health(session, scope)
        risky = [b["branch_id"] for b in health["items"] if b["shortfall"] or b["overdue_tasks"]][
            :10
        ]
        await messaging.notify_staff(
            ctx.platform,
            tenant_id=tenant_id,
            user_ids=await messaging.hq_users(ctx.platform, tenant_id),
            template="weekly_report",
            data={"stages": funnel["stages"], "risky_branches": risky},
            channels=("email",),
        )
        return 1

    return await each_tenant(ctx, Requisition.tenant_id, work)


if __name__ == "__main__":
    run_job("weekly", job)
