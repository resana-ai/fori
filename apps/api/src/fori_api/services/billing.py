"""Plan limits and metering (spec §3 "quotas", §12): active branches, open requisitions, SMS.

"Active branch" = a branch with at least one open opening or slot in the (Jalali) billing month;
its first activity is metered once per branch and month with a deterministic idempotency key.
"""

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.db import one_at_a_time
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.hiring import Requisition
from fori_api.models.work import UsageRecord
from fori_api.platform import Platform
from fori_api.services.common import jalali_month


def _limit(value: int) -> int | None:
    return None if value < 0 else value


async def _active_branches(session: AsyncSession, period: str) -> set[str]:
    return set(
        (
            await session.scalars(
                select(UsageRecord.subject).where(
                    UsageRecord.metric == "active_branch", UsageRecord.period == period
                )
            )
        ).all()
    )


async def ensure_active_branch(
    session: AsyncSession, platform: Platform, tenant_id: str, branch_id: str
) -> None:
    """Count the branch as active this month, refusing a branch beyond the plan's limit."""
    period = jalali_month()
    active = await _active_branches(session, period)
    if branch_id in active:
        return
    plan = await platform.entitlements(tenant_id)
    limit = _limit(plan.limits.get("active_branches", -1))
    if limit is not None:
        await one_at_a_time(session, f"fori-active-branches:{tenant_id}")
        active = await _active_branches(session, period)
        if branch_id in active:
            return
    if limit is not None and len(active) >= limit:
        raise Problem(
            402,
            "plan-limit-reached",
            "Plan limit reached",
            f"At most {limit} active branches in this plan",
            limit="active_branches",
            max=limit,
        )
    await session.execute(
        insert(UsageRecord)
        .values(
            id=new_id("use"),
            tenant_id=tenant_id,
            metric="active_branch",
            period=period,
            subject=branch_id,
            quantity=1,
            reported=False,
        )
        .on_conflict_do_nothing(constraint="uq_usage_records")
    )


async def ensure_open_requisition_slot(
    session: AsyncSession, platform: Platform, tenant_id: str
) -> None:
    plan = await platform.entitlements(tenant_id)
    limit = _limit(plan.limits.get("open_requisitions", -1))
    if limit is None:
        return
    await one_at_a_time(session, f"fori-open-requisitions:{tenant_id}")
    open_count = await session.scalar(
        select(func.count()).select_from(Requisition).where(Requisition.status == "open")
    )
    if (open_count or 0) >= limit:
        raise Problem(
            402,
            "plan-limit-reached",
            "Plan limit reached",
            f"At most {limit} open requisitions in this plan",
            limit="open_requisitions",
            max=limit,
        )


async def require_feature(platform: Platform, tenant_id: str, feature: str) -> None:
    plan = await platform.entitlements(tenant_id)
    if not plan.has(feature):
        raise Problem(
            402, "plan-limit-reached", "Plan limit reached", f"Needs {feature}", feature=feature
        )
