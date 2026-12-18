"""Document reminders (hourly): 24 and 72 hours after the request while something is missing;
at 72 hours the branch also gets a task."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.decisions import DocumentRequest
from fori_api.services import documents

STEPS = (timedelta(hours=24), timedelta(hours=72))


async def job(ctx: JobContext) -> int:
    now = clock.now()

    async def work(session: AsyncSession, tenant_id: str) -> int:
        sent = 0
        rows = (
            await session.scalars(
                select(DocumentRequest)
                .where(
                    DocumentRequest.status == "open", DocumentRequest.reminders_sent < len(STEPS)
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in rows:
            missing = [i for i in row.items if i["status"] in ("requested", "resend")]
            if not missing or now - row.created_at < STEPS[row.reminders_sent]:
                continue
            await documents.remind(session, row, manual=False)
            sent += 1
            if row.reminders_sent == len(STEPS):
                await documents._review_task(session, row)
        return sent

    return await each_tenant(ctx, DocumentRequest.tenant_id, work)


if __name__ == "__main__":
    run_job("documents", job)
