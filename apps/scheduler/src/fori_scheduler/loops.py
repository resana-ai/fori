"""The scheduler's loops (spec §4 "background jobs", rows of ``fori-scheduler``).

Each loop is idempotent and safe with several replicas: per-row work takes ``FOR UPDATE SKIP
LOCKED`` locks and the daily loops hold a PostgreSQL advisory lock while they run.
"""

import zlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time

import structlog
from prometheus_client import Counter, Gauge
from sqlalchemy import func, select, text

from fori_api import clock
from fori_api.db import SessionMaker, system_session, tenant_session
from fori_api.domain.display import TEHRAN
from fori_api.models.org import Branch, CapacityTemplate
from fori_api.models.scheduling import ScheduledMessage, Slot
from fori_api.platform import Platform
from fori_api.services import distribution, exports, installs, messaging, scheduling

log = structlog.get_logger()

RUNS = Counter("fori_scheduler_runs_total", "Loop runs", ["loop", "outcome"])
HANDLED = Counter("fori_scheduler_items_total", "Items handled by a loop", ["loop"])
DUE = Gauge("fori_scheduler_due_messages", "Messages due and not yet sent (KEDA trigger)")

type Work = Callable[[SessionMaker, Platform], Awaitable[int]]


@dataclass
class Loop:
    name: str
    work: Work
    every: float = 60.0  # seconds; ignored when ``at`` is set
    at: time | None = None  # daily at this Tehran time
    last_day: date | None = field(default=None)
    next_run: float = 0.0

    def due(self, now: datetime, monotonic: float) -> bool:
        if self.at is None:
            return monotonic >= self.next_run
        local = now.astimezone(TEHRAN)
        return local.time() >= self.at and self.last_day != local.date()

    def mark(self, now: datetime, monotonic: float) -> None:
        self.next_run = monotonic + self.every
        if self.at is not None:
            self.last_day = now.astimezone(TEHRAN).date()


async def exclusive(
    sessionmaker: SessionMaker, name: str, work: Callable[[], Awaitable[int]]
) -> int:
    """Run ``work`` only in the replica that gets the advisory lock for ``name``."""
    key = zlib.crc32(f"fori-scheduler:{name}".encode())
    async with sessionmaker() as session:
        got = await session.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": key})
        if not got:
            return 0
        try:
            return await work()
        finally:
            await session.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})


async def holds(sessionmaker: SessionMaker, platform: Platform) -> int:
    return await scheduling.expire_holds(sessionmaker, platform)


async def messages(sessionmaker: SessionMaker, platform: Platform) -> int:
    async with system_session(sessionmaker) as session:
        due = await session.scalar(
            select(func.count())
            .select_from(ScheduledMessage)
            .where(
                ScheduledMessage.status == "pending",
                ScheduledMessage.due_at <= clock.now(),
                installs.serving(ScheduledMessage.tenant_id),
            )
        )
    DUE.set(int(due or 0))
    outcomes = await messaging.dispatch_due(sessionmaker, platform)
    return sum(outcomes.values())


async def waitlist(sessionmaker: SessionMaker, platform: Platform) -> int:
    return await scheduling.offer_waiting_seats(sessionmaker, platform)


async def no_shows(sessionmaker: SessionMaker, platform: Platform) -> int:
    return await scheduling.mark_no_shows(sessionmaker)


async def _branches_by_tenant(sessionmaker: SessionMaker) -> dict[str, list[str]]:
    async with system_session(sessionmaker) as session:
        rows = (
            await session.execute(
                select(Branch.tenant_id, Branch.id)
                .join(CapacityTemplate, CapacityTemplate.branch_id == Branch.id)
                .where(
                    Branch.status == "active",
                    CapacityTemplate.active.is_(True),
                    installs.serving(Branch.tenant_id),
                )
                .distinct()
            )
        ).all()
    grouped: dict[str, list[str]] = {}
    for tenant_id, branch_id in rows:
        grouped.setdefault(tenant_id, []).append(branch_id)
    return grouped


async def slots(sessionmaker: SessionMaker, platform: Platform) -> int:
    """Rolling horizon (02:00 daily, and hourly as a safety net); existing slots are kept."""

    async def run() -> int:
        created = 0
        for tenant_id, branch_ids in (await _branches_by_tenant(sessionmaker)).items():
            try:
                async with tenant_session(sessionmaker, tenant_id) as session:
                    created += len(
                        await scheduling.generate(
                            session, platform, tenant_id=tenant_id, branch_ids=branch_ids
                        )
                    )
            except Exception:  # one organisation's problem never stops the others
                log.exception("slot_generation_failed", tenant_id=tenant_id)
        return created

    return await exclusive(sessionmaker, "slots", run)


async def capacity(sessionmaker: SessionMaker, platform: Platform) -> int:
    """03:00: effective capacity of future empty slots from each branch's attendance rate."""

    async def run() -> int:
        changed = 0
        for tenant_id, branch_ids in (await _branches_by_tenant(sessionmaker)).items():
            async with tenant_session(sessionmaker, tenant_id) as session:
                for branch_id in branch_ids:
                    changed += await scheduling.recompute_capacity(session, branch_id)
        return changed

    return await exclusive(sessionmaker, "capacity", run)


async def reconcile(sessionmaker: SessionMaker, platform: Platform) -> int:
    """Every 5 minutes: the cached ``booked_count`` of future slots against the bookings."""
    async with system_session(sessionmaker) as session:
        rows = (
            await session.execute(
                select(Slot.id, Slot.tenant_id).where(
                    Slot.status == "open",
                    Slot.starts_at > clock.now(),
                    installs.serving(Slot.tenant_id),
                )
            )
        ).all()
    fixed = 0
    by_tenant: dict[str, list[str]] = {}
    for slot_id, tenant_id in rows:
        by_tenant.setdefault(tenant_id, []).append(slot_id)
    for tenant_id, slot_ids in by_tenant.items():
        async with tenant_session(sessionmaker, tenant_id) as session:
            counted = await scheduling.counts(session, slot_ids)
            for slot in (await session.scalars(select(Slot).where(Slot.id.in_(slot_ids)))).all():
                live = counted[slot.id]["booked"]
                if slot.booked_count != live:
                    slot.booked_count = live
                    fixed += 1
    return fixed


async def export_jobs(sessionmaker: SessionMaker, platform: Platform) -> int:
    return await exports.process_queued(sessionmaker, platform)


async def board_ads(sessionmaker: SessionMaker, platform: Platform) -> int:
    """Every 30 minutes: board ads posted by the paired browser get their applicants read
    (every six hours), and a result Fori did not hear about is applied."""

    async def run() -> int:
        return await distribution.companion_due(sessionmaker, platform)

    return await exclusive(sessionmaker, "board_ads", run)


def default_loops() -> list[Loop]:
    return [
        Loop("holds", holds, every=30),
        Loop("messages", messages, every=15),
        Loop("waitlist", waitlist, every=60),
        Loop("no_shows", no_shows, every=300),
        Loop("slots_daily", slots, at=time(2, 0)),
        Loop("slots", slots, every=3600),
        Loop("capacity", capacity, at=time(3, 0)),
        Loop("reconcile", reconcile, every=300),
        Loop("exports", export_jobs, every=10),
        Loop("board_ads", board_ads, every=1800),
    ]


async def tick(
    loops: list[Loop], sessionmaker: SessionMaker, platform: Platform, monotonic: float
) -> None:
    """Run every loop that is due once; errors are counted and logged, never fatal."""
    now = clock.now()
    for loop in loops:
        if not loop.due(now, monotonic):
            continue
        loop.mark(now, monotonic)
        try:
            handled = await loop.work(sessionmaker, platform)
        except Exception:
            RUNS.labels(loop.name, "error").inc()
            log.exception("loop_failed", loop=loop.name)
            continue
        RUNS.labels(loop.name, "ok").inc()
        if handled:
            HANDLED.labels(loop.name).inc(handled)
            log.info("loop_done", loop=loop.name, handled=handled)
