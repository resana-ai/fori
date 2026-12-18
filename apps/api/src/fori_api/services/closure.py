"""An organisation its owner closed in Core (``core.org.closed``): Fori stops serving it.

Core answers 404 for a closed organisation from then on and closes its jobs on Resana's board
itself. Fori closes its own side once: requisitions close (each channel is told where it still takes
it; a refusal from Core is recorded on the channel and never retried), queued messages to
applicants are cancelled, candidate links expire, future slots are cancelled and no new ones are
generated, and agent actions nobody decided lapse. The tombstone (``closed_orgs``) makes the API
answer 404, public links not found and the scheduled jobs skip the organisation. Retention keeps
running: privacy duties outlive the organisation.
"""

from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.models.agents import AgentAction
from fori_api.models.candidates import CandidateToken
from fori_api.models.hiring import Requisition
from fori_api.models.org import CapacityTemplate
from fori_api.models.scheduling import ScheduledMessage, Slot
from fori_api.platform import Platform
from fori_api.services import agent_actions, requisitions, tombstones
from fori_api.services.common import bind_tenant

log = structlog.get_logger()


async def close_org(
    session: AsyncSession, platform: Platform, org_id: str, *, closed_at: Any = None
) -> dict[str, int]:
    """Idempotent: a second delivery finds the tombstone and changes nothing."""
    if not await tombstones.record_closure(session, org_id, closed_at):
        return {}
    await bind_tenant(session, org_id)
    now = clock.now()
    counts: dict[str, int] = {}
    open_requisitions = (
        await session.scalars(
            select(Requisition).where(
                Requisition.tenant_id == org_id,
                Requisition.status.in_(("draft", "open", "paused")),
            )
        )
    ).all()
    for requisition in open_requisitions:
        await requisitions.close_requisition(session, platform, requisition, reason="closed")
    counts["requisitions"] = len(open_requisitions)
    for name, statement in (
        (
            "messages",
            update(ScheduledMessage)
            .where(
                ScheduledMessage.tenant_id == org_id,
                ScheduledMessage.status.in_(("pending", "suspended")),
            )
            .values(status="cancelled"),
        ),
        (
            "links",
            update(CandidateToken)
            .where(CandidateToken.tenant_id == org_id, CandidateToken.expires_at > now)
            .values(expires_at=now),
        ),
        (
            "slots",
            update(Slot)
            .where(Slot.tenant_id == org_id, Slot.status == "open", Slot.starts_at > now)
            .values(status="cancelled"),
        ),
        (
            "templates",
            update(CapacityTemplate)
            .where(CapacityTemplate.tenant_id == org_id, CapacityTemplate.active.is_(True))
            .values(active=False),
        ),
    ):
        result = await session.execute(statement)
        counts[name] = int(getattr(result, "rowcount", 0) or 0)
    pending = (
        await session.scalars(
            select(AgentAction).where(
                AgentAction.tenant_id == org_id, AgentAction.status == "pending"
            )
        )
    ).all()
    for action in pending:
        action.error = {"code": "org_closed"}
        await agent_actions.lapse(session, action)
    counts["agent_actions"] = len(pending)
    log.info("org_closed", org_id=org_id, **counts)
    return counts
