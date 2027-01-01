"""The ``fori-analytics`` module: funnel, attendance, channels, rule impact, fairness, time to hire
and branch health — counts only, never a person (spec §3 "dashboard", §4 fori-analytics).

The product doc puts the facts in ClickHouse. Fori runs them on PostgreSQL behind
:class:`Analytics` (ADR 0012): the queries are aggregate-only over indexed tables and the funnel
beacons, which fits one organisation's volume; a ClickHouse implementation fed by the
``fori-int.funnel`` stream can replace this class without touching the API.
"""

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Protocol

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain.display import TEHRAN
from fori_api.domain.fairness import four_fifths
from fori_api.domain.funnel import STAGES, Funnel, median_days
from fori_api.domain.shifts import WEEKDAYS_FA, weekday_iran
from fori_api.models.candidates import Application, EligibilityResult, SelfId
from fori_api.models.decisions import Decision, Note, Offer
from fori_api.models.hiring import Opening, Publication, Requisition
from fori_api.models.org import Branch, StaffAssignment
from fori_api.models.scheduling import Booking, Slot
from fori_api.models.work import FunnelEvent, Task
from fori_api.services.common import cipher


@dataclass(frozen=True, slots=True)
class Scope:
    branch_ids: frozenset[str] | None  # None = whole organisation
    requisition_id: str | None
    start: datetime
    end: datetime

    @classmethod
    def build(
        cls,
        *,
        branch_ids: frozenset[str] | None,
        requisition_id: str | None,
        from_date: date | None,
        to_date: date | None,
    ) -> Scope:
        today = clock.now().astimezone(TEHRAN).date()
        end = to_date or today
        start = from_date or end - timedelta(days=30)
        return cls(
            branch_ids=branch_ids,
            requisition_id=requisition_id,
            start=datetime.combine(start, time(0), TEHRAN),
            end=datetime.combine(end + timedelta(days=1), time(0), TEHRAN),
        )


class Analytics(Protocol):
    async def funnel(
        self, session: AsyncSession, scope: Scope, group_by: str
    ) -> dict[str, Any]: ...
    async def no_show(self, session: AsyncSession, scope: Scope) -> dict[str, Any]: ...
    async def channels(self, session: AsyncSession, scope: Scope) -> dict[str, Any]: ...
    async def rules_impact(self, session: AsyncSession, scope: Scope) -> dict[str, Any]: ...
    async def fairness(self, session: AsyncSession, scope: Scope) -> dict[str, Any]: ...
    async def time_to_hire(self, session: AsyncSession, scope: Scope) -> dict[str, Any]: ...
    async def branch_health(self, session: AsyncSession, scope: Scope) -> dict[str, Any]: ...


def _apps(scope: Scope) -> Select[Application]:
    stmt = select(Application).where(
        Application.applied_at >= scope.start, Application.applied_at < scope.end
    )
    if scope.requisition_id:
        stmt = stmt.where(Application.requisition_id == scope.requisition_id)
    if scope.branch_ids is not None:
        stmt = stmt.where(Application.branch_prefs[0].astext.in_(list(scope.branch_ids) or [""]))
    return stmt


class PostgresAnalytics:
    async def _beacons(self, session: AsyncSession, scope: Scope) -> dict[str, dict[str, int]]:
        events = select(FunnelEvent.channel, FunnelEvent.kind, func.count()).where(
            FunnelEvent.at >= scope.start,
            FunnelEvent.at < scope.end,
            FunnelEvent.kind.in_(("view", "apply_start")),
        )
        if scope.requisition_id:
            events = events.where(FunnelEvent.requisition_id == scope.requisition_id)
        if scope.branch_ids is not None:
            events = events.where(FunnelEvent.branch_id.in_(list(scope.branch_ids) or [""]))
        counts: dict[str, dict[str, int]] = {}
        rows = await session.execute(events.group_by(FunnelEvent.channel, FunnelEvent.kind))
        for channel, kind, count in rows:
            # Tracked API publications become board applications on submission.
            source = "board" if channel == "api" else channel or "unknown"
            bucket = counts.setdefault(source, {"views": 0, "apply_started": 0})
            bucket["views" if kind == "view" else "apply_started"] += count
        return counts

    async def _stage_counts(
        self, session: AsyncSession, scope: Scope, channel: str | None = None
    ) -> dict[str, int]:
        apps = _apps(scope)
        if channel:
            apps = apps.where(Application.source_channel == channel)
        ids = apps.with_only_columns(Application.id).scalar_subquery()
        applied = await session.scalar(select(func.count()).select_from(apps.subquery()))
        eligible = await session.scalar(
            select(func.count()).select_from(
                apps.where(Application.verdicts.contains([{"result": "eligible"}])).subquery()
            )
        )
        booked = await session.scalar(
            select(func.count(func.distinct(Booking.application_id))).where(
                Booking.application_id.in_(ids),
                Booking.status.in_(("booked", "confirmed", "attended", "no_show")),
            )
        )
        attended = await session.scalar(
            select(func.count(func.distinct(Booking.application_id))).where(
                Booking.application_id.in_(ids), Booking.status == "attended"
            )
        )
        offered = await session.scalar(
            select(func.count(func.distinct(Offer.application_id))).where(
                Offer.application_id.in_(ids),
                Offer.status.in_(("sent", "accepted", "declined", "expired")),
            )
        )
        accepted = await session.scalar(
            select(func.count()).where(Offer.application_id.in_(ids), Offer.status == "accepted")
        )
        started = await session.scalar(
            select(func.count()).where(
                Offer.application_id.in_(ids), Offer.start_status == "started"
            )
        )
        return {
            "applied": int(applied or 0),
            "eligible": int(eligible or 0),
            "booked": int(booked or 0),
            "attended": int(attended or 0),
            "offered": int(offered or 0),
            "accepted": int(accepted or 0),
            "started": int(started or 0),
        }

    async def _totals(
        self, session: AsyncSession, scope: Scope, beacons: dict[str, dict[str, int]]
    ) -> dict[str, int]:
        counts = await self._stage_counts(session, scope)
        return {
            "views": sum(row["views"] for row in beacons.values()),
            "apply_started": sum(row["apply_started"] for row in beacons.values()),
            **counts,
        }

    async def funnel(
        self, session: AsyncSession, scope: Scope, group_by: str = "none"
    ) -> dict[str, Any]:
        beacons = await self._beacons(session, scope)
        stages = await self._totals(session, scope, beacons)
        result: dict[str, Any] = {
            "stages": stages,
            "rates": Funnel(stages).rates,
            "median_time_to_hire_days": (await self.time_to_hire(session, scope))["median_days"],
        }
        channels = set(
            await session.scalars(
                _apps(scope).with_only_columns(Application.source_channel).distinct()
            )
        )
        breakdown = []
        for source in sorted(channels | beacons.keys()):
            counts = dict.fromkeys(STAGES, 0)
            counts.update(beacons.get(source, {}))
            if source in channels:
                counts.update(await self._stage_counts(session, scope, source))
            breakdown.append({"channel": source, "stages": counts})
        result["by_channel"] = breakdown
        if group_by in ("day", "week"):
            step = timedelta(days=1 if group_by == "day" else 7)
            series = []
            cursor = scope.start
            while cursor < scope.end:
                part = Scope(
                    scope.branch_ids, scope.requisition_id, cursor, min(cursor + step, scope.end)
                )
                totals = await self._totals(session, part, await self._beacons(session, part))
                series.append({"from": cursor.date(), "stages": totals})
                cursor += step
            result["series"] = series
        return result

    async def no_show(self, session: AsyncSession, scope: Scope) -> dict[str, Any]:
        stmt = (
            select(Booking.status, Slot.branch_id, Slot.starts_at, Application.source_channel)
            .join(Slot, Slot.id == Booking.slot_id)
            .join(Application, Application.id == Booking.application_id)
            .where(
                Slot.starts_at >= scope.start,
                Slot.starts_at < scope.end,
                Booking.status.in_(("attended", "no_show")),
            )
        )
        if scope.branch_ids is not None:
            stmt = stmt.where(Slot.branch_id.in_(list(scope.branch_ids) or [""]))
        rows = (await session.execute(stmt)).all()
        buckets: dict[str, dict[str, list[int]]] = {
            "branch": {},
            "weekday": {},
            "hour": {},
            "channel": {},
        }
        for status, branch_id, starts_at, channel in rows:
            local = starts_at.astimezone(TEHRAN)
            for dimension, key in (
                ("branch", branch_id),
                ("weekday", WEEKDAYS_FA[weekday_iran(local.weekday())]),
                ("hour", f"{local.hour:02d}"),
                ("channel", channel),
            ):
                pair = buckets[dimension].setdefault(key, [0, 0])
                pair[0] += status == "attended"
                pair[1] += 1
        total = len(rows)
        attended = sum(1 for r in rows if r[0] == "attended")
        return {
            "bookings": total,
            "attendance_rate": round(attended / total, 4) if total else None,
            "by": {
                dimension: [
                    {"key": k, "attended": a, "total": t, "rate": round(a / t, 4) if t else None}
                    for k, (a, t) in sorted(values.items())
                ]
                for dimension, values in buckets.items()
            },
        }

    async def channels(self, session: AsyncSession, scope: Scope) -> dict[str, Any]:
        stmt = select(Publication, Opening).join(Opening, Opening.id == Publication.opening_id)
        if scope.requisition_id:
            stmt = stmt.where(Opening.requisition_id == scope.requisition_id)
        if scope.branch_ids is not None:
            stmt = stmt.where(Opening.branch_id.in_(list(scope.branch_ids) or [""]))
        rows = (await session.execute(stmt)).all()
        hires = dict(
            (
                await session.execute(
                    select(Application.publication_id, func.count())
                    .join(Offer, Offer.application_id == Application.id)
                    .where(Offer.status == "accepted", Application.publication_id.is_not(None))
                    .group_by(Application.publication_id)
                )
            ).all()
        )
        by_channel: dict[str, dict[str, int]] = {}
        items = []
        for publication, opening in rows:
            hired = int(hires.get(publication.id, 0))
            cost = publication.declared_cost or 0
            items.append(
                {
                    "publication_id": publication.id,
                    "opening_id": opening.id,
                    "branch_id": opening.branch_id,
                    "channel": publication.channel,
                    "tracking_code": publication.tracking_code,
                    "views": publication.views,
                    "starts": publication.starts,
                    "applies": publication.applies,
                    "hires": hired,
                    "declared_cost": {"amount": cost, "currency": "IRR"},
                    "cost_per_hire": {"amount": cost // hired, "currency": "IRR"}
                    if hired and cost
                    else None,
                }
            )
            total = by_channel.setdefault(publication.mode, {"applies": 0, "hires": 0, "cost": 0})
            total["applies"] += publication.applies
            total["hires"] += hired
            total["cost"] += cost
        return {
            "items": items,
            "by_channel": [
                {
                    "channel": channel,
                    "applies": t["applies"],
                    "hires": t["hires"],
                    "declared_cost": {"amount": t["cost"], "currency": "IRR"},
                    "cost_per_hire": {"amount": t["cost"] // t["hires"], "currency": "IRR"}
                    if t["hires"] and t["cost"]
                    else None,
                }
                for channel, t in sorted(by_channel.items())
            ],
        }

    async def rules_impact(self, session: AsyncSession, scope: Scope) -> dict[str, Any]:
        stmt = (
            select(EligibilityResult.verdicts)
            .join(Application, Application.id == EligibilityResult.application_id)
            .where(
                EligibilityResult.evaluated_at >= scope.start,
                EligibilityResult.evaluated_at < scope.end,
            )
        )
        if scope.requisition_id:
            stmt = stmt.where(Application.requisition_id == scope.requisition_id)
        counts: dict[str, dict[str, int]] = {}
        evaluated = 0
        for verdicts in (await session.scalars(stmt)).all():
            evaluated += 1
            for verdict in verdicts:
                if scope.branch_ids is not None and verdict["branch_id"] not in scope.branch_ids:
                    continue
                if verdict["result"] == "eligible":
                    continue
                entry = counts.setdefault(
                    verdict.get("rule_type") or "unknown", {"not_eligible": 0, "unknown": 0}
                )
                entry[verdict["result"]] = entry.get(verdict["result"], 0) + 1
        return {
            "evaluations": evaluated,
            "rules": [{"rule_type": k, **v} for k, v in sorted(counts.items())],
            "note": "فقط تعداد است؛ هیچ شرطی خودش کسی را رد نمی‌کند.",
        }

    async def fairness(self, session: AsyncSession, scope: Scope) -> dict[str, Any]:
        """Four-fifths rule on voluntary self-identification; groups under 30 hidden."""
        stmt = (
            select(SelfId, Application)
            .join(Application, Application.id == SelfId.application_id)
            .where(
                Application.status.in_(
                    ("interviewed", "trial", "on_hold", "offered", "hired", "rejected")
                )
            )
        )
        if scope.requisition_id:
            stmt = stmt.where(Application.requisition_id == scope.requisition_id)
        if scope.branch_ids is not None:
            stmt = stmt.where(
                Application.branch_prefs[0].astext.in_(list(scope.branch_ids) or [""])
            )
        rows = (await session.execute(stmt)).all()
        offered = set(
            (
                await session.scalars(
                    select(Offer.application_id).where(
                        Offer.application_id.in_([a.id for _, a in rows] or [""]),
                        Offer.status.in_(("sent", "accepted", "declined", "expired")),
                    )
                )
            ).all()
        )
        reports = {}
        for dimension in ("gender", "age_band"):
            counts: dict[str, tuple[int, int]] = {}
            for self_id, application in rows:
                data = json.loads(cipher().decrypt(self_id.tenant_id, self_id.data_enc))
                group = data.get(dimension)
                if not group or group == "prefer_not":
                    continue
                selected, total = counts.get(group, (0, 0))
                counts[group] = (selected + (application.id in offered), total + 1)
            report = four_fifths(counts)
            reports[dimension] = {
                "groups": [
                    {
                        "group": g.group,
                        "selected": g.selected,
                        "total": g.total,
                        "rate": round(g.rate, 4),
                    }
                    for g in report.groups
                ],
                "hidden_groups": report.hidden_groups,
                "impact_ratio": report.impact_ratio,
                "flagged": report.flagged,
            }
        return {"decision": "offer", "minimum_group": 30, "dimensions": reports}

    async def time_to_hire(self, session: AsyncSession, scope: Scope) -> dict[str, Any]:
        stmt = (
            select(Application.applied_at, Offer.accepted_at)
            .join(Offer, Offer.application_id == Application.id)
            .where(
                Offer.status == "accepted",
                Offer.accepted_at >= scope.start,
                Offer.accepted_at < scope.end,
            )
        )
        if scope.requisition_id:
            stmt = stmt.where(Application.requisition_id == scope.requisition_id)
        if scope.branch_ids is not None:
            stmt = stmt.where(Offer.branch_id.in_(list(scope.branch_ids) or [""]))
        durations = [(b - a).total_seconds() for a, b in (await session.execute(stmt)).all() if b]
        return {"hires": len(durations), "median_days": median_days(durations)}

    async def branch_health(self, session: AsyncSession, scope: Scope) -> dict[str, Any]:
        now = clock.now()
        stmt = select(Branch).where(Branch.status == "active")
        if scope.branch_ids is not None:
            stmt = stmt.where(Branch.id.in_(list(scope.branch_ids) or [""]))
        branches = (await session.scalars(stmt)).all()
        ids = [b.id for b in branches]
        shortfall = dict(
            (
                await session.execute(
                    select(Opening.branch_id, func.sum(Opening.headcount - Opening.filled_count))
                    .where(
                        Opening.branch_id.in_(ids or [""]), Opening.status.in_(("open", "paused"))
                    )
                    .group_by(Opening.branch_id)
                )
            ).all()
        )
        live = (
            select(Booking.slot_id)
            .where(Booking.status.in_(("held", "booked", "confirmed")))
            .distinct()
        )
        empty = dict(
            (
                await session.execute(
                    select(Slot.branch_id, func.count())
                    .where(
                        Slot.branch_id.in_(ids or [""]),
                        Slot.status == "open",
                        Slot.starts_at > now,
                        Slot.starts_at < now + timedelta(days=7),
                        Slot.id.not_in(live),
                    )
                    .group_by(Slot.branch_id)
                )
            ).all()
        )
        overdue = dict(
            (
                await session.execute(
                    select(Task.branch_id, func.count())
                    .where(
                        Task.branch_id.in_(ids or [""]), Task.status == "open", Task.due_at < now
                    )
                    .group_by(Task.branch_id)
                )
            ).all()
        )
        managers = (
            await session.execute(
                select(StaffAssignment.scope_id, StaffAssignment.user_id).where(
                    StaffAssignment.scope_kind == "branch",
                    StaffAssignment.role == "manager",
                    StaffAssignment.scope_id.in_(ids or [""]),
                )
            )
        ).all()
        since = now - timedelta(days=7)
        active_users = set(
            (
                await session.scalars(
                    select(Decision.decided_by).where(Decision.decided_at >= since)
                )
            ).all()
        ) | set(
            (await session.scalars(select(Note.author_id).where(Note.created_at >= since))).all()
        )
        inactive: dict[str, list[str]] = {}
        for branch_id, user_id in managers:
            if user_id not in active_users:
                inactive.setdefault(branch_id, []).append(user_id)
        items: list[dict[str, Any]] = [
            {
                "branch_id": b.id,
                "name": b.name,
                "shortfall": int(shortfall.get(b.id, 0) or 0),
                "empty_slots_7d": int(empty.get(b.id, 0)),
                "inactive_managers": sorted(inactive.get(b.id, [])),
                "overdue_tasks": int(overdue.get(b.id, 0)),
            }
            for b in branches
        ]
        items.sort(key=lambda i: (-i["shortfall"], -i["overdue_tasks"], i["name"]))
        return {"items": items}


ANALYTICS: Analytics = PostgresAnalytics()


async def dashboard(session: AsyncSession, branch_ids: frozenset[str] | None) -> dict[str, Any]:
    now = clock.now()
    today = now.astimezone(TEHRAN).date()
    start = datetime.combine(today, time(0), TEHRAN)
    slots = select(Slot).where(
        Slot.starts_at >= start, Slot.starts_at < start + timedelta(days=1), Slot.status == "open"
    )
    if branch_ids is not None:
        slots = slots.where(Slot.branch_id.in_(list(branch_ids) or [""]))
    today_slots = list((await session.scalars(slots.order_by(Slot.starts_at))).all())
    from fori_api.services.scheduling import counts as slot_counts

    counted = await slot_counts(session, [s.id for s in today_slots])
    branch_names: dict[str, str] = {}
    if today_slots:
        branch_names = {
            branch_id: name
            for branch_id, name in (
                await session.execute(
                    select(Branch.id, Branch.name).where(
                        Branch.id.in_({s.branch_id for s in today_slots})
                    )
                )
            ).all()
        }
    openings = select(func.count()).select_from(Opening).where(Opening.status == "open")
    if branch_ids is not None:
        openings = openings.where(Opening.branch_id.in_(list(branch_ids) or [""]))
    tasks = select(func.count()).select_from(Task).where(Task.status == "open", Task.due_at < now)
    if branch_ids is not None:
        tasks = tasks.where(Task.branch_id.in_(list(branch_ids) or [""]))
    return {
        "today": today,
        "open_requisitions": int(
            await session.scalar(
                select(func.count()).select_from(Requisition).where(Requisition.status == "open")
            )
            or 0
        ),
        "open_openings": int(await session.scalar(openings) or 0),
        "overdue_tasks": int(await session.scalar(tasks) or 0),
        "pending_outcomes": int(
            await session.scalar(
                select(func.count())
                .select_from(Application)
                .where(Application.pending_outcome == "ready")
            )
            or 0
        ),
        "offers_ready": int(
            await session.scalar(
                select(func.count()).select_from(Offer).where(Offer.status == "draft")
            )
            or 0
        ),
        "slots": [
            {
                "id": s.id,
                "branch_id": s.branch_id,
                "branch_name": branch_names.get(s.branch_id),
                "kind": s.kind,
                "starts_at": s.starts_at,
                "capacity": s.effective_capacity,
                **counted[s.id],
                "unconfirmed": counted[s.id]["booked"] - counted[s.id]["confirmed"],
            }
            for s in today_slots
        ],
    }
