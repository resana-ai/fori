"""The branch manager approves applicant-facing text and closes actual call tasks."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.ids import new_id
from fori_api.models import Applicant, Application, Booking, Offer, ScheduledMessage, Slot, Task
from fori_api.services import config, messaging

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def draft(client: AsyncClient, key: Any, application_id: str) -> str:
    result = await client.post(
        f"/v1/applications/{application_id}/offers", json={"shift_key": "morning"}, headers=key()
    )
    assert result.status_code == 201, result.text
    return str(result.json()["id"])


async def test_offer_review_and_delivery(
    client: AsyncClient, key: Any, shop: Any, act: Any, core: Any
) -> None:
    act("manager")
    person = await shop.person("آوا رضایی")
    offer_id = await draft(client, key, person)
    async with shop.session() as session:
        application = await session.get(Application, person)
        applicant = await session.get(Applicant, application.applicant_id)
        applicant.channel_refs = [{"channel": "bale", "chat_id": "private-chat"}]
    listing = await client.get("/v1/offers", params={"ready": True, "application_id": person})
    assert listing.status_code == 200, listing.text
    [item] = listing.json()
    review = item["review"]
    assert "private-chat" not in listing.text
    assert review["notice"] == "fori-local-notice"
    assert review["channels"] == ["sms", "bale"]
    assert "[پیوند اختصاصی]" in review["text"]
    assert "https://" not in review["text"]
    assert item["pay"]["display"] in review["text"]
    act("manager_b")
    assert (
        await client.get("/v1/offers", params={"ready": True, "application_id": person})
    ).json() == []
    act("manager")
    response = await client.post(
        "/v1/offers/send",
        json={
            "expected_count": 1,
            "offer_ids": [offer_id],
            "reviewed": {offer_id: review["revision"]},
            "channels": ["sms"],
        },
        headers=key(),
    )
    assert response.status_code == 200, response.text
    async with shop.session() as session:
        scheduled = await session.scalar(
            select(ScheduledMessage).where(ScheduledMessage.kind == "offer")
        )
        assert scheduled.data["channels"] == ["sms"]
        assert "private-chat" not in str(scheduled.data)
        application = await session.get(Application, person)
        applicant = await session.get(Applicant, application.applicant_id)
        sent = await messaging._deliver(
            session,
            core,
            scheduled,
            application,
            applicant,
            await config.effective(session),
        )
        assert set(sent) == {"sms"}
        actual = core.notices[-1].data["text"]
        assert actual == review["text"].replace(
            "[پیوند اختصاصی]", scheduled.data["variables"]["offer_url"]
        )
        applicant.stopped_channels = ["sms"]
        assert (
            await messaging._deliver(
                session,
                core,
                scheduled,
                application,
                applicant,
                await config.effective(session),
            )
            == {}
        )


@pytest.mark.parametrize(
    "change", ["opt_out", "missing_notice", "terms", "bot_link", "pending_rejection"]
)
async def test_changed_offer_requires_fresh_review_for_the_whole_batch(
    client: AsyncClient, key: Any, shop: Any, act: Any, change: str
) -> None:
    act("manager")
    person = await shop.person("بنفشه")
    first = await draft(client, key, await shop.person("رضا"))
    second = await draft(client, key, person)
    listing = (await client.get("/v1/offers", params={"ready": True})).json()
    reviewed = {r["id"]: r["review"]["revision"] for r in listing}
    async with shop.session() as session:
        application = await session.get(Application, person)
        applicant = await session.get(Applicant, application.applicant_id)
        if change == "terms":
            offer = await session.get(Offer, second)
            offer.version += 1
            offer.response_hours += 12
        elif change == "pending_rejection":
            application.pending_outcome = "queued"
        elif change == "missing_notice":
            application.consent_ref = None
        elif change == "bot_link":
            applicant.channel_refs = [{"channel": "telegram", "chat_id": "test"}]
        else:
            applicant.stopped_channels = ["sms"]
    data = {"expected_count": 2, "offer_ids": [first, second]}
    response = await client.post(
        "/v1/offers/send", json={**data, "reviewed": reviewed}, headers=key()
    )
    assert response.status_code == 409, response.text
    if change in ("missing_notice", "opt_out"):
        assert (await client.post("/v1/offers/send", json=data, headers=key())).status_code == 409
    async with shop.session() as session:
        assert await session.scalar(select(ScheduledMessage.id)) is None
        assert all(o.status == "draft" for o in (await session.scalars(select(Offer))).all())


async def call_queue(shop: Any) -> tuple[str, str, str]:
    person = await shop.person("نیما هاتفی", status="booked")
    slot_id = new_id("slt")
    booking_id = new_id("bkg")
    async with shop.session() as session:
        session.add(
            Slot(
                id=slot_id,
                tenant_id=shop.org,
                branch_id=shop.branches["here"],
                kind="group_interview",
                starts_at=clock.now(),
                duration_min=60,
                capacity=6,
                effective_capacity=6,
            )
        )
        await session.flush()
        session.add(
            Booking(
                id=booking_id,
                tenant_id=shop.org,
                slot_id=slot_id,
                application_id=person,
                status="booked",
                booked_at=clock.now() - timedelta(hours=1),
            )
        )
        await session.flush()
        application = await session.get(Application, person)
        await messaging.flag_call(session, application, booking_id, "failed")
    return slot_id, person, booking_id


async def test_opening_dialler_not_completion_and_scope(
    client: AsyncClient, key: Any, shop: Any, act: Any
) -> None:
    act("manager")
    slot_id, person, booking_id = await call_queue(shop)
    url = f"/v1/slots/{slot_id}/attendance"
    queue = (await client.get(url)).json()
    assert queue["slot"]["call"] == 1
    task_id = queue["rows"][0]["call_task_id"]
    assert task_id
    first_key = key()
    request = await client.post(f"/v1/applications/{person}/call", headers=first_key)
    assert request.headers["cache-control"] == "private, no-store"
    assert request.status_code == 200, request.text
    assert request.json()["expires_in"] == 60
    assert request.json()["tel"].startswith("tel:+")
    assert (await client.get(url)).json()["rows"][0]["call_task_id"] == task_id
    complete = f"/v1/tasks/{task_id}/complete"
    act("manager_b")
    assert (
        await client.post(f"/v1/applications/{person}/call", headers=first_key)
    ).status_code == 403
    assert (await client.post(complete, json={}, headers=key())).status_code == 403
    act("manager")
    result = await client.post(complete, json={"note": "Reached"}, headers=key())
    assert result.status_code == 200
    assert result.json()["status"] == "done", result.text
    again = await client.post(complete, json={"note": "Do not overwrite"}, headers=key())
    assert again.json()["data"]["note"] == "Reached"
    queue = (await client.get(url)).json()
    assert queue["slot"]["call"] == 0
    assert queue["rows"][0]["call_flag"] is False
    assert queue["rows"][0]["call_task_id"] is None
    async with shop.session() as session:
        assert (await session.get(Task, task_id)).completed_by == "manager"
        assert (await session.get(Booking, booking_id)).status == "booked"


async def test_agent_batch_fresh_review_scoped_to_original_channels(
    client: AsyncClient, key: Any, shop: Any, act: Any, tool: Any
) -> None:
    person = await shop.person("مهیار شریفی")
    act("manager")
    offer_id = await draft(client, key, person)
    async with shop.session() as session:
        application = await session.get(Application, person)
        applicant = await session.get(Applicant, application.applicant_id)
        applicant.channel_refs = [{"channel": "bale", "chat_id": "synthetic"}]
    act("manager", agent=True)
    held = await tool(
        "send_offer", idempotency_key="review-agent-one", offer_ids=[offer_id], channels=["sms"]
    )
    assert held["status"] == "pending_approval", held
    path = f"/v1/agent-actions/{held['action_id']}"
    assert (await client.post(f"{path}/approve", json={}, headers=key())).status_code == 403
    act("manager")
    item = (await client.get(path)).json()
    batch_id = item["summary"]["batch_id"]
    act("manager_b")
    denied = await client.post(f"/v1/offer-batches/{batch_id}/discard", headers=key())
    assert denied.status_code == 403
    act("manager")
    params = {"ready": True, "batch_id": batch_id}
    [entry] = (await client.get("/v1/offers", params=params)).json()
    assert entry["review"]["channels"] == ["sms"]
    reviewed = {offer_id: entry["review"]["revision"]}
    async with shop.session() as session:
        row = await session.get(Offer, offer_id)
        row.response_hours += 12
        row.version += 1
    act("reviewer1")
    stale = await client.post(
        f"{path}/approve", json={"reviewed": reviewed, "expected_approvals": 0}, headers=key()
    )
    assert stale.status_code == 409, stale.text
    assert (await client.get(path)).json()["status"] == "pending"
    [current] = (await client.get("/v1/offers", params=params)).json()
    versions = {offer_id: current["review"]["revision"]}
    first = await client.post(
        f"{path}/approve", json={"expected_approvals": 0, "reviewed": versions}, headers=key()
    )
    assert first.json()["status"] == "pending"
    act("reviewer2")
    approved = await client.post(
        f"{path}/approve",
        json={"reviewed": versions, "expected_approvals": 1},
        headers=key(),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "executed", approved.text
    assert (await client.post(f"{path}/approve", json={}, headers=key())).status_code == 409
    async with shop.session() as session:
        queued = (
            await session.scalars(select(ScheduledMessage).where(ScheduledMessage.kind == "offer"))
        ).all()
        assert len(queued) == 1
        assert queued[0].data["channels"] == ["sms"]
