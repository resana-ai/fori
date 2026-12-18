"""Whether Fori is installed for an organisation in Resana (Core's ``org_products``).

Core acts for Fori's service token only in organisations that installed Fori, and announces each
change (``core.product.installed``, ``core.product.uninstalled``). While Fori is uninstalled, Fori
pauses what would call Core on the organisation's behalf: queued texts to applicants are
``suspended``, and channels that were live are ``suspended`` with the status they had. The
scheduler and the scheduled jobs skip the organisation, its public pages say the opening is paused,
and the console shows a banner. A reinstall resumes all of it: texts go back to the queue (those
past their deadline are dropped as usual) and channels get their status back.

``org_installs`` is a system table: any session reads it. No row means installed.
"""

from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.models.hiring import Publication
from fori_api.models.platform import OrgInstall
from fori_api.models.scheduling import ScheduledMessage
from fori_api.services.common import bind_tenant

log = structlog.get_logger()

# channels that take applicants or are being posted; closed, removed and failed ones stay
LIVE_CHANNELS = ("pending", "published", "live", "awaiting_manual")


async def uninstalled(session: AsyncSession, org_id: str | None) -> bool:
    if not org_id:
        return False
    row = await session.get(OrgInstall, org_id)
    return row is not None and not row.installed


def serving(tenant: Any) -> ColumnElement[bool]:
    """A filter for the scheduler's and the jobs' queries: rows of organisations Fori is installed
    for (or has no record of, which means installed)."""
    clause: ColumnElement[bool] = tenant.notin_(
        select(OrgInstall.org_id).where(OrgInstall.installed.is_(False))
    )
    return clause


async def uninstalled_orgs(session: AsyncSession) -> set[str]:
    return set(
        (
            await session.scalars(select(OrgInstall.org_id).where(OrgInstall.installed.is_(False)))
        ).all()
    )


async def record(
    session: AsyncSession,
    org_id: str,
    *,
    installed: bool,
    at: datetime,
    source: str | None = None,
) -> dict[str, int] | None:
    """Apply Core's install or uninstall of Fori at ``at``. ``None`` when an equal or newer change
    is already recorded (a replay or an event that arrived late); otherwise what was paused or
    resumed."""
    row = await session.get(OrgInstall, org_id, with_for_update=True)
    if row is not None and row.changed_at >= at:
        return None
    was_installed = row is None or row.installed
    if row is None:
        session.add(OrgInstall(org_id=org_id, installed=installed, changed_at=at, source=source))
    else:
        row.installed, row.changed_at, row.source = installed, at, source
    await session.flush()
    if installed == was_installed:
        return {}
    await bind_tenant(session, org_id)
    counts = await (_resume(session, org_id) if installed else _pause(session, org_id))
    log.info("fori_installed" if installed else "fori_uninstalled", org_id=org_id, **counts)
    return counts


async def _pause(session: AsyncSession, org_id: str) -> dict[str, int]:
    texts = await session.execute(
        update(ScheduledMessage)
        .where(ScheduledMessage.tenant_id == org_id, ScheduledMessage.status == "pending")
        .values(status="suspended")
    )
    channels = await session.execute(
        update(Publication)
        .where(Publication.tenant_id == org_id, Publication.status.in_(LIVE_CHANNELS))
        .values(
            suspended_from=Publication.status,
            status="suspended",
            version=Publication.version + 1,
        )
    )
    return {
        "texts": int(getattr(texts, "rowcount", 0) or 0),
        "channels": int(getattr(channels, "rowcount", 0) or 0),
    }


async def _resume(session: AsyncSession, org_id: str) -> dict[str, int]:
    texts = await session.execute(
        update(ScheduledMessage)
        .where(ScheduledMessage.tenant_id == org_id, ScheduledMessage.status == "suspended")
        .values(status="pending")
    )
    channels = await session.execute(
        update(Publication)
        .where(Publication.tenant_id == org_id, Publication.status == "suspended")
        .values(
            status=Publication.suspended_from,
            suspended_from=None,
            version=Publication.version + 1,
        )
    )
    return {
        "texts": int(getattr(texts, "rowcount", 0) or 0),
        "channels": int(getattr(channels, "rowcount", 0) or 0),
    }
