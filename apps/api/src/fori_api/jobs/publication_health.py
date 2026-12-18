"""Publishing health (hourly): guided posts not marked within 24 h remind their owner; manual
ads not removed 48 h after closing are reported to HQ; stale posters are counted."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.work import Task
from fori_api.services import messaging


async def job(ctx: JobContext) -> int:
    now = clock.now()

    async def work(session: AsyncSession, tenant_id: str) -> int:
        overdue = (
            await session.scalars(
                select(Task).where(
                    Task.kind.in_(("post_guided", "remove_guided")),
                    Task.status == "open",
                    Task.due_at < now,
                )
            )
        ).all()
        for task in overdue:
            if task.data.get("reminded"):
                continue
            task.data = {**task.data, "reminded": now.isoformat()}
            recipients = [task.assignee_id] if task.assignee_id else []
            if task.kind == "remove_guided" or not recipients:
                recipients += await messaging.hq_users(ctx.platform, tenant_id)
            await messaging.notify_staff(
                ctx.platform,
                tenant_id=tenant_id,
                user_ids=recipients,
                template=f"{task.kind}_overdue",
                data={"task_id": task.id, "ref": task.ref},
                channels=("in_app", "push", "email")
                if task.kind == "remove_guided"
                else ("in_app", "push"),
                key=f"{task.id}:overdue",
            )
        return len(overdue)

    return await each_tenant(ctx, Task.tenant_id, work)


if __name__ == "__main__":
    run_job("publication_health", job)
