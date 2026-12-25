"""Applications for staff: lists in the declared order and branch scope, detail and timeline,
notes and calls, decisions that only a person makes (with undo), outcomes a person confirms,
bulk actions, walk-ins and the apply-link SMS, invitations, transfers and human reviews."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from fori_api import clock
from fori_api.db import tenant_session
from fori_api.services import decisions, messaging

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def interviewed(
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
    phone: str,
    name: str = "مهدیس رضایی",
) -> dict[str, Any]:
    return dict(await h.interviewed(client, as_user, world, phone, name))


async def decide(client: AsyncClient, h: Any, application_id: str, **body: Any) -> Any:
    return await client.post(
        f"/v1/applications/{application_id}/decisions", json=body, headers=h.key()
    )


async def test_lists_follow_the_declared_order_and_each_persons_branches(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    only_a = await h.apply_to(client, world, phone="09122220001", branches=[world["a"]])
    only_b = await h.apply_to(
        client, world, phone="09122220002", name="سارا کاظمی", branches=[world["b"]]
    )
    both = await h.apply_to(client, world, phone="09122220003", name="نیما صادقی")
    everyone = await h.ok(await client.get("/v1/applications"))
    assert [i["id"] for i in everyone["items"]] == [
        only_a["application_id"],
        only_b["application_id"],
        both["application_id"],
    ]
    first = await h.ok(await client.get("/v1/applications", params={"limit": 2}))
    assert len(first["items"]) == 2
    rest = await h.ok(
        await client.get("/v1/applications", params={"limit": 2, "cursor": first["next_cursor"]})
    )
    assert [i["id"] for i in rest["items"]] == [both["application_id"]]
    newest = await h.ok(await client.get("/v1/applications", params={"sort": "newest"}))
    assert len(newest["items"]) == 3
    named = await h.ok(await client.get("/v1/applications", params={"q": "سارا"}))
    assert [i["id"] for i in named["items"]] == [only_b["application_id"]]
    eligible = await h.ok(
        await client.get(
            "/v1/applications",
            params={"status": "eligible", "requisition_id": world["requisition_id"]},
        )
    )
    assert len(eligible["items"]) == 3
    at_b = await h.ok(await client.get("/v1/applications", params={"branch_id": world["b"]}))
    assert {i["id"] for i in at_b["items"]} == {only_b["application_id"], both["application_id"]}

    as_user("usr_manager")
    mine = await h.ok(await client.get("/v1/applications"))
    assert {i["id"] for i in mine["items"]} == {only_a["application_id"], both["application_id"]}
    assert all("•" in i["phone_masked"] for i in mine["items"])
    hidden = await client.get(f"/v1/applications/{only_b['application_id']}")
    assert hidden.status_code == 403
    assert hidden.json()["code"] == "branch_scope_denied"
    as_user("usr_lead")
    assert (await h.ok(await client.get("/v1/applications")))["items"] == []


async def test_detail_timeline_notes_voice_and_calls(
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    person = await interviewed(client, as_user, world, h, "09122220010")
    as_user("usr_lead")
    note = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/notes",
            json={"body": "مسلط به صندوق"},
            headers=h.key(),
        ),
        201,
    )
    assert note["body"] == "مسلط به صندوق"
    upload = await h.ok(
        await client.post(
            "/v1/uploads",
            json={
                "purpose": "voice_note",
                "filename": "note.ogg",
                "content_type": "audio/ogg",
                "size": 1200,
            },
            headers=h.key(),
        ),
        201,
    )
    voice = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/notes",
            json={"voice_file_id": upload["file_id"]},
            headers=h.key(),
        ),
        201,
    )
    # the test Core has no AI provider: the voice note is kept and its transcript waits
    assert voice["transcript_status"] == "pending"
    pending = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/notes",
            json={"body": "یادداشت", "voice_file_id": upload["file_id"]},
            headers=h.key(),
        ),
        201,
    )
    assert pending["transcript_status"] == "pending"
    empty = await client.post(f"/v1/applications/{person['id']}/notes", json={}, headers=h.key())
    assert empty.status_code == 422

    detail = await h.ok(await client.get(f"/v1/applications/{person['id']}"))
    assert detail["name"] == "مهدیس رضایی"
    assert detail["bookings"][0]["status"] == "attended"
    assert len(detail["notes"]) == 3
    assert detail["can"]["decide"] is False, "a shift lead records, a manager decides"
    timeline = await h.ok(await client.get(f"/v1/applications/{person['id']}/timeline"))
    kinds = [e["kind"] for e in timeline]
    assert kinds[0] == "applied"
    assert {"verdict", "booking.attended", "checked_in", "message.ack"} <= set(kinds)
    called = await h.ok(await client.post(f"/v1/applications/{person['id']}/call", headers=h.key()))
    assert called == {"tel": "tel:+989122220010", "expires_in": 60}

    as_user("usr_admin")
    history = await h.ok(await client.get(f"/v1/applicants/{detail['applicant_id']}"))
    assert history["applications"][0]["id"] == person["id"]
    kadr = await client.post(f"/v1/applications/{person['id']}/kadr-transfer", headers=h.key())
    assert kadr.status_code == 409
    assert kadr.json()["code"] == "integration_unavailable"


async def test_decisions_are_made_by_people_and_can_be_undone_for_ten_minutes(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    person = await interviewed(client, as_user, world, h, "09122220020")
    as_user("usr_manager", agent="agent:niroo")
    by_agent = await decide(client, h, person["id"], type="hold")
    assert by_agent.status_code == 403
    assert by_agent.json()["code"] == "human_action_required"
    as_user("usr_manager_b")
    elsewhere = await decide(client, h, person["id"], type="hold")
    assert elsewhere.status_code == 403
    as_user("usr_manager")
    no_reason = await decide(client, h, person["id"], type="reject")
    assert no_reason.status_code == 422
    other_without_note = await decide(client, h, person["id"], type="reject", reason_code="other")
    assert other_without_note.status_code == 422

    held = await h.ok(await decide(client, h, person["id"], type="hold"), 201)
    assert held["application_status"] == "on_hold"
    as_user("usr_admin")
    not_yours = await client.post(f"/v1/decisions/{held['id']}/undo", headers=h.key())
    assert not_yours.status_code == 403
    as_user("usr_manager")
    undone = await h.ok(await client.post(f"/v1/decisions/{held['id']}/undo", headers=h.key()))
    assert undone["application_status"] == "interviewed"
    twice = await client.post(f"/v1/decisions/{held['id']}/undo", headers=h.key())
    assert twice.status_code == 409

    offered = await h.ok(await decide(client, h, person["id"], type="offer"), 201)
    assert offered["draft_offer_id"]
    await h.ok(await client.post(f"/v1/decisions/{offered['id']}/undo", headers=h.key()))
    offer = await h.ok(await client.get(f"/v1/offers/{offered['draft_offer_id']}"))
    assert offer["status"] == "withdrawn"

    trial = await h.ok(await decide(client, h, person["id"], type="trial"), 201)
    assert trial["application_status"] == "trial"
    clock.travel(timedelta(minutes=11))
    late = await client.post(f"/v1/decisions/{trial['id']}/undo", headers=h.key())
    assert late.status_code == 409
    assert late.json()["code"] == "undo_window_passed"

    as_user("usr_manager", scopes=frozenset({"fori.applications:write", "fori.applications:read"}))
    no_scope = await decide(client, h, person["id"], type="reject", reason_code="trial_no_show")
    assert no_scope.status_code == 403
    assert no_scope.json()["code"] == "insufficient_scope"


async def test_a_rejection_reaches_the_applicant_only_after_a_person_confirms(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    person = await interviewed(client, as_user, world, h, "09122220030")
    as_user("usr_manager")
    rejected = await h.ok(
        await decide(
            client,
            h,
            person["id"],
            type="reject",
            reason_code="other",
            note="برای شیفت عصر مناسب‌تر است",
        ),
        201,
    )
    assert rejected["outcome_due_at"]
    assert (await h.ok(await client.get("/v1/outcomes/pending")))["count"] == 0
    clock.travel(timedelta(hours=25))
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        assert await decisions.outcome_queue(session) == 1
    pending = await h.ok(await client.get("/v1/outcomes/pending"))
    assert pending["count"] == 1
    assert "/me/" in pending["preview"]
    wrong = await client.post(
        "/v1/outcomes/confirm",
        json={"application_ids": [person["id"]], "expected_count": 2},
        headers=h.key(),
    )
    assert wrong.status_code == 409
    assert wrong.json()["code"] == "list_changed"
    as_user("usr_manager", agent="agent:niroo")
    by_agent = await client.post(
        "/v1/outcomes/confirm",
        json={"application_ids": [person["id"]], "expected_count": 1},
        headers=h.key(),
    )
    assert by_agent.status_code == 403
    as_user("usr_manager")
    confirmed = await h.ok(
        await client.post(
            "/v1/outcomes/confirm",
            json={"application_ids": [person["id"]], "expected_count": 1},
            headers=h.key(),
        )
    )
    assert confirmed["count"] == 1
    detail = await h.ok(await client.get(f"/v1/applications/{person['id']}"))
    assert detail["status"] == "rejected"
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    assert h.sent_link("09122220030", "/me/")
    no_undo = await client.post(f"/v1/decisions/{rejected['id']}/undo", headers=h.key())
    assert no_undo.status_code == 409
    again = await client.post(
        "/v1/outcomes/confirm",
        json={"application_ids": [person["id"]], "expected_count": 1},
        headers=h.key(),
    )
    assert again.status_code == 409


async def test_closing_a_requisition_queues_outcomes_for_everyone_still_waiting(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    waiting = await h.apply_to(client, world, phone="09122220040")
    await h.ok(
        await client.post(f"/v1/requisitions/{world['requisition_id']}/close", headers=h.key())
    )
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        assert await decisions.outcome_queue(session) == 0
    clock.travel(timedelta(hours=25))
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        assert await decisions.outcome_queue(session) == 1
    pending = await h.ok(await client.get("/v1/outcomes/pending"))
    assert [i["id"] for i in pending["items"]] == [waiting["application_id"]]


async def test_bulk_actions_review_first_and_skip_what_does_not_apply(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    one = await interviewed(client, as_user, world, h, "09122220050", name="آرش یکم")
    two = await interviewed(client, as_user, world, h, "09122220051", name="بهار دوم")
    fresh = await h.apply_to(client, world, phone="09122220052", name="کیان سوم")
    ids = [one["id"], two["id"]]
    as_user("usr_manager")
    changed = await client.post(
        "/v1/applications/bulk",
        json={"action": "hold", "application_ids": ids, "expected_count": 3},
        headers=h.key(),
    )
    assert changed.status_code == 409
    preview = await h.ok(
        await client.post(
            "/v1/applications/bulk",
            json={
                "action": "reject",
                "application_ids": ids,
                "expected_count": 2,
                "preview": True,
                "reason_code": "skills_in_interview",
            },
            headers=h.key(),
        )
    )
    assert [r["would"] for r in preview["results"]] == ["reject", "reject"]
    as_user("usr_manager", agent="agent:niroo")
    by_agent = await client.post(
        "/v1/applications/bulk",
        json={
            "action": "reject",
            "application_ids": ids,
            "expected_count": 2,
            "reason_code": "skills_in_interview",
        },
        headers=h.key(),
    )
    assert by_agent.status_code == 403
    as_user("usr_manager")
    held = await h.ok(
        await client.post(
            "/v1/applications/bulk",
            json={"action": "hold", "application_ids": ids, "expected_count": 2},
            headers=h.key(),
        )
    )
    assert [r["result"] for r in held["results"]] == ["ok", "ok"]
    documents = await h.ok(
        await client.post(
            "/v1/applications/bulk",
            json={
                "action": "request_documents",
                "application_ids": ids,
                "expected_count": 2,
                "doc_types": ["health_card"],
            },
            headers=h.key(),
        )
    )
    assert {r["result"] for r in documents["results"]} == {"skipped"}
    invited = await h.ok(
        await client.post(
            "/v1/applications/bulk",
            json={
                "action": "invite_to_book",
                "application_ids": [fresh["application_id"], one["id"]],
                "expected_count": 2,
            },
            headers=h.key(),
        )
    )
    assert sorted(r["result"] for r in invited["results"]) == ["ok", "skipped"]
    rejected = await h.ok(
        await client.post(
            "/v1/applications/bulk",
            json={
                "action": "reject",
                "application_ids": ids,
                "expected_count": 2,
                "reason_code": "skills_in_interview",
            },
            headers=h.key(),
        )
    )
    assert [r["result"] for r in rejected["results"]] == ["ok", "ok"]
    unknown = await client.post(
        "/v1/applications/bulk",
        json={"action": "hold", "application_ids": ["app_nope"], "expected_count": 1},
        headers=h.key(),
    )
    assert unknown.status_code == 409


async def test_walk_ins_confirm_by_sms_and_their_attendance_counts(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    slots = await h.ok(
        await client.get("/v1/slots", params={"branch_id": world["a"], "from": "2026-11-01"})
    )
    slot = slots[0]
    opening_id = world["openings"][world["a"]]
    phone = "09122220060"
    registered = await h.ok(
        await client.post(
            "/v1/applications",
            json={
                "kind": "walk_in",
                "phone": phone,
                "opening_id": opening_id,
                "slot_id": slot["id"],
            },
            headers=h.key(),
        ),
        201,
    )
    assert registered["status"] == "pending_consent"
    await h.sms(phone, lambda text: f"session={registered['apply_session_id']}" in text)
    as_user("usr_lead")
    attendance = await h.ok(await client.get(f"/v1/slots/{slot['id']}/attendance"))
    assert attendance["rows"][-1]["pending_consent"] is True
    other_branch_slot = await client.post(
        "/v1/applications",
        json={"kind": "walk_in", "phone": phone, "opening_id": opening_id, "slot_id": "slt_none"},
        headers=h.key(),
    )
    assert other_branch_slot.status_code == 403

    as_user("usr_admin")
    proof = await h.verified_phone(client, phone)
    result = await h.ok(
        await client.post(
            "/v1/public/applications",
            json={
                "apply_session_id": registered["apply_session_id"],
                "requisition_id": world["requisition_id"],
                "otp_verification": proof,
                "name": "رهگذر حضوری",
                "branch_prefs": [world["a"]],
                "shift_availability": ["morning"],
                "answers": [
                    {"question_id": "legal_age_band", "value": "adult"},
                    {"question_id": "shift_coverage", "value": 4},
                ],
                "consent": {"notice_version": "fori-notice-1405-11"},
                "source": {"channel": "walk_in"},
            },
            headers={**h.key(), **h.ip_of(phone)},
        ),
        201,
    )
    detail = await h.ok(await client.get(f"/v1/applications/{result['application_id']}"))
    assert detail["status"] == "interviewed"
    assert detail["bookings"][0]["status"] == "attended"

    as_user("usr_manager")
    called = await h.ok(
        await client.post(
            "/v1/applications/send-link",
            json={"phone": "09122220061", "opening_id": opening_id},
            headers=h.key(),
        )
    )
    assert called["status"] == "sent"
    assert await h.sms("09122220061", lambda text: "لینک درخواست" in text)
    twice = await client.post(
        "/v1/applications/send-link",
        json={"phone": "09122220061", "opening_id": opening_id},
        headers=h.key(),
    )
    assert twice.status_code == 429
    assert twice.json()["code"] == "send_link_limit"
    by_kind = await h.ok(
        await client.post(
            "/v1/applications",
            json={"kind": "phone_call", "phone": "09122220062", "opening_id": opening_id},
            headers=h.key(),
        ),
        201,
    )
    assert by_kind["status"] == "sent"


async def test_invitations_transfers_and_human_reviews(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    person = await h.apply_to(client, world, phone="09122220070", branches=[world["a"]])
    as_user("usr_manager")
    for count in (1, 2):
        invited = await h.ok(
            await client.post(
                f"/v1/applications/{person['application_id']}/invite-to-book", headers=h.key()
            )
        )
        assert invited["invites_to_book"] == count
    third = await client.post(
        f"/v1/applications/{person['application_id']}/invite-to-book", headers=h.key()
    )
    assert third.status_code == 409

    as_user("usr_region")
    proposed = await h.ok(
        await client.post(
            f"/v1/applications/{person['application_id']}/transfer",
            json={"branch_id": world["b"]},
            headers=h.key(),
        )
    )
    assert proposed["transfer_offer"]["branch_id"] == world["b"]
    as_user("usr_admin")
    accepted = await h.ok(
        await client.post(
            f"/v1/public/applications/{person['candidate_token']}/transfer",
            json={"accept": True},
            headers=h.key(),
        )
    )
    assert accepted == {"status": "accepted", "application_id": person["application_id"]}
    detail = await h.ok(await client.get(f"/v1/applications/{person['application_id']}"))
    assert [b["id"] for b in detail["branch_prefs"]] == [world["b"], world["a"]]
    nothing = await client.post(
        f"/v1/public/applications/{person['candidate_token']}/transfer",
        json={"accept": True},
        headers=h.key(),
    )
    assert nothing.status_code == 409

    unlucky = await h.apply_to(client, world, phone="09122220071", coverage=1)
    review = await h.ok(
        await client.post(
            f"/v1/public/applications/{unlucky['candidate_token']}/human-review",
            json={"reason": "شیفت‌های بیشتری می‌آیم"},
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_hq", agent="agent:niroo")
    by_agent = await client.post(
        f"/v1/review-requests/{review['review_id']}/resolve",
        json={"outcome": "eligible", "answer": "بررسی شد"},
        headers=h.key(),
    )
    assert by_agent.status_code == 403
    as_user("usr_hq")
    queue = await h.ok(await client.get("/v1/review-requests"))
    assert queue[0]["overdue"] is False
    resolved = await h.ok(
        await client.post(
            f"/v1/review-requests/{review['review_id']}/resolve",
            json={
                "outcome": "eligible",
                "answer": "با توضیح شما واجد شرایط هستید",
                "branch_ids": [world["a"]],
            },
            headers=h.key(),
        )
    )
    assert resolved["application_status"] == "eligible"
    again = await client.post(
        f"/v1/review-requests/{review['review_id']}/resolve",
        json={"outcome": "unchanged", "answer": "تکرار"},
        headers=h.key(),
    )
    assert again.status_code == 409
    every = await h.ok(await client.get("/v1/review-requests", params={"status": "all"}))
    assert every[0]["outcome"] == "eligible"
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    await h.sms("09122220071", lambda text: "واجد شرایط هستید" in text)
