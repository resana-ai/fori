"""Service levels (hourly on working hours): an inbox thread unanswered for a working day goes to
HQ; a human review unanswered for two working days goes to an admin."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.decisions import ReviewRequest
from fori_api.models.work import InboxThread, Task
from fori_api.services import messaging
from fori_api.services.portal import add_business_days


async def job(ctx: JobContext) -> int:
    now = clock.now()

    async def work(session: AsyncSession, tenant_id: str) -> int:
        escalated = 0
        for thread in (
            await session.scalars(
                select(InboxThread).where(
                    InboxThread.status == "open", InboxThread.sla_due_at < now
                )
            )
        ).all():
            thread.status = "escalated"
            thread.escalated_at = now
            thread.assignee_id = None
            escalated += 1
            await messaging.notify_staff(
                ctx.platform,
                tenant_id=tenant_id,
                user_ids=await messaging.hq_users(ctx.platform, tenant_id),
                template="inbox_escalated",
                data={"thread_id": thread.id},
                channels=("in_app", "email"),
                key=f"{thread.id}:escalated",
            )
        for review in (
            await session.scalars(select(ReviewRequest).where(ReviewRequest.status == "open"))
        ).all():
            if add_business_days(review.created_at, 2) > now:
                continue
            review.status = "escalated"
            escalated += 1
            members = await ctx.platform.org_members(tenant_id)
            admins = [m.user_id for m in members if m.role in ("owner", "admin")]
            for task in (
                await session.scalars(
                    select(Task).where(Task.ref == review.id, Task.kind == "human_review")
                )
            ).all():
                task.assignee_id = admins[0] if admins else None
            await messaging.notify_staff(
                ctx.platform,
                tenant_id=tenant_id,
                user_ids=admins,
                template="review_escalated",
                data={"review_id": review.id},
                channels=("in_app", "email"),
                key=f"{review.id}:escalated",
            )
        return escalated

    return await each_tenant(ctx, InboxThread.tenant_id, work)


if __name__ == "__main__":
    run_job("sla", job)
