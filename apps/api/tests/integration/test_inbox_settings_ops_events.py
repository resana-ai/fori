"""The branch inbox and tasks, organisation settings and templates, personal preferences and
webhooks, Resana operations with the two-person rule, referral invitations, and every consumed
Core and partner event."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api.db import system_session
from fori_api.events.consumer import handle
from fori_api.events.handlers import HANDLERS
from fori_api.models.candidates import Applicant, Application
from fori_api.models.scheduling import ScheduledMessage
from fori_api.services import messaging
from fori_common.cloudevents import dumps

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

OPS = frozenset({"fori.ops:write"})
REFERRER = frozenset({"fori.referrals:write", "fori.applications:read"})
ADMIN_PHONE = "09127770099"  # the admin's own phone in Resana, for template tests


async def test_the_inbox_and_my_tasks(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    person = await h.apply_to(client, world, phone="09127770001")
    await h.ok(
        await client.post(
            f"/v1/public/applications/{person['candidate_token']}/messages",
            json={"text": "آدرس شعبه کجاست؟", "from_voice": True},
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_manager")
    threads = await h.ok(await client.get("/v1/inbox"))
    assert threads[0]["preview"] == "آدرس شعبه کجاست؟"
    thread_id = threads[0]["id"]
    replied = await h.ok(
        await client.post(
            f"/v1/inbox/{thread_id}/replies", json={"template": "address"}, headers=h.key()
        ),
        201,
    )
    assert replied["status"] == "answered"
    assert [m["direction"] for m in replied["messages"]] == ["in", "out"]
    await h.ok(
        await client.post(
            f"/v1/inbox/{thread_id}/replies", json={"text": "پلاک ۱، طبقه‌ی همکف"}, headers=h.key()
        ),
        201,
    )
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    await h.sms("09127770001", lambda text: "طبقه‌ی همکف" in text)
    answered = await h.ok(
        await client.get("/v1/inbox", params={"status": "answered", "branch_id": world["a"]})
    )
    assert [t["id"] for t in answered] == [thread_id]
    closed = await h.ok(await client.post(f"/v1/inbox/{thread_id}/close", headers=h.key()))
    assert closed["status"] == "closed"
    refused = await client.post(
        f"/v1/inbox/{thread_id}/replies", json={"template": "thanks"}, headers=h.key()
    )
    assert refused.status_code == 409
    full = await h.ok(await client.get(f"/v1/inbox/{thread_id}"))
    assert len(full["messages"]) == 3
    as_user("usr_manager_b")
    assert (await client.get(f"/v1/inbox/{thread_id}")).status_code == 403

    as_user("usr_manager")
    tasks = await h.ok(await client.get("/v1/tasks"))
    post = next(t for t in tasks if t["kind"] == "post_guided")
    snoozed = await h.ok(await client.post(f"/v1/tasks/{post['id']}/snooze", headers=h.key()))
    assert snoozed["status"] == "snoozed"
    assert post["id"] not in {t["id"] for t in await h.ok(await client.get("/v1/tasks"))}
    done = await h.ok(
        await client.post(
            f"/v1/tasks/{post['id']}/complete", json={"note": "در دیوار ثبت شد"}, headers=h.key()
        )
    )
    assert done["data"]["note"] == "در دیوار ثبت شد"
    history = await h.ok(await client.get("/v1/tasks", params={"status": "done"}))
    assert [t["id"] for t in history] == [post["id"]]
    as_user("usr_lead")
    other = await client.post(f"/v1/tasks/{post['id']}/complete", json={}, headers=h.key())
    assert other.status_code == 403


async def test_settings_templates_preferences_and_webhooks(
    people: Any,
    plan: Callable[[str], None],
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    for group, change in (
        ("scheduling", {"hold_minutes": 15, "reschedule_limit": 1}),
        ("retention", {"not_hired_days": 90}),
        ("apply", {"sender_name": "فروشگاه نمونه", "accent": "#aa5500"}),
    ):
        current = await client.get(f"/v1/settings/{group}")
        body = {**(await h.ok(current)), **change}
        assert (await client.put(f"/v1/settings/{group}", json=body)).status_code == 428
        saved = await h.ok(
            await client.put(
                f"/v1/settings/{group}", json=body, headers={"If-Match": current.headers["etag"]}
            )
        )
        for key, value in change.items():
            assert saved[key] == value
        stale = await client.put(
            f"/v1/settings/{group}", json=body, headers={"If-Match": current.headers["etag"]}
        )
        assert stale.status_code == 412
    invalid = await client.put(
        "/v1/settings/scheduling", json={"hold_minutes": 99}, headers={"If-Match": '"2"'}
    )
    assert invalid.status_code == 422

    current = await client.get("/v1/settings/templates")
    templates = await h.ok(current)
    assert "ack" in templates["defaults"]
    extra_var = await client.put(
        "/v1/settings/templates",
        json={"bodies": {"ack": "{sender}: {secret} {portal_url}"}},
        headers={"If-Match": current.headers["etag"]},
    )
    assert extra_var.status_code == 422
    custom = (
        "{sender}: ممنون که درخواست «{title}» را ثبت کردید. پیگیری: {portal_url}\n"
        + templates["defaults"]["ack"].split("\n")[-1]
    )
    saved = await h.ok(
        await client.put(
            "/v1/settings/templates",
            json={"bodies": {"ack": custom}},
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert saved["bodies"]["ack"] == custom
    no_phone = await client.post("/v1/settings/templates/ack/test", headers=h.key())
    if no_phone.status_code == 422:  # the admin has no verified phone in Resana yet
        assert no_phone.json()["type"].endswith("/undeliverable")
        await asyncio.to_thread(
            people.core.verify_phone, people.core.people["usr_admin"], ADMIN_PHONE
        )
    started = time.time()
    tested = await h.ok(await client.post("/v1/settings/templates/ack/test", headers=h.key()))
    assert "فروشگاه نمونه: ممنون" in tested["text"]
    await h.sms(ADMIN_PHONE, lambda text: "فروشگاه نمونه: ممنون" in text, after=started)
    assert (
        await client.post("/v1/settings/templates/nope/test", headers=h.key())
    ).status_code == 404
    applied = await h.apply_to(client, world, phone="09127770010")
    assert applied["status"] == "eligible"

    plan("fori-branch")  # no custom templates, no webhooks
    current = await client.get("/v1/settings/templates")
    paywalled = await client.put(
        "/v1/settings/templates",
        json={"bodies": {"ack": custom}},
        headers={"If-Match": current.headers["etag"]},
    )
    assert paywalled.status_code == 402
    no_hooks = await client.post(
        "/v1/webhooks",
        json={"url": h.HOOK_URL, "events": ["fori.candidate.hired"]},
        headers=h.key(),
    )
    assert no_hooks.status_code == 402
    plan("fori-chain")
    unknown = await client.post(
        "/v1/webhooks",
        json={"url": h.HOOK_URL, "events": ["fori.nope"]},
        headers=h.key(),
    )
    assert unknown.status_code == 422
    hook = await h.ok(
        await client.post(
            "/v1/webhooks",
            json={"url": h.HOOK_URL, "events": ["fori.candidate.hired"]},
            headers=h.key(),
        ),
        201,
    )
    assert [w["id"] for w in await h.ok(await client.get("/v1/webhooks"))] == [hook["id"]]
    assert await h.ok(await client.post(f"/v1/webhooks/{hook['id']}/test", headers=h.key()))
    assert (await client.delete(f"/v1/webhooks/{hook['id']}", headers=h.key())).status_code == 204

    as_user("usr_manager")
    prefs = await h.ok(await client.get("/v1/me/preferences"))
    assert prefs["default_branch_id"] == world["a"]
    denied = await client.put("/v1/me/preferences", json={"default_branch_id": world["b"]})
    assert denied.status_code == 403
    saved_prefs = await h.ok(
        await client.put(
            "/v1/me/preferences",
            json={"default_branch_id": world["a"], "notifications": {"morning_digest": ["email"]}},
        )
    )
    assert saved_prefs["notifications"] == {"morning_digest": ["email"]}
    assert (await h.ok(await client.get("/v1/me/preferences")))["notifications"] == {
        "morning_digest": ["email"]
    }
    as_user("usr_hq")
    assert (await client.get("/v1/settings/scheduling")).status_code == 403


async def test_operations_are_people_with_two_person_rules(
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    people: Any,
    h: Any,
) -> None:
    review = await h.ok(
        await client.post(
            f"/v1/requisitions/{world['requisition_id']}/policy-reviews",
            json={"condition": "فقط بانوان", "legal_basis": "بخش ویژه‌ی بانوان در فروشگاه"},
            headers=h.key(),
        ),
        201,
    )
    reported = await h.ok(
        await client.post(
            "/v1/public/reports",
            json={"slug": world["slug_a"], "reason": "asks_money", "details": "پول ودیعه خواستند"},
            headers=h.key(),
        ),
        201,
    )
    other_report = await h.ok(
        await client.post(
            "/v1/public/reports", json={"slug": world["slug_b"], "reason": "other"}, headers=h.key()
        ),
        201,
    )
    as_user("usr_admin", org=None, scopes=OPS)  # Core gives the staff-only scope to staff only
    not_ops = await client.get("/v1/ops/policy-reviews")
    assert not_ops.status_code == 403
    assert not_ops.json()["code"] == "insufficient_scope"
    # nor to an agent client: Core leaves the scope out, so the token is not even for Fori
    as_user("usr_ops", org=None, scopes=OPS, agent="agent:ops-bot")
    agent = await client.get("/v1/ops/policy-reviews")
    assert agent.status_code == 401
    assert agent.json()["code"] == "invalid_token"
    as_user("usr_ops", org=None, scopes=frozenset())
    assert (await client.get("/v1/ops/policy-reviews")).status_code == 403

    as_user("usr_ops", org=None, scopes=OPS)
    queue = await h.ok(await client.get("/v1/ops/policy-reviews"))
    assert [r["id"] for r in queue] == [review["id"]]
    decided = await h.ok(
        await client.post(
            f"/v1/ops/policy-reviews/{review['id']}/decision",
            json={"decision": "approved", "note": "مستند قانونی کافی است"},
            headers=h.key(),
        )
    )
    assert decided["status"] == "approved"
    again = await client.post(
        f"/v1/ops/policy-reviews/{review['id']}/decision",
        json={"decision": "rejected", "note": "تکرار"},
        headers=h.key(),
    )
    assert again.status_code == 409
    reports = await h.ok(await client.get("/v1/ops/abuse-reports"))
    assert {r["id"] for r in reports} == {reported["report_id"], other_report["report_id"]}
    confirmed = await h.ok(
        await client.post(
            f"/v1/ops/abuse-reports/{reported['report_id']}/resolve",
            json={"action": "confirm", "suspend": True, "note": "تأیید شد"},
            headers=h.key(),
        )
    )
    assert confirmed["action"] == "suspended"
    page = await h.ok(await client.get(f"/v1/public/openings/{world['slug_a']}"))
    assert page["status"] == "closed"
    assert await h.notice(  # the organisation's owners and admins hear of it
        "usr_admin", "fori.opening_suspended", lambda n: n["link"].endswith("/requisitions")
    )
    dismissed = await h.ok(
        await client.post(
            f"/v1/ops/abuse-reports/{other_report['report_id']}/resolve",
            json={"action": "dismiss"},
            headers=h.key(),
        )
    )
    assert dismissed["status"] == "dismissed"
    lifted = await h.ok(
        await client.post(
            f"/v1/ops/openings/{world['openings'][world['a']]}/unsuspend", headers=h.key()
        )
    )
    assert lifted["suspended"] is False
    suspended = await h.ok(
        await client.post(
            f"/v1/ops/openings/{world['openings'][world['b']]}/suspend", headers=h.key()
        )
    )
    assert suspended["suspended"] is True
    missing = await client.post("/v1/ops/openings/opn_nope/suspend", headers=h.key())
    assert missing.status_code == 404

    terms = {
        "version": "fori-lint-local-1",
        "terms": [{"category": "appearance", "pattern": "خوش‌پوش"}],
    }
    proposed = await h.ok(await client.put("/v1/ops/lint-dictionary", json=terms, headers=h.key()))
    assert proposed["status"] == "pending_second_approval"
    same_person = await client.put("/v1/ops/lint-dictionary", json=terms, headers=h.key())
    assert same_person.status_code == 409
    assert same_person.json()["code"] == "two_person_rule"
    as_user("usr_ops2", org=None, scopes=OPS)
    active = await h.ok(await client.put("/v1/ops/lint-dictionary", json=terms, headers=h.key()))
    assert active == {
        "status": "active",
        "version": "fori-lint-local-1",
        "approved_by": [people.uid("usr_ops"), people.uid("usr_ops2")],
    }
    dictionary = await h.ok(await client.get("/v1/ops/lint-dictionary"))
    assert dictionary["active"]["terms"][0]["pattern"] == "خوش‌پوش"

    legal = await h.ok(await client.get("/v1/ops/legal-config"))
    assert legal["approved_by"] == []
    raised = {
        "version": "legal-1405-b",
        "jalali_year": 1405,
        "min_wage": {"monthly": 160_000_000, "daily": 5_333_334, "hourly": 909_091},
    }
    as_user("usr_ops", org=None, scopes=OPS)
    await h.ok(await client.put("/v1/ops/legal-config", json=raised, headers=h.key()))
    as_user("usr_ops2", org=None, scopes=OPS)
    await h.ok(await client.put("/v1/ops/legal-config", json=raised, headers=h.key()))
    assert (await h.ok(await client.get("/v1/ops/legal-config")))["version"] == "legal-1405-b"

    holidays = {"version": "1405-local", "days": [{"date": "2026-11-03", "name": "تعطیلی محلی"}]}
    await h.ok(await client.put("/v1/ops/holidays/1405", json=holidays, headers=h.key()))
    assert (await h.ok(await client.get("/v1/ops/holidays/1405")))["days"] is None
    as_user("usr_ops", org=None, scopes=OPS)
    approved = await h.ok(await client.put("/v1/ops/holidays/1405", json=holidays, headers=h.key()))
    assert approved["status"] == "active"
    assert (await h.ok(await client.get("/v1/ops/holidays/1405")))["days"][0][
        "name"
    ] == "تعطیلی محلی"

    as_user("usr_admin")
    calendar = await h.ok(await client.get("/v1/calendar/holidays", params={"year": 1405}))
    assert [d["date"] for d in calendar["days"]] == ["2026-11-03"]
    flagged = await h.ok(
        await client.post(
            f"/v1/requisitions/{world['requisition_id']}/lint",
            json={"title": "فروشنده‌ی خوش‌پوش"},
            headers=h.key(),
        )
    )
    assert flagged["blocking"] == 1
    draft = await h.ok(
        await client.post(
            "/v1/requisitions",
            json={
                "title": "صندوقدار",
                "employment_type": "full_time",
                "pay": {"min": 150_000_000, "period": "monthly", "insurance": True},
                "shifts": [{"name": "صبح", "weekdays": [0, 1], "start": "07:00", "end": "15:00"}],
                "allocations": [{"branch_id": world["b"], "headcount": 1}],
            },
            headers=h.key(),
        ),
        201,
    )
    below = await client.post(f"/v1/requisitions/{draft['id']}/open", headers=h.key())
    assert below.status_code == 422
    assert below.json()["minimum"]["amount"] == 160_000_000


async def test_referral_invitations(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user(
        "usr_admin", scopes=REFERRER
    )  # HQ invites (Moaref's service needs Core's cross-product tokens)
    invite = await h.ok(
        await client.post(
            "/v1/referrals",
            json={
                "requisition_id": world["requisition_id"],
                "branch_id": world["a"],
                "referral_ref": "mrf_ref_0001",
                "phone": "09127770020",
            },
            headers=h.key(),
        ),
        201,
    )
    assert invite["status"] == "sent"
    same = await h.ok(
        await client.post(
            "/v1/referrals",
            json={"requisition_id": world["requisition_id"], "referral_ref": "mrf_ref_0001"},
            headers=h.key(),
        ),
        201,
    )
    assert same["id"] == invite["id"]
    await h.sms("09127770020", lambda text: invite["link"] in text)
    resolved = await h.ok(await client.get(f"/v1/public/tracking/{invite['tracking_code']}"))
    assert (resolved["channel"], resolved["slug"]) == ("referral", world["slug_a"])
    as_user("usr_admin")
    applied = await h.apply_to(
        client, world, phone="09127770020", tracking_code=invite["tracking_code"]
    )
    detail = await h.ok(await client.get(f"/v1/applications/{applied['application_id']}"))
    assert detail["source_channel"] == "referral"
    as_user("usr_admin", scopes=REFERRER)
    status = await h.ok(await client.get(f"/v1/referrals/{invite['id']}"))
    assert (status["status"], status["application_id"]) == ("applied", applied["application_id"])
    as_user("usr_admin")
    await h.ok(
        await client.post(f"/v1/openings/{world['openings'][world['b']]}/close", headers=h.key())
    )
    as_user("usr_admin", scopes=REFERRER)
    closed_branch = await client.post(
        "/v1/referrals",
        json={
            "requisition_id": world["requisition_id"],
            "branch_id": world["b"],
            "referral_ref": "mrf_ref_0002",
        },
        headers=h.key(),
    )
    assert closed_branch.status_code == 410
    as_user("usr_admin")
    await h.ok(
        await client.post(f"/v1/requisitions/{world['requisition_id']}/close", headers=h.key())
    )
    as_user("usr_admin", scopes=REFERRER)
    closed = await client.post(
        "/v1/referrals",
        json={"requisition_id": world["requisition_id"], "referral_ref": "mrf_ref_0003"},
        headers=h.key(),
    )
    assert closed.status_code == 410


async def test_core_events_change_what_they_should_once(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    """Events Core really publishes on the bus, handed to Fori's consumer."""
    sessionmaker = app.state.sessionmaker
    result = await h.apply_to(client, world, phone=h.PHONE)
    token = result["candidate_token"]
    slot = next(s for s in result["slots"] if s["branch_id"] == world["a"])
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=h.key(),
        )
    )
    await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"hold_token": held["hold_token"]},
            headers=h.key(),
        )
    )
    await messaging.dispatch_due(sessionmaker, app.state.platform)
    async with system_session(sessionmaker) as session:
        sent = (
            await session.scalars(select(ScheduledMessage).where(ScheduledMessage.kind == "booked"))
        ).one()
        provider_id = sent.data["sent"]["sms"]

    # Core delivered the SMS (its gateway accepted it) and says so on the bus; a second
    # delivery of the same event changes nothing
    delivered = await h.deliver(
        app, "core.message.delivered", lambda e: e["data"]["message_id"] == provider_id
    )
    assert not await handle(sessionmaker, app.state.platform, HANDLERS, dumps(delivered)), (
        "an event is handled once"
    )
    # the applicant answers the booking SMS; the carrier hands it to Core, Core announces it
    await asyncio.to_thread(people.core.sms_reply, h.e164(h.PHONE), "سلام، آدرس کجاست؟")
    await h.deliver(
        app, "core.message.received", lambda e: e["data"].get("in_reply_to") == provider_id
    )
    as_user("usr_manager")
    assert (await h.ok(await client.get("/v1/inbox")))[0]["preview"] == "سلام، آدرس کجاست؟"

    # «لغو» to the same number: Core suppresses it and names the message the person answered
    await asyncio.to_thread(people.core.sms_reply, h.e164(h.PHONE), "لغو")
    await h.deliver(
        app,
        "core.contact.unsubscribed",
        lambda e: e["data"].get("message_id") == provider_id,
    )
    async with system_session(sessionmaker) as session:
        application = await session.get(Application, result["application_id"])
        assert application is not None
        applicant = await session.get(Applicant, application.applicant_id)
        assert applicant is not None
        assert "sms" in applicant.stopped_channels

    # the test chain is a verified company: Resana's job board took the opening, and Core's
    # core.job.published makes the channel live
    as_user("usr_admin")
    opening_id = world["openings"][world["a"]]
    published = await h.deliver(
        app, "core.job.published", lambda e: e["data"].get("external_id") == opening_id
    )
    publications = await h.ok(await client.get(f"/v1/openings/{opening_id}/publications"))
    resana = next(p for p in publications if p["channel"] == "resana")
    assert resana["status"] == "live", resana
    assert published["data"]["url"]
    assert resana["external_url"] == published["data"]["url"], "the job's page on Resana"
