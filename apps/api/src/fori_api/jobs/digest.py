"""Morning digest (07:30): today's slots, confirmed and unconfirmed, «call» flags — to the
managers and shift leads of every branch with slots today."""

from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.jobs import JobContext, each_tenant, run_job
from fori_api.models.scheduling import Slot
from fori_api.services import analytics, messaging


async def job(ctx: JobContext) -> int:
    async def work(session: AsyncSession, tenant_id: str) -> int:
        summary = await analytics.dashboard(session, None)
        by_branch: dict[str, list[dict[str, object]]] = {}
        for slot in summary["slots"]:
            by_branch.setdefault(str(slot["branch_id"]), []).append(slot)
        for branch_id, slots in by_branch.items():
            await messaging.notify_staff(
                ctx.platform,
                tenant_id=tenant_id,
                user_ids=await messaging.branch_staff(session, branch_id, leads=True, region=False),
                template="morning_digest",
                data={
                    "branch_id": branch_id,
                    "slots": len(slots),
                    "booked": sum(int(str(s["booked"])) for s in slots),
                    "confirmed": sum(int(str(s["confirmed"])) for s in slots),
                    "call": sum(int(str(s["call"])) for s in slots),
                },
                channels=("push", "in_app"),
                key=f"{branch_id}:{summary['today']}:digest",
            )
        return len(by_branch)

    return await each_tenant(ctx, Slot.tenant_id, work)


if __name__ == "__main__":
    run_job("digest", job)
