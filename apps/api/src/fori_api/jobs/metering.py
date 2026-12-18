"""Metering (hourly): first activity of each branch in the billing month (``active_branch``) to
Core billing, with deterministic idempotency keys. Units Core meters itself when it sends
(``core_metered_units``, e.g. ``sms`` per segment) are kept locally for quotas but not reported,
so they are never counted twice."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.work import UsageRecord


async def job(ctx: JobContext) -> int:
    async def work(session: AsyncSession, tenant_id: str) -> int:
        rows = (
            await session.scalars(
                select(UsageRecord)
                .where(UsageRecord.reported.is_(False))
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in rows:
            if row.metric in ctx.settings.core_metered_units:
                row.reported = True
                continue
            # active_branch: one unit per branch and month
            key = f"{tenant_id}:{row.metric}:{row.period}:{row.subject}:{row.quantity}"
            await ctx.platform.report_usage(
                org_id=tenant_id, metric=row.metric, quantity=row.quantity, idempotency_key=key
            )
            row.reported = True
        return len(rows)

    return await each_tenant(ctx, UsageRecord.tenant_id, work)


if __name__ == "__main__":
    run_job("metering", job)
