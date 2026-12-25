"""Reports (counts only), the dashboard, saved views, exports with their watermark, usage, and
every scheduled job run once against real data (each must be idempotent)."""

import io
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook

from fori_api import clock
from fori_api.db import tenant_session
from fori_api.domain.display import TEHRAN
from fori_api.jobs import (
    JobContext,
    deadlines,
    digest,
    documents,
    fairness,
    metering,
    outcomes,
    pool,
    publication_health,
    retention,
    sla,
    start_day,
    transcripts,
    weekly,
)
from fori_api.services import exports, messaging
from fori_api.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def ctx(app: Any) -> JobContext:
    return JobContext(get_settings(), app.state.sessionmaker, app.state.platform)


async def hire(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
    phone: str,
) -> dict[str, Any]:
    person = await h.interviewed(client, as_user, world, phone, name=f"استخدامی {phone[-2:]}")
    as_user("usr_manager")
    decision = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/decisions", json={"type": "offer"}, headers=h.key()
        ),
        201,
    )
    await h.ok(
        await client.post(
            "/v1/offers/send",
            json={"offer_ids": [decision["draft_offer_id"]], "expected_count": 1},
            headers=h.key(),
        )
    )
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    token = h.sent_link(phone, "/o/")
    proof = await h.verified_phone(client, phone)
    device = await h.ok(
        await client.post(
            f"/v1/public/device-verifications?token={token}",
            json={"otp_verification": proof},
            headers=h.key(),
        ),
        201,
    )
    await h.ok(
        await client.post(
            f"/v1/public/offers/{token}/accept",
            headers={"X-Fori-Device": device["device_token"], **h.key()},
        )
    )
    as_user("usr_admin")
    return {**person, "offer_id": decision["draft_offer_id"]}


async def test_reports_count_the_funnel_attendance_channels_and_branch_health(
    plan: Callable[[str], None],
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    opening = await h.ok(await client.get(f"/v1/openings/{world['openings'][world['a']]}"))
    qr = next(p for p in opening["publications"] if p["channel"] == "qr")
    await client.post(
        "/v1/public/events", json={"kind": "view", "tracking_code": qr["tracking_code"]}
    )
    await h.apply_to(client, world, phone="09126660001", tracking_code=qr["tracking_code"])
    await h.apply_to(client, world, phone="09126660002", coverage=1)
    hired = await hire(app, client, as_user, world, h, "09126660003")
    pubs = await h.ok(
        await client.get(f"/v1/openings/{world['openings'][world['a']]}/publications")
    )
    version = next(p["version"] for p in pubs if p["id"] == qr["id"])
    await h.ok(
        await client.patch(
            f"/v1/publications/{qr['id']}",
            json={"declared_cost": 1_000_000},
            headers={"If-Match": f'"{version}"'},
        )
    )

    funnel = await h.ok(await client.get("/v1/reports/funnel", params={"group_by": "channel"}))
    stages = funnel["stages"]
    assert (stages["applied"], stages["eligible"], stages["accepted"]) == (3, 2, 1)
    assert stages["views"] == 1
    assert {c["channel"] for c in funnel["by_channel"]} >= {"qr", "link"}
    by_day = await h.ok(
        await client.get(
            "/v1/reports/funnel",
            params={
                "group_by": "week",
                "from": "2026-10-01",
                "to": "2026-11-30",
                "region_id": world["region"],
            },
        )
    )
    assert by_day["series"]
    attendance = await h.ok(
        await client.get("/v1/reports/no-show", params={"branch_id": world["a"]})
    )
    assert attendance["attendance_rate"] == 1.0
    channels = await h.ok(await client.get("/v1/reports/channels"))
    qr_row = next(i for i in channels["items"] if i["publication_id"] == qr["id"])
    assert qr_row["applies"] == 1
    cost = await h.ok(await client.get("/v1/reports/cost-per-hire"))
    assert cost["by_channel"]
    rules = await h.ok(await client.get("/v1/reports/rules-impact"))
    assert {r["rule_type"] for r in rules["rules"]} == {"shift_coverage"}
    fairness = await h.ok(await client.get("/v1/reports/fairness"))
    assert fairness["minimum_group"] == 30
    tth = await h.ok(await client.get("/v1/reports/time-to-hire", params={"branch_id": world["a"]}))
    assert tth["hires"] == 1
    health = await h.ok(await client.get("/v1/reports/branch-health"))
    assert {b["branch_id"] for b in health["items"]} == {world["a"], world["b"]}
    # the hire filled the one seat of branch A: covered on the staffing board, gone from "short"
    board = await h.ok(await client.get("/v1/staffing"))
    seat = next(c for c in board["cells"] if c["branch_id"] == world["a"])
    assert (seat["filled"], seat["gap"], seat["risk"]) == (1, 0, "covered")
    assert board["totals"]["filled"] == 1
    short = await h.ok(await client.get("/v1/staffing", params={"only_short": "true"}))
    assert {c["branch_id"] for c in short["cells"]} == {world["b"]}
    assert short["totals"]["branches_short"] == 1
    too_long = await client.get(
        "/v1/reports/funnel", params={"from": "2024-01-01", "to": "2026-01-01"}
    )
    assert too_long.status_code == 422

    as_user("usr_manager")
    mine = await h.ok(await client.get("/v1/reports/funnel", params={"branch_id": world["a"]}))
    assert mine["stages"]["accepted"] == 1
    denied = await client.get("/v1/reports/funnel", params={"branch_id": world["b"]})
    assert denied.status_code == 403
    home = await h.ok(await client.get("/v1/dashboard/summary", params={"branch_id": world["a"]}))
    assert home["slots"]
    # each interview says whose it is, by name: headquarters sees several branches in one list
    assert {(s["branch_id"], bool(s["branch_name"])) for s in home["slots"]} == {(world["a"], True)}
    assert (await client.get("/v1/reports/rules-impact")).status_code == 403
    as_user("usr_viewer")
    viewer = await h.ok(await client.get("/v1/reports/funnel"))
    assert viewer["stages"]["applied"] == 3
    as_user("usr_admin")
    plan("fori-branch")  # no rules-and-fairness report on the Branch plan
    alert_only = await h.ok(await client.get("/v1/reports/fairness"))
    assert alert_only == {"detail": "alert_only", "flagged": False, "minimum_group": 30}
    assert hired


async def test_saved_views_exports_and_usage(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
    plan: Callable[[str], None],
) -> None:
    await h.apply_to(client, world, phone="09126660010")
    shared = await h.ok(
        await client.post(
            "/v1/saved-views",
            json={
                "name": "در انتظار تماس",
                "scope": "org",
                "resource": "applications",
                "filters": {"status": "eligible"},
            },
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_manager")
    private = await h.ok(
        await client.post(
            "/v1/saved-views",
            json={"name": "شعبه‌ی من", "resource": "reports", "filters": {"branch_id": world["a"]}},
            headers=h.key(),
        ),
        201,
    )
    refused = await client.post(
        "/v1/saved-views",
        json={"name": "همه", "scope": "org", "resource": "reports"},
        headers=h.key(),
    )
    assert refused.status_code == 403
    views = await h.ok(await client.get("/v1/saved-views"))
    assert {v["id"] for v in views} == {shared["id"], private["id"]}
    only_reports = await h.ok(await client.get("/v1/saved-views", params={"resource": "reports"}))
    assert [v["id"] for v in only_reports] == [private["id"]]
    not_mine = await client.delete(f"/v1/saved-views/{shared['id']}", headers=h.key())
    assert not_mine.status_code == 403
    assert (
        await client.delete(f"/v1/saved-views/{private['id']}", headers=h.key())
    ).status_code == 204

    as_user("usr_hq")
    pii = await client.post("/v1/exports", json={"kind": "applications"}, headers=h.key())
    assert pii.status_code == 403
    attendance = await h.ok(
        await client.post(
            "/v1/exports", json={"kind": "attendance", "format": "xlsx"}, headers=h.key()
        ),
        202,
    )
    funnel = await h.ok(
        await client.post(
            "/v1/exports", json={"kind": "funnel", "filters": {"group_by": "day"}}, headers=h.key()
        ),
        202,
    )
    as_user("usr_admin")
    export = await h.ok(
        await client.post(
            "/v1/exports",
            json={"kind": "applications", "filters": {"branch_id": world["a"]}},
            headers=h.key(),
        ),
        202,
    )
    hires = await h.ok(
        await client.post("/v1/exports", json={"kind": "hires"}, headers=h.key()), 202
    )
    queued = await h.ok(await client.get(f"/v1/exports/{export['id']}"))
    assert queued["status"] == "queued"
    assert "url" not in queued
    assert await exports.process_queued(app.state.sessionmaker, app.state.platform) == 4
    assert await exports.process_queued(app.state.sessionmaker, app.state.platform) == 0
    ready = await h.ok(await client.get(f"/v1/exports/{export['id']}"))
    assert (ready["status"], ready["row_count"], ready["contains_pii"]) == ("ready", 1, True)
    assert (await h.download(ready["url"])).status_code == 200
    text = (await h.download(ready["url"])).content.decode()  # the file Core stored
    assert text.splitlines()[0].startswith("﻿محرمانه")
    assert "مهدیس" in text
    attendance_file = await h.ok(await client.get(f"/v1/exports/{attendance['id']}"))
    sheet = load_workbook(io.BytesIO((await h.download(attendance_file["url"])).content)).active
    assert sheet is not None
    assert sheet.max_row >= 1
    for job in (funnel, hires):
        assert (await h.ok(await client.get(f"/v1/exports/{job['id']}")))["status"] == "ready"
    as_user("usr_hq")
    hidden = await client.get(f"/v1/exports/{export['id']}")
    assert hidden.status_code == 403

    as_user("usr_admin")
    plan("fori-chain")  # the plan in Core, as deploy/resana/product.yaml declares it
    usage = await h.ok(await client.get("/v1/usage"))
    assert usage["plan"] == "chain"
    assert usage["active_branches"] == 2
    assert usage["open_requisitions"] == 1
    assert usage["sms"]["wallet"] is True


async def test_jobs_run_once_and_change_nothing_twice(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    context = ctx(app)

    # documents: requested, then reminded at 24 h and 72 h (with a branch task)
    person = await h.interviewed(client, as_user, world, "09126660021", name="مدرک دار")
    as_user("usr_manager")
    await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/decisions", json={"type": "trial"}, headers=h.key()
        ),
        201,
    )
    await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/document-requests",
            json={"doc_types": ["national_id_card"]},
            headers=h.key(),
        ),
        201,
    )
    assert await documents.job(context) == 0

    # an unanswered inbox thread and a human review
    unlucky = await h.apply_to(client, world, phone="09126660022", coverage=1)
    await h.ok(
        await client.post(
            f"/v1/public/applications/{unlucky['candidate_token']}/messages",
            json={"text": "کسی جواب نمی‌دهد؟"},
            headers=h.key(),
        ),
        201,
    )
    await h.ok(
        await client.post(
            f"/v1/public/applications/{unlucky['candidate_token']}/human-review",
            json={"reason": "لطفاً دوباره ببینید"},
            headers=h.key(),
        ),
        201,
    )
    pooled = await h.apply_to(client, world, phone="09126660023")
    await h.ok(
        await client.put(
            f"/v1/public/applications/{pooled['candidate_token']}/pool",
            json={"opt_in": True},
            headers=h.key(),
        )
    )
    # a voice note that waits for Core ai (the test Core has no AI provider)
    as_user("usr_lead")
    upload = await h.ok(
        await client.post(
            "/v1/uploads",
            json={
                "purpose": "voice_note",
                "filename": "n.ogg",
                "content_type": "audio/ogg",
                "size": 10,
            },
            headers=h.key(),
        ),
        201,
    )
    await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/notes",
            json={"voice_file_id": upload["file_id"]},
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_admin")
    hired = await hire(app, client, as_user, world, h, "09126660020")

    assert await transcripts.job(context) == 0, "no transcript while Core ai is unavailable"

    entitled = await app.state.platform.entitlements(people.org("org_test"))
    assert await metering.job(context) >= 1
    assert await metering.job(context) == 0, "each period's count is reported once"
    after = await app.state.platform.entitlements(people.org("org_test"))
    assert after.usage.get("active_branch", 0) > entitled.usage.get("active_branch", 0)

    assert await digest.job(context) >= 1
    assert await h.notice("usr_manager", "fori.morning_digest")
    assert await weekly.job(context) == 1
    assert await fairness.job(context) == 0

    clock.travel(timedelta(days=2, hours=2))
    assert await documents.job(context) == 1
    clock.travel(timedelta(days=2))
    assert await documents.job(context) == 1
    assert await documents.job(context) == 0

    # day one (they said they can start on 14 Aban): «did they start?» to the branch at noon
    hired_offer = await h.ok(await client.get(f"/v1/offers/{hired['offer_id']}"))
    assert hired_offer["start_date"] == clock.now().astimezone(TEHRAN).date().isoformat()
    assert await start_day.job(context) == 1
    assert await h.notice("usr_manager", "fori.start_day")
    as_user("usr_manager")
    tasks = await h.ok(await client.get("/v1/tasks"))
    assert any(t["kind"] == "review_document" for t in tasks), "72 h without documents → a task"
    as_user("usr_admin")

    assert await sla.job(context) == 2, "the thread and the review both escalate"
    assert await sla.job(context) == 0
    assert await h.notice("usr_hq", "fori.inbox_escalated")  # HQ answers what branches did not
    assert await h.notice("usr_admin", "fori.review_escalated")

    assert await publication_health.job(context) >= 1
    again = await publication_health.job(context)
    assert again >= 1  # still overdue, but each task is reminded once
    # the guided post still open is branch b's (a's ad came down with its hire): its manager
    assert await h.notice("usr_manager_b", "fori.post_guided_overdue")

    assert await outcomes.job(context) == 0
    clock.travel(timedelta(days=340))
    assert await pool.job(context) == 1
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    assert h.sent_link("09126660023", "/me/")


async def test_deadlines_close_requisitions_and_retention_anonymises(
    people: Any,
    app: Any,
    client: AsyncClient,
    world: dict[str, Any],
    h: Any,
) -> None:
    context = ctx(app)
    person = await h.apply_to(client, world, phone="09126660030")
    current = await client.get(f"/v1/requisitions/{world['requisition_id']}")
    await h.ok(
        await client.patch(
            f"/v1/requisitions/{world['requisition_id']}",
            json={"deadline": "2026-11-05"},
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert await deadlines.job(context) == 0
    clock.travel(timedelta(days=5))
    assert await deadlines.job(context) == 1
    closed = await h.ok(await client.get(f"/v1/requisitions/{world['requisition_id']}"))
    assert (closed["status"], closed["close_reason"]) == ("closed", "expired")
    assert await deadlines.job(context) == 0

    totals_before = await retention.job(context)
    assert totals_before >= 0
    clock.travel(timedelta(days=181))
    await retention.job(context)
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        from fori_api.models.candidates import Applicant

        applicant = await session.get(
            Applicant,
            (await h.ok(await client.get(f"/v1/applications/{person['application_id']}")))[
                "applicant_id"
            ],
        )
        assert applicant is not None
        assert applicant.name == ""
        assert applicant.anonymized_at is not None
    detail = await h.ok(await client.get(f"/v1/applications/{person['application_id']}"))
    assert detail["status"] in ("eligible", "rejected", "not_eligible")
    assert detail["phone_masked"] == ""
