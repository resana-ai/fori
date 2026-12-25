"""The public API as fori-apply and fori-bot use it: OTP and its limits, apply sessions, verdicts
and fixing an answer, the applicant portal (pool, self-identification, human review, «talk to a
person», withdrawal), my data (export and erasure, also through Core's DSR event), abuse reports,
tracking codes and funnel beacons, and the bot's service token."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.db import system_session
from fori_api.models.candidates import Applicant
from fori_api.models.hiring import Publication
from fori_api.services import messaging

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_otp_accepts_only_iranian_mobiles_and_is_rate_limited(
    client: AsyncClient, h: Any
) -> None:
    foreign = await client.post("/v1/public/otp", json={"phone": "+447700900123"})
    assert foreign.status_code == 422
    assert foreign.json()["code"] == "not_iranian_mobile"
    garbage = await client.post("/v1/public/otp", json={"phone": "0912-abc-defg"})
    assert garbage.status_code == 422
    phone = "09121110000"
    otp = await h.ok(
        await client.post("/v1/public/otp", json={"phone": phone}, headers=h.ip_of(phone)), 201
    )
    assert otp["destination_masked"].endswith("0000") or "•" in otp["destination_masked"]
    wrong = await client.post(
        "/v1/public/otp/verify", json={"otp_id": otp["otp_id"], "code": "۰۰۰۰۰۰"}
    )
    assert wrong.status_code == 422
    assert wrong.json()["code"] == "otp_invalid"
    clock.travel(timedelta(minutes=3))
    expired = await client.post(
        "/v1/public/otp/verify", json={"otp_id": otp["otp_id"], "code": "۱۲۳۴۵۶"}
    )
    assert expired.status_code == 422
    for _ in range(2):
        await h.ok(
            await client.post("/v1/public/otp", json={"phone": phone}, headers=h.ip_of(phone)),
            201,
        )
    fourth = await client.post("/v1/public/otp", json={"phone": phone}, headers=h.ip_of(phone))
    assert fourth.status_code == 429
    assert fourth.json()["code"] == "otp_rate_limited"
    assert "retry-after" in {k.lower() for k in fourth.headers} or fourth.json()["retry_after"]


async def test_ops_can_block_a_prefix(
    client: AsyncClient, as_user: Callable[..., Any], h: Any
) -> None:
    as_user("usr_ops", org=None, scopes=frozenset({"fori.ops:write"}))
    await h.ok(
        await client.post(
            "/v1/ops/otp-blocks",
            json={"prefixes": ["+98990"], "ips": ["203.0.113.9"]},
            headers=h.key(),
        )
    )
    blocked = await client.post("/v1/public/otp", json={"phone": "09901234567"})
    assert blocked.status_code == 429
    allowed = await client.post("/v1/public/otp", json={"phone": "09121234500"})
    assert allowed.status_code == 201


async def test_an_apply_session_keeps_answers_only_after_the_phone_is_verified(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    started = await h.ok(
        await client.post("/v1/public/apply-sessions", json={"slug": world["slug_a"]}), 201
    )
    assert started["phone_verified"] is False
    early = await client.patch(
        f"/v1/public/apply-sessions/{started['id']}",
        json={"answers_partial": {"shift": ["morning"]}},
    )
    assert early.status_code == 409
    proof = await h.verified_phone(client, "09121112222")
    saved = await h.ok(
        await client.patch(
            f"/v1/public/apply-sessions/{started['id']}",
            json={
                "otp_verification": proof,
                "request_continue_sms": True,
                "step": "shifts",
                "answers_partial": {"shift": ["morning"]},
            },
        )
    )
    assert saved["phone_verified"] is True
    assert saved["answers_partial"] == {"shift": ["morning"]}
    resumed = await h.ok(await client.get(f"/v1/public/apply-sessions/{started['id']}"))
    assert resumed["step"] == "shifts"
    await h.sms("09121112222", lambda text: f"session={started['id']}" in text)
    by_id = await h.ok(
        await client.post(
            "/v1/public/apply-sessions",
            json={"opening_id": world["openings"][world["a"]], "channel": "bale"},
        ),
        201,
    )
    assert by_id["opening_id"] == world["openings"][world["a"]]
    nothing = await client.post("/v1/public/apply-sessions", json={})
    assert nothing.status_code == 422
    unknown = await client.get("/v1/public/apply-sessions/aps_unknown")
    assert unknown.status_code == 404


async def test_verdicts_fixing_an_answer_and_duplicates(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    result = await h.apply_to(client, world, phone="09121113333", coverage=1)
    assert result["status"] == "not_eligible"
    assert {v["rule_type"] for v in result["verdicts"]} == {"shift_coverage"}
    assert result["actions"]["fix_answers"] is True
    assert set(result["actions"]["waitlist_branch_ids"]) == {world["a"], world["b"]}
    token = result["candidate_token"]
    fixed = await h.ok(
        await client.patch(
            f"/v1/public/applications/{token}",
            json={"answers": [{"question_id": "shift_coverage", "value": "۵"}]},
        )
    )
    assert fixed["status"] == "eligible"
    assert fixed["slots"]
    twice = await client.patch(
        f"/v1/public/applications/{token}",
        json={"answers": [{"question_id": "shift_coverage", "value": 6}]},
    )
    assert twice.status_code == 409
    assert twice.json()["code"] == "already_fixed"

    again = await client.post(
        "/v1/public/applications",
        json={
            "requisition_id": world["requisition_id"],
            "otp_verification": await h.verified_phone(client, "09121113333"),
            "name": "همان آدم",
            "branch_prefs": [world["a"]],
            "shift_availability": ["morning"],
            "answers": [{"question_id": "legal_age_band", "value": "adult"}],
            "consent": {"notice_version": "fori-notice-1405-11"},
        },
        headers={**h.key(), **h.ip_of("09121113333")},
    )
    assert again.status_code == 409
    body = again.json()
    assert body["code"] == "already_applied"
    portal = await client.get(f"/v1/public/me/{body['candidate_token']}")
    assert portal.status_code == 200, portal.text


async def test_age_branch_and_shift_validation(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    phone = "09121114444"

    async def submit(**changes: Any) -> Any:
        body = {
            "requisition_id": world["requisition_id"],
            "otp_verification": await h.verified_phone(client, phone),
            "name": "نوجوان تست",
            "branch_prefs": [world["a"]],
            "shift_availability": ["morning"],
            "answers": [
                {"question_id": "legal_age_band", "value": "adult"},
                {"question_id": "shift_coverage", "value": 4},
            ],
            "consent": {"notice_version": "fori-notice-1405-11"},
            **changes,
        }
        return await client.post(
            "/v1/public/applications", json=body, headers={**h.key(), **h.ip_of(phone)}
        )

    young = await submit(answers=[{"question_id": "legal_age_band", "value": "under_15"}])
    assert young.status_code == 422
    assert young.json()["code"] == "under_legal_age"
    shifts = await submit(shift_availability=["night_owl"])
    assert shifts.status_code == 422
    phone = "09121114445"
    many = await submit(branch_prefs=[world["a"], world["b"], "br_x", "br_y"])
    assert many.status_code == 422
    phone = "09121114446"
    used = await h.verified_phone(client, phone)
    body = {
        "requisition_id": world["requisition_id"],
        "otp_verification": used,
        "name": "کارگر نوجوان",
        "branch_prefs": [world["a"]],
        "shift_availability": ["morning"],
        "answers": [
            {"question_id": "legal_age_band", "value": "young_worker"},
            {"question_id": "shift_coverage", "value": 4},
        ],
        "consent": {"notice_version": "fori-notice-1405-11", "pool_opt_in": True},
        "source": {"channel": "walk_in"},
    }
    ok = await h.ok(
        await client.post(
            "/v1/public/applications", json=body, headers={**h.key(), **h.ip_of(phone)}
        ),
        201,
    )
    assert ok["status"] == "eligible"
    reused = await client.post(
        "/v1/public/applications", json=body, headers={**h.key(), **h.ip_of(phone)}
    )
    assert reused.status_code == 422, "an OTP proof is single use"
    no_key = await client.post("/v1/public/applications", json=body)
    assert no_key.status_code == 400


async def test_the_portal_pool_self_id_review_messages_and_withdrawal(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    result = await h.apply_to(client, world, phone="09121115555", coverage=1)
    token = result["candidate_token"]
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    assert portal["first_name"] == "مهدیس"
    card = portal["applications"][0]
    assert card["status_label"] == "شرایط این آگهی را ندارید"
    assert card["actions"] == {
        "fix_answers": True,
        "human_review": True,
        "book": False,
        "withdraw": True,
    }
    # "fix my answer" starts from an open ad of the requisition and the answers as they stand
    assert card["fix"]["slug"]
    assert card["fix"]["answers"]["shift_coverage"] == 1
    assert card["fix"]["branch_prefs"]

    pooled = await h.ok(
        await client.put(
            f"/v1/public/applications/{token}/pool", json={"opt_in": True}, headers=h.key()
        )
    )
    assert pooled["opt_in"] is True
    assert pooled["until"]
    saved = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/self-id",
            json={"gender": "woman", "age_band": "18_24"},
            headers=h.key(),
        ),
        201,
    )
    assert saved == {"saved": True}
    await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/self-id",
            json={"disability": "prefer_not"},
            headers=h.key(),
        ),
        201,
    )
    review = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/human-review",
            json={"reason": "من شیفت‌های بیشتری می‌توانم بیایم"},
            headers=h.key(),
        ),
        201,
    )
    assert review["status"] == "open"
    same = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/human-review", json={}, headers=h.key()
        ),
        201,
    )
    assert same["review_id"] == review["review_id"]
    assert await h.notice("usr_hq", "fori.review_requested")  # HQ answers reviews

    thread = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/messages",
            json={"text": "سلام، ساعت مصاحبه را می‌شود عوض کرد؟"},
            headers=h.key(),
        ),
        201,
    )
    followup = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/messages",
            json={"text": "ممنون", "channel": "web"},
            headers=h.key(),
        ),
        201,
    )
    assert followup["thread_id"] == thread["thread_id"]

    as_user("usr_admin")
    reviews = await h.ok(await client.get("/v1/review-requests"))
    assert reviews[0]["id"] == review["review_id"]

    withdrawn = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/withdraw",
            json={"reason": "کار دیگری پیدا کردم"},
            headers=h.key(),
        )
    )
    assert withdrawn["status"] == "withdrawn"
    again = await h.ok(
        await client.post(f"/v1/public/applications/{token}/withdraw", json={}, headers=h.key())
    )
    assert again["status"] == "withdrawn"
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    assert portal["applications"][0]["actions"]["withdraw"] is False
    late_review = await client.post(
        f"/v1/public/applications/{token}/human-review", json={}, headers=h.key()
    )
    assert late_review.status_code == 409


async def test_withdrawing_frees_the_seat_and_leaves_the_waitlist(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    result = await h.apply_to(client, world, phone="09121116666")
    token = result["candidate_token"]
    joined = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/waitlist",
            json={"branch_id": world["b"]},
            headers=h.key(),
        ),
        201,
    )
    assert joined["status"] == "waiting"
    slot = next(s for s in result["slots"] if s["branch_id"] == world["a"])
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=h.key(),
        )
    )
    assert held["status"] == "held"
    await h.ok(
        await client.post(f"/v1/public/applications/{token}/withdraw", json={}, headers=h.key())
    )
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    card = portal["applications"][0]
    assert card["status"] == "withdrawn"
    assert card["booking"]["status"] == "cancelled"
    assert card["waitlist"] == []
    after = await client.post(
        f"/v1/public/applications/{token}/bookings",
        json={"slot_id": slot["slot_id"]},
        headers=h.key(),
    )
    assert after.status_code == 409


async def test_my_data_export_needs_the_same_phone_and_erasure_removes_everything(
    app: Any, client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    phone = "09121117777"
    result = await h.apply_to(client, world, phone=phone)
    token = result["candidate_token"]
    stranger = await h.verified_phone(client, "09121117778")
    refused = await client.post(
        f"/v1/public/applications/{token}/data-request",
        json={"kind": "export", "otp_verification": stranger},
        headers=h.key(),
    )
    assert refused.status_code == 403
    exported = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/data-request",
            json={"kind": "export", "otp_verification": await h.verified_phone(client, phone)},
            headers=h.key(),
        )
    )
    data = exported["data"]
    assert data["applicant"]["phone"] == h.e164(phone)
    assert data["applications"][0]["id"] == result["application_id"]
    erased = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/data-request",
            json={"kind": "erase", "otp_verification": await h.verified_phone(client, phone)},
            headers=h.key(),
        )
    )
    assert erased == {"kind": "erase", "status": "completed"}
    gone = await client.get(f"/v1/public/me/{token}")
    assert gone.status_code in (404, 410)
    async with system_session(app.state.sessionmaker) as session:
        assert (await session.scalars(select(Applicant))).all() == []


async def test_core_dsr_exports_across_organisations(
    app: Any, client: AsyncClient, people: Any, world: dict[str, Any], h: Any
) -> None:
    """A person asks Resana for their data; Core tells every product on the bus and Fori answers
    with its export. (Erasure: test_erasure.py, through Core's erasure job.)"""
    phone = h.e164(h.PHONE)
    person = people.core.people["usr_member"]
    # Core finds a person's data by the e-mail and mobile number verified on their account
    await asyncio.to_thread(people.core.verify_phone, person, phone)
    result = await h.apply_to(client, world, phone=h.PHONE)
    asked = people.core.request_dsr(person, "access")
    await h.deliver(app, "core.dsr.requested", lambda e: e["data"]["dsr_id"] == asked)
    mine = next(r for r in people.core.my_dsr(person) if r["id"] == asked)
    assert "fori" in mine["products"]
    if mine["export_url"]:  # Core bundles the exports once every product answered
        document = (await h.download(mine["export_url"])).text
        assert result["application_id"] in document


async def test_tracking_codes_beacons_reports_and_portal_links(
    app: Any,
    client: AsyncClient,
    world: dict[str, Any],
    h: Any,
) -> None:
    opening = await h.ok(await client.get(f"/v1/openings/{world['openings'][world['a']]}"))
    qr = next(p for p in opening["publications"] if p["channel"] == "qr")
    resolved = await h.ok(await client.get(f"/v1/public/tracking/{qr['tracking_code'].upper()}"))
    assert resolved["slug"] == world["slug_a"]
    assert resolved["mode"] == "qr"
    missing = await client.get("/v1/public/tracking/zzzzzz")
    assert missing.status_code == 404
    for kind in ("view", "view", "apply_start"):
        beacon = await client.post(
            "/v1/public/events", json={"kind": kind, "tracking_code": qr["tracking_code"]}
        )
        assert beacon.status_code == 202
    await client.post("/v1/public/events", json={"kind": "view", "slug": world["slug_b"]})
    await client.post("/v1/public/events", json={"kind": "view", "slug": "no-such-ad"})
    async with system_session(app.state.sessionmaker) as session:
        row = await session.get(Publication, qr["id"])
        assert row is not None
        assert (row.views, row.starts) == (2, 1)

    reported = await h.ok(
        await client.post(
            "/v1/public/reports",
            json={
                "slug": world["slug_a"],
                "reason": "asks_money",
                "details": "برای مصاحبه پول خواستند",
                "otp_verification": await h.verified_phone(client, "09121119999"),
            },
            headers=h.key(),
        ),
        201,
    )
    assert reported["status"] == "open"
    assert await h.notice("usr_admin", "fori.abuse_reported")
    by_id = await h.ok(
        await client.post(
            "/v1/public/reports",
            json={"opening_id": world["openings"][world["b"]], "reason": "other"},
            headers=h.key(),
        ),
        201,
    )
    assert by_id["report_id"] != reported["report_id"]
    neither = await client.post("/v1/public/reports", json={"reason": "other"}, headers=h.key())
    assert neither.status_code == 422

    phone = "09121110001"
    await h.apply_to(client, world, phone=phone)
    sent = await h.ok(
        await client.post(
            "/v1/public/me/link",
            json={"otp_verification": await h.verified_phone(client, phone)},
            headers=h.key(),
        ),
        202,
    )
    assert sent == {"status": "sent"}
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    fresh = h.sent_link(phone, "/me/")
    assert (await h.ok(await client.get(f"/v1/public/me/{fresh}")))["applications"]


async def test_the_bot_calls_public_endpoints_with_its_service_token(
    client: AsyncClient, world: dict[str, Any], people: Any, h: Any
) -> None:
    """The messenger bot is ``fori-bot`` in deploy/resana/product.yaml: client credentials from
    Core with ``fori.public:bot`` only."""
    contact = {"channel": "bale", "chat_id": "chat-42", "phone": "09121110002"}
    anonymous = await client.post("/v1/public/otp/contact", json=contact)
    assert anonymous.status_code == 401
    other = people.core.service_token("fori-api", "platform")
    no_scope = await client.post(
        "/v1/public/otp/contact", json=contact, headers={"Authorization": f"Bearer {other}"}
    )
    assert no_scope.status_code == 403
    bot = {"Authorization": f"Bearer {people.core.service_token('fori-bot', 'fori.public:bot')}"}
    proof = await h.ok(await client.post("/v1/public/otp/contact", json=contact, headers=bot))
    session = await h.ok(
        await client.post(
            "/v1/public/apply-sessions",
            json={"slug": world["slug_a"], "channel": "bale"},
            headers=bot,
        ),
        201,
    )
    result = await h.ok(
        await client.post(
            "/v1/public/applications",
            json={
                "apply_session_id": session["id"],
                "requisition_id": world["requisition_id"],
                "otp_verification": proof["otp_verification"],
                "name": "کاربر بله",
                "branch_prefs": [world["a"]],
                "shift_availability": ["morning"],
                "answers": [
                    {"question_id": "legal_age_band", "value": "adult"},
                    {"question_id": "shift_coverage", "value": 4},
                ],
                "consent": {"notice_version": "fori-notice-1405-11"},
            },
            headers={**bot, **h.key()},
        ),
        201,
    )
    assert result["status"] == "eligible"
    portal = await h.ok(await client.get(f"/v1/public/me/{result['candidate_token']}"))
    assert portal["applications"][0]["application_id"] == result["application_id"]

    # the bot's 24-hour state is gone: the chat still finds its application
    chat = {"channel": "bale", "chat_id": "chat-42"}
    assert (await client.post("/v1/public/channels/session", json=chat)).status_code == 401
    found = await h.ok(await client.post("/v1/public/channels/session", json=chat, headers=bot))
    assert found["application_id"] == result["application_id"]
    again = await h.ok(await client.get(f"/v1/public/me/{found['candidate_token']}"))
    assert again["current_application_id"] == result["application_id"]
    unknown = await client.post(
        "/v1/public/channels/session", json={"channel": "telegram", "chat_id": "x"}, headers=bot
    )
    assert unknown.status_code == 404
    assert (await client.post("/v1/public/channels/stop", json=chat)).status_code == 401
    stopped = await h.ok(await client.post("/v1/public/channels/stop", json=chat, headers=bot))
    assert stopped == {"stopped": 1}
