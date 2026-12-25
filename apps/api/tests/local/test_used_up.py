"""The last place of a plan, asked for twice at the same moment, is given once."""

import asyncio
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import Application
from fori_api.models.hiring import Requisition
from fori_api.models.scheduling import ScheduledMessage
from fori_api.models.work import UsageRecord
from fori_api.platform.models import Entitlements
from fori_api.services import billing, messaging

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


class Plan:
    def __init__(self, **limits: int) -> None:
        self.limits = limits

    async def entitlements(self, _: str) -> Entitlements:
        return Entitlements(plan="fori-start", limits=self.limits, features=[])


async def test_the_last_open_requisition_is_given_once(shop: Any) -> None:
    async with shop.session() as session:
        used = await session.scalar(
            select(func.count()).select_from(Requisition).where(Requisition.status == "open")
        )
    plan: Any = Plan(open_requisitions=used + 1)

    async def open_one(title: str) -> str:
        try:
            async with shop.session() as session:
                await billing.ensure_open_requisition_slot(session, plan, shop.org)
                await asyncio.sleep(0.05)
                session.add(
                    Requisition(
                        id=new_id("req"),
                        tenant_id=shop.org,
                        title=title,
                        employment_type="part_time",
                        pay={},
                        shifts=[],
                        status="open",
                        created_by="admin",
                    )
                )
        except Problem as refused:
            return refused.slug
        return "opened"

    both = await asyncio.gather(open_one("انباردار"), open_one("پیک"))
    assert sorted(both) == ["opened", "plan-limit-reached"]


async def test_the_last_active_branch_is_given_once(shop: Any) -> None:
    plan: Any = Plan(active_branches=1)

    async def use(branch_id: str) -> str:
        try:
            async with shop.session() as session:
                await billing.ensure_active_branch(session, plan, shop.org, branch_id)
                await asyncio.sleep(0.05)
        except Problem as refused:
            return refused.slug
        return "active"

    both = await asyncio.gather(use(shop.branches["here"]), use(shop.branches["far"]))
    assert sorted(both) == ["active", "plan-limit-reached"]
    async with shop.session() as session:
        counted = select(func.count()).select_from(UsageRecord)
        assert await session.scalar(counted.where(UsageRecord.metric == "active_branch")) == 1


async def test_the_last_sms_of_the_month_is_sent_once(shop: Any, app: FastAPI) -> None:
    async with shop.session() as session:
        used = await session.scalar(
            select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
                UsageRecord.metric == "sms"
            )
        )
    sent: list[Any] = []

    class Core(Plan):
        async def org_profile(self, _: str) -> dict[str, Any]:
            return {"name": "فروشگاه‌های رفاه", "verified": True}

        async def notify(self, notification: Any) -> str:
            sent.append(notification)
            await asyncio.sleep(0.05)
            return f"ntf_{len(sent)}"

    core: Any = Core(sms_included=int(used or 0) + 1)
    messages = []
    for name in ("نیلوفر رضایی", "امیر صادقی"):
        application_id = await shop.person(name)
        async with shop.session() as session:
            application = await session.get(Application, application_id)
            messages.append(
                await messaging.queue(
                    session,
                    application=application,
                    kind="review_answer",
                    variables={"answer": "بررسی شد.", "portal_url": "https://fori.example/p"},
                    key=f"review:{application_id}",
                )
            )
    await asyncio.gather(
        *(messaging._process(app.state.sessionmaker, core, m, shop.org) for m in messages)
    )
    assert len(sent) == 1
    async with shop.session() as session:
        states = (
            await session.scalars(
                select(ScheduledMessage.status).where(ScheduledMessage.id.in_(messages))
            )
        ).all()
        counted = await session.scalar(
            select(func.sum(UsageRecord.quantity)).where(UsageRecord.metric == "sms")
        )
    assert sorted(states) == ["sent", "undeliverable"]
    assert counted == int(used or 0) + 1
