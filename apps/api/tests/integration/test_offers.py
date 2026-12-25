"""Job offers: templates and drafts, a reviewed list sent only by a person allowed by the offer
policy (step-up above 20), the applicant's one-tap answer on a verified device, withdrawal, one
extension, expiry, day one, over-filling, batches and the hand-over package for HR."""

import asyncio
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from fori_api import clock
from fori_api.jobs import JobContext
from fori_api.jobs import offers as offers_job
from fori_api.services import messaging
from fori_api.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def drafted(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any, phone: str
) -> dict[str, Any]:
    person = await h.interviewed(client, as_user, world, phone, name=f"نفر {phone[-2:]}")
    as_user("usr_manager")
    decision = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/decisions", json={"type": "offer"}, headers=h.key()
        ),
        201,
    )
    return {**person, "offer_id": decision["draft_offer_id"], "phone": phone}


async def send(client: AsyncClient, h: Any, offer_ids: list[str], **extra: Any) -> Any:
    return await client.post(
        "/v1/offers/send",
        json={"offer_ids": offer_ids, "expected_count": len(offer_ids), **extra},
        headers=h.key(),
    )


async def device(client: AsyncClient, h: Any, token: str, phone: str) -> dict[str, str]:
    proof = await h.verified_phone(client, phone)
    issued = await h.ok(
        await client.post(
            f"/v1/public/device-verifications?token={token}",
            json={"otp_verification": proof},
            headers=h.key(),
        ),
        201,
    )
    return {"X-Fori-Device": issued["device_token"]}


async def offer_token(app: Any, h: Any, phone: str) -> str:
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    return str(h.sent_link(phone, "/o/"))


async def test_templates_drafts_and_editing_a_draft(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    template = await h.ok(
        await client.post(
            "/v1/offer-templates",
            json={
                "name": "پاره‌وقت فروشگاه",
                "contract_type": "part_time",
                "response_hours": 24,
                "is_default": True,
            },
            headers=h.key(),
        ),
        201,
    )
    second = await h.ok(
        await client.post(
            "/v1/offer-templates",
            json={"name": "تمام‌وقت", "contract_type": "full_time", "is_default": True},
            headers=h.key(),
        ),
        201,
    )
    listed = await h.ok(await client.get("/v1/offer-templates"))
    assert [t["is_default"] for t in listed if t["id"] == template["id"]] == [False]
    restored = await h.ok(
        await client.patch(
            f"/v1/offer-templates/{template['id']}",
            json={"is_default": True},
            headers={"If-Match": f'"{template["version"]}"'},
        )
    )
    assert restored["is_default"] is True
    assert (
        await client.patch(f"/v1/offer-templates/{second['id']}", json={"name": "x y"})
    ).status_code == 428

    person = await drafted(client, as_user, world, h, "09124440001")
    offer = await h.ok(await client.get(f"/v1/offers/{person['offer_id']}"))
    assert (offer["status"], offer["response_hours"], offer["contract_type"]) == (
        "draft",
        24,
        "part_time",
    )
    assert offer["applicant"]["phone_last4"] == "0001"
    again = await client.post(f"/v1/applications/{person['id']}/offers", json={}, headers=h.key())
    assert again.status_code == 409
    etag = f'"{offer["version"]}"'
    unknown = await client.patch(
        f"/v1/offers/{offer['id']}", json={"shift_key": "night"}, headers={"If-Match": etag}
    )
    assert unknown.status_code == 422
    past = await client.patch(
        f"/v1/offers/{offer['id']}", json={"start_date": "2026-10-01"}, headers={"If-Match": etag}
    )
    assert past.status_code == 422
    edited = await h.ok(
        await client.patch(
            f"/v1/offers/{offer['id']}",
            json={
                "shift_key": "evening",
                "pay": {"min": 160_000_000, "period": "monthly", "insurance": True},
                "start_date": "2026-11-10",
                "response_hours": 72,
                "contract_type": "full_time",
            },
            headers={"If-Match": etag},
        )
    )
    assert edited["shift"]["key"] == "evening"
    assert edited["pay"]["display"].startswith("۱۶٬۰۰۰٬۰۰۰")
    assert edited["start_display"]
    pdf = await h.ok(await client.get(f"/v1/offers/{offer['id']}/pdf"))
    assert pdf["file_id"]
    ready = await h.ok(await client.get("/v1/offers", params={"ready": True}))
    assert [o["id"] for o in ready] == [offer["id"]]
    drafts = await h.ok(
        await client.get("/v1/offers", params={"status": "draft", "branch_id": world["a"]})
    )
    assert len(drafts) == 1
    withdrawn = await h.ok(await client.post(f"/v1/offers/{offer['id']}/withdraw", headers=h.key()))
    assert withdrawn["status"] == "withdrawn"
    fresh = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/offers",
            json={"template_id": second["id"], "shift_key": "morning"},
            headers=h.key(),
        ),
        201,
    )
    assert fresh["contract_type"] == "full_time"
    not_draft = await client.patch(
        f"/v1/offers/{offer['id']}",
        json={"response_hours": 24},
        headers={"If-Match": f'"{withdrawn["version"]}"'},
    )
    assert not_draft.status_code == 409


async def test_only_a_person_in_policy_sends_exactly_the_reviewed_list(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    one = await drafted(client, as_user, world, h, "09124440010")
    two = await drafted(client, as_user, world, h, "09124440011")
    ids = [one["offer_id"], two["offer_id"]]
    as_user("usr_manager", agent="agent:niroo")
    by_agent = await send(client, h, ids)
    assert by_agent.status_code == 403
    assert by_agent.json()["code"] == "human_action_required"
    as_user("usr_manager")
    changed = await client.post(
        "/v1/offers/send", json={"offer_ids": ids, "expected_count": 3}, headers=h.key()
    )
    assert changed.status_code == 409
    assert changed.json()["code"] == "list_changed"
    as_user("usr_manager_b")
    other_branch = await send(client, h, ids)
    assert other_branch.status_code == 403

    as_user("usr_admin")
    current = await client.get("/v1/settings/offer-policy")
    await h.ok(
        await client.put(
            "/v1/settings/offer-policy",
            json={"sender": "hq_only"},
            headers={"If-Match": current.headers["etag"]},
        )
    )
    as_user("usr_manager")
    assert await h.ok(await client.get("/v1/offers", params={"ready": True})) == []
    denied = await send(client, h, ids)
    assert denied.status_code == 403
    assert denied.json()["code"] == "offer_policy_denied"
    as_user("usr_hq")
    sent = await h.ok(await send(client, h, ids, channels=["sms", "bale"]))
    assert [s["status"] for s in sent["sent"]] == ["sent", "sent"]
    twice = await h.ok(await send(client, h, ids[:1]))
    assert twice["skipped"][0]["status"] == "sent"
    token = await offer_token(app, h, one["phone"])
    await h.sms(one["phone"], lambda text: f"/o/{token}" in text and "پول" in text)

    as_user("usr_hq")  # a long list: Resana texts or e-mails the sender a code first
    asked_at = time.time()
    unknown = await client.post(
        "/v1/offers/send",
        json={"offer_ids": [f"ofr_{i}" for i in range(21)], "expected_count": 21},
        headers=h.key(),
    )
    assert unknown.status_code == 403
    step_up = unknown.json()
    assert step_up["code"] == "step_up_required"
    sender = people.core.people["usr_hq"]
    code = await asyncio.to_thread(
        people.core.mail_to, sender.email, after=asked_at, pattern=r"\b(\d{6})\b"
    )
    wrong_code = await client.post(
        "/v1/offers/send",
        json={
            "offer_ids": [f"ofr_{i}" for i in range(21)],
            "expected_count": 21,
            "step_up_otp_id": step_up["step_up_otp_id"],
            "step_up_code": "000000",
        },
        headers=h.key(),
    )
    assert wrong_code.status_code == 422
    verified = await client.post(
        "/v1/offers/send",
        json={
            "offer_ids": [f"ofr_{i}" for i in range(21)],
            "expected_count": 21,
            "step_up_otp_id": step_up["step_up_otp_id"],
            "step_up_code": code,
        },
        headers=h.key(),
    )
    assert verified.status_code == 409, "the code passed; the list does not exist"
    assert token


async def test_the_applicant_answers_on_a_verified_device(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    keeps = await drafted(client, as_user, world, h, "09124440020")
    declines = await drafted(client, as_user, world, h, "09124440021")
    as_user("usr_manager")
    await h.ok(await send(client, h, [keeps["offer_id"], declines["offer_id"]]))
    token = await offer_token(app, h, declines["phone"])
    no_device = await client.get(f"/v1/public/offers/{token}")
    assert no_device.status_code == 403
    assert no_device.json()["code"] == "device_verification_required"
    wrong_phone = await client.post(
        f"/v1/public/device-verifications?token={token}",
        json={"otp_verification": await h.verified_phone(client, "09124440099")},
        headers=h.key(),
    )
    assert wrong_phone.status_code == 403
    headers = await device(client, h, token, declines["phone"])
    view = await h.ok(await client.get(f"/v1/public/offers/{token}", headers=headers))
    assert view["applicant"] is None, "no staff fields for the applicant"
    declined = await h.ok(
        await client.post(
            f"/v1/public/offers/{token}/decline",
            json={"reason": "مسیر دور است"},
            headers={**headers, **h.key()},
        )
    )
    assert declined["status"] == "declined"
    late = await client.post(f"/v1/public/offers/{token}/accept", headers={**headers, **h.key()})
    assert late.status_code == 409
    detail = await h.ok(await client.get(f"/v1/applications/{declines['id']}"))
    assert detail["status"] == "on_hold"
    assert detail["offer"]["decline_reason"] == "مسیر دور است"

    keep_token = await offer_token(app, h, keeps["phone"])
    keep_headers = await device(client, h, keep_token, keeps["phone"])
    accepted = await h.ok(
        await client.post(
            f"/v1/public/offers/{keep_token}/accept", headers={**keep_headers, **h.key()}
        )
    )
    assert accepted["status"] == "accepted"
    again = await h.ok(
        await client.post(
            f"/v1/public/offers/{keep_token}/accept", headers={**keep_headers, **h.key()}
        )
    )
    assert again == {"status": "accepted"}
    no_start = await h.ok(
        await client.post(f"/v1/offers/{keeps['offer_id']}/no-start", headers=h.key())
    )
    assert no_start["start_status"] == "no_start"
    twice = await client.post(f"/v1/offers/{keeps['offer_id']}/confirm-start", headers=h.key())
    assert twice.status_code == 409
    as_user("usr_admin")
    tasks = await h.ok(await client.get("/v1/tasks"))
    assert any(t["kind"] == "reopen_headcount" for t in tasks)


async def test_withdrawal_extension_and_expiry(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    withdrawn = await drafted(client, as_user, world, h, "09124440030")
    expiring = await drafted(client, as_user, world, h, "09124440031")
    as_user("usr_manager")
    await h.ok(await send(client, h, [withdrawn["offer_id"], expiring["offer_id"]]))
    pulled = await h.ok(
        await client.post(f"/v1/offers/{withdrawn['offer_id']}/withdraw", headers=h.key())
    )
    assert pulled["status"] == "withdrawn"
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    await h.sms(withdrawn["phone"], lambda text: "/me/" in text)
    not_sent = await client.post(
        f"/v1/offers/{withdrawn['offer_id']}/extend", json={}, headers=h.key()
    )
    assert not_sent.status_code == 409

    before = await h.ok(await client.get(f"/v1/offers/{expiring['offer_id']}"))
    extended = await h.ok(
        await client.post(
            f"/v1/offers/{expiring['offer_id']}/extend", json={"hours": 24}, headers=h.key()
        )
    )
    assert extended["extended"] is True
    assert extended["expires_at"] > before["expires_at"]
    once = await client.post(f"/v1/offers/{expiring['offer_id']}/extend", json={}, headers=h.key())
    assert once.status_code == 409

    clock.travel(timedelta(hours=73))
    ctx = JobContext(get_settings(), app.state.sessionmaker, app.state.platform)
    assert await offers_job.job(ctx) == 1
    expired = await h.ok(await client.get(f"/v1/offers/{expiring['offer_id']}"))
    assert expired["status"] == "expired"
    assert await h.notice("usr_manager", "fori.offer_expired")
    detail = await h.ok(await client.get(f"/v1/applications/{expiring['id']}"))
    assert detail["status"] == "on_hold"
    assert await offers_job.job(ctx) == 0


async def test_over_filling_a_share_makes_a_task_and_hires_reach_hr_with_a_grant(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    first = await drafted(client, as_user, world, h, "09124440040")
    second = await drafted(client, as_user, world, h, "09124440041")
    as_user("usr_manager")
    await h.ok(await send(client, h, [first["offer_id"], second["offer_id"]]))
    for person in (first, second):
        token = await offer_token(app, h, person["phone"])
        headers = await device(client, h, token, person["phone"])
        await h.ok(
            await client.post(f"/v1/public/offers/{token}/accept", headers={**headers, **h.key()})
        )
    as_user("usr_admin")
    tasks = await h.ok(await client.get("/v1/tasks"))
    assert any(t["kind"] == "resolve_conflict" for t in tasks), "over-filled share → HQ task"
    hires = await h.ok(
        await client.get("/v1/hires", params={"from": "2026-11-01", "branch_id": world["a"]})
    )
    assert {x["application_id"] for x in hires} == {first["id"], second["id"]}

    package = await h.ok(await client.get(f"/v1/hires/{first['id']}"))
    assert package["phone"] == h.e164(first["phone"])
    assert package["grant_id"], "Core holds the applicant's consent to the hand-over"

    # the consent is revoked in Core: Fori hears it from the bus and drops the grant
    await app.state.platform.revoke_grant(package["grant_id"])
    await h.deliver(
        app, "core.consent.revoked", lambda e: e["data"]["grant_id"] == package["grant_id"]
    )
    after = await h.ok(await client.get(f"/v1/hires/{first['id']}"))
    assert after["grant_id"] is None, "HQ still sees the hire; nothing travels without the grant"
    as_user("usr_admin")
    not_hired = await client.get(f"/v1/hires/{world['requisition_id']}")
    assert not_hired.status_code == 404


async def test_batches_can_be_reviewed_and_discarded(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    from fori_api.db import tenant_session
    from fori_api.ids import new_id
    from fori_api.models.decisions import OfferBatch

    person = await drafted(client, as_user, world, h, "09124440050")
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        batch = OfferBatch(
            id=new_id("ofb"),
            tenant_id=people.org("org_test"),
            offer_ids=[person["offer_id"]],
            channels=["sms"],
            created_by_type="agent",
            created_by_id=people.uid("usr_manager"),
            agent="agent:niroo",
        )
        session.add(batch)
    view = await h.ok(await client.get(f"/v1/offer-batches/{batch.id}"))
    assert view["created_by"]["agent"] == "agent:niroo"
    assert (view["expected_count"], view["step_up_required"]) == (1, False)
    listed = await h.ok(await client.get("/v1/offers", params={"batch_id": batch.id}))
    assert [o["id"] for o in listed] == [person["offer_id"]]
    mismatch = await client.post(
        "/v1/offers/send",
        json={
            "offer_ids": [person["offer_id"], "ofr_x"],
            "expected_count": 2,
            "batch_id": batch.id,
        },
        headers=h.key(),
    )
    assert mismatch.status_code == 409
    discarded = await h.ok(
        await client.post(f"/v1/offer-batches/{batch.id}/discard", headers=h.key())
    )
    assert discarded["status"] == "discarded"
    again = await client.post(f"/v1/offer-batches/{batch.id}/discard", headers=h.key())
    assert again.status_code == 409
    stale = await client.post(
        "/v1/offers/send",
        json={"offer_ids": [person["offer_id"]], "expected_count": 1, "batch_id": batch.id},
        headers=h.key(),
    )
    assert stale.status_code == 409
