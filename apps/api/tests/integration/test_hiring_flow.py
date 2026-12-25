"""The MVP journey end to end (spec §11 acceptance): branches → requisition → publishing → apply
with OTP → instant verdicts and slots → hold and booking → reminders → check-in → decision →
documents → offer sent by a person → accepted → hired → day one — with the events it emits."""

import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.db import system_session
from fori_api.models.platform import OutboxEvent
from fori_api.services import messaging
from fori_common.cloudevents import loads

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def events(app: Any, kind: str) -> list[dict[str, Any]]:
    async with system_session(app.state.sessionmaker) as session:
        rows = (await session.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at))).all()
    return [e for e in (loads(r.payload) for r in rows) if e["type"] == kind]


async def test_full_hiring_journey(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    started = time.time()
    requisition = world["requisition"]
    assert requisition["status"] == "open"
    assert requisition["pay"]["display"] == "۱۵٬۰۰۰٬۰۰۰ تا ۱۸٬۰۰۰٬۰۰۰ تومان ماهانه، با بیمه"
    published = await events(app, "fori.job.published")
    assert {e["data"]["branch_id"] for e in published} == {world["a"], world["b"]}
    assert all("title" not in e["data"] for e in published)  # ids only

    # channels: Resana published, company channel posted, guided manual waits for a person
    opening = await h.ok(await client.get(f"/v1/openings/{world['openings'][world['a']]}"))
    by_channel = {p["channel"]: p for p in opening["publications"]}
    assert by_channel["resana"]["status"] == "published"
    # no company Bale/Telegram channel is connected in Core: that channel says so, others go on
    assert by_channel["own_channel"]["status"] == "unavailable"
    assert by_channel["guided_manual"]["status"] == "awaiting_manual"
    assert by_channel["qr"]["status"] == "live"
    as_user("usr_manager")  # the guided pack lands in the branch manager's «کارهای من»
    tasks = await h.ok(await client.get("/v1/tasks"))
    assert any(t["kind"] == "post_guided" for t in tasks)
    as_user("usr_admin")
    pack = await h.ok(
        await client.get(f"/v1/publications/{by_channel['guided_manual']['id']}/guided-pack")
    )
    assert pack["tracking_code"] in pack["short_link"]
    assert "صادقیه" in pack["body"]

    # public ad page and QR landing
    page = await h.ok(await client.get(f"/v1/public/openings/{world['slug_a']}"))
    assert page["status"] == "open"
    assert page["job_posting"]["@type"] == "JobPosting"
    assert any(r["type"] == "legal_min_age" for r in page["rules"])
    assert page["questions"]["ask_shift_count"] is True
    landing = await h.ok(
        await client.get(
            f"/v1/public/branches/{world['branches']['SDG-01']['public_code']}/openings"
        )
    )
    assert landing["openings"][0]["slug"] == world["slug_a"]

    # apply from the QR poster: source attributed through the tracking code
    result = await h.apply_to(client, world, tracking_code=by_channel["qr"]["tracking_code"])
    assert result["status"] == "eligible"
    assert [v["result"] for v in result["verdicts"]] == ["eligible", "eligible"]
    assert result["slots"], "free slots come back with the verdict"
    received = await events(app, "fori.application.received")
    assert received[-1]["data"]["eligibility"] == "eligible"
    assert received[-1]["data"]["source"]["channel"] == "qr"
    token = result["candidate_token"]

    # hold, then confirm
    slot = next(s for s in result["slots"] if s["branch_id"] == world["a"])
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=h.key(),
        )
    )
    assert held["status"] == "held"
    booked = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"hold_token": held["hold_token"]},
            headers=h.key(),
        )
    )
    assert booked["status"] == "booked"
    code = booked["checkin_code"]
    assert len(code) == 4
    assert booked["links"]["confirm"].startswith("https://fori.resana.ai/c/")
    assert (await events(app, "fori.interview.booked"))[-1]["data"]["slot_id"] == slot["slot_id"]

    # the booking SMS goes out from the queue through Core, with the anti-fraud line
    outcomes = await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    assert outcomes.get("sent", 0) >= 2  # receipt + booking
    await h.sms(h.PHONE, lambda text: code in text and "پول" in text, after=started)

    # the 24-hour check: «coming»
    confirm_token = booked["links"]["confirm"].rsplit("/", 1)[1]
    confirmed = await h.ok(
        await client.post(
            f"/v1/public/bookings/{confirm_token}/confirm",
            json={"answer": "coming"},
            headers=h.key(),
        )
    )
    assert confirmed["status"] == "confirmed"

    # interview day: the shift lead checks the person in with the code
    clock.travel(timedelta(days=(await _days_until(slot))))
    as_user("usr_lead")
    attendance = await h.ok(await client.get(f"/v1/slots/{slot['slot_id']}/attendance"))
    assert attendance["rows"][0]["first_name"] == "مهدیس"
    assert "•••" in attendance["rows"][0]["phone_masked"]
    checked = await h.ok(
        await client.post(
            f"/v1/slots/{slot['slot_id']}/check-in", json={"code": code}, headers=h.key()
        )
    )
    assert checked["status"] == "attended"

    # the branch manager decides «offer»: a draft lands in «ready to send»
    as_user("usr_manager")
    application_id = result["application_id"]
    decision = await h.ok(
        await client.post(
            f"/v1/applications/{application_id}/decisions", json={"type": "offer"}, headers=h.key()
        ),
        201,
    )
    assert decision["draft_offer_id"]

    # documents only after the decision, only from the declared list
    request = await h.ok(
        await client.post(
            f"/v1/applications/{application_id}/document-requests",
            json={"doc_types": ["health_card"]},
            headers=h.key(),
        ),
        201,
    )
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    doc_token = h.sent_link(h.PHONE, "/d/", after=started)
    denied = await client.get(f"/v1/public/document-requests/{doc_token}")
    assert denied.status_code == 403
    assert denied.json()["code"] == "device_verification_required"
    proof = await h.verified_phone(client)
    device = await h.ok(
        await client.post(
            f"/v1/public/device-verifications?token={doc_token}",
            json={"otp_verification": proof},
            headers=h.key(),
        ),
        201,
    )
    headers = {"X-Fori-Device": device["device_token"]}
    docs = await h.ok(
        await client.get(f"/v1/public/document-requests/{doc_token}", headers=headers)
    )
    item = docs["items"][0]
    upload = await h.ok(
        await client.post(
            f"/v1/public/document-requests/{doc_token}/files",
            json={
                "item_id": item["item_id"],
                "filename": "card.jpg",
                "content_type": "image/jpeg",
                "size": 5,
            },
            headers={**headers, **h.key()},
        ),
        201,
    )
    put = await h.upload(upload["upload_url"], h.JPEG, "image/jpeg")
    assert put.status_code == 204
    await h.deliver(app, "core.file.scanned", lambda e: e["data"]["file_id"] == upload["file_id"])
    queue = await h.ok(await client.get("/v1/document-requests"))
    ready = next(r for r in queue if r["id"] == request["id"])
    assert ready["items"][0]["status"] == "ready_for_review"
    view = await h.ok(
        await client.get(
            f"/v1/document-requests/{request['id']}/items/{item['item_id']}/view",
            params={"file_id": ready["items"][0]["files"][0]["file_id"]},
        )
    )
    assert (await h.download(view["url"])).content == h.JPEG  # a short-lived link Core signed
    reviewed = await h.ok(
        await client.patch(
            f"/v1/document-requests/{request['id']}/items/{item['item_id']}",
            json={"action": "accept", "expiry_date": "2027-06-01"},
        )
    )
    assert reviewed["status"] == "complete"

    # a person sends the offer (the list they reviewed, exactly)
    offer_id = decision["draft_offer_id"]
    sent = await h.ok(
        await client.post(
            "/v1/offers/send",
            json={"offer_ids": [offer_id], "channels": ["sms"], "expected_count": 1},
            headers=h.key(),
        )
    )
    assert sent["sent"][0]["status"] == "sent"
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    offer_token = h.sent_link(h.PHONE, "/o/", after=started)
    proof = await h.verified_phone(client)
    device = await h.ok(
        await client.post(
            f"/v1/public/device-verifications?token={offer_token}",
            json={"otp_verification": proof},
            headers=h.key(),
        ),
        201,
    )
    headers = {"X-Fori-Device": device["device_token"]}
    offer = await h.ok(await client.get(f"/v1/public/offers/{offer_token}", headers=headers))
    assert offer["pay"]["display"].endswith("با بیمه")
    accepted = await h.ok(
        await client.post(f"/v1/public/offers/{offer_token}/accept", headers={**headers, **h.key()})
    )
    assert accepted["status"] == "accepted"
    hired = await events(app, "fori.candidate.hired")
    assert hired[-1]["data"]["application_id"] == application_id
    assert "pay" not in hired[-1]["data"]

    # the branch's share (1) is filled: the opening closes in every channel
    closed = await events(app, "fori.job.closed")
    assert closed[-1]["data"]["reason"] == "filled"
    as_user("usr_admin")
    opening = await h.ok(await client.get(f"/v1/openings/{world['openings'][world['a']]}"))
    assert opening["status"] == "filled"
    assert opening["filled_count"] == 1

    # day one
    as_user("usr_manager")
    started = await h.ok(await client.post(f"/v1/offers/{offer_id}/confirm-start", headers=h.key()))
    assert started["start_status"] == "started"
    assert (await events(app, "fori.candidate.started"))[-1]["data"]["outcome"] == "started"

    # HR hand-over package (admin) and the funnel counts the journey
    as_user("usr_admin")
    package = await h.ok(await client.get(f"/v1/hires/{application_id}"))
    assert package["name"] == "مهدیس رضایی"
    assert package["documents"][0]["doc_type"] == "health_card"
    funnel = await h.ok(await client.get("/v1/reports/funnel", params={"branch_id": world["a"]}))
    assert funnel["stages"]["applied"] == 1
    assert funnel["stages"]["started"] == 1


async def _days_until(slot: dict[str, Any]) -> float:
    from datetime import datetime

    starts = datetime.fromisoformat(slot["starts_at"])
    return (starts - clock.now()).total_seconds() / 86400 + 5 / (24 * 60)
