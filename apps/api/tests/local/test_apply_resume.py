"""PostgreSQL checks for saved applications. Core delivery is not started."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.errors import Problem
from fori_api.models.candidates import Applicant, Application, ApplySession, OtpVerification
from fori_api.models.hiring import Publication, Requisition
from fori_api.models.work import FunnelEvent
from fori_api.services import apply
from fori_api.services.common import phone_keys

pytestmark = pytest.mark.anyio

OWNER = "+989120000018"
OTHER = "+989120000019"
ROOT = "/v1/public/apply-sessions"
PROOF = "X-Fori-Verification"
DRAFT = {"name": "Sample applicant", "answers": {"legal_age_band": "adult"}, "shifts": ["morning"]}


async def proof(shop: Any, phone: str = OWNER) -> str:
    async with shop.session() as db:
        response = await apply.channel_verification(db, channel="web", chat_id="local", e164=phone)
    return str(response["otp_verification"])


async def start(client: AsyncClient, shop: Any) -> str:
    response = await client.post(ROOT, json={"opening_id": shop.openings["here"]})
    assert response.status_code == 201
    return str(response.json()["id"])


def submit_body(shop: Any, token: str, session_id: str) -> dict[str, Any]:
    return {
        "apply_session_id": session_id,
        "requisition_id": shop.requisition,
        "otp_verification": token,
        "name": "Sample applicant",
        "branch_prefs": [shop.branches["here"]],
        "shift_availability": ["morning"],
        "answers": [{"question_id": "legal_age_band", "value": "adult"}],
        "consent": {"notice_version": apply.NOTICE_VERSION},
    }


async def test_walk_in_draft_remains_private_and_bound(
    client: AsyncClient, shop: Any, key: Any
) -> None:
    sid = await start(client, shop)
    path = f"{ROOT}/{sid}"
    async with shop.session() as db:
        row = await db.get(ApplySession, sid)
        assert row
        row.phone_hash = phone_keys(shop.org, OWNER)[0]
        row.step = "walk_in"
        row.answers_partial = {"walk_in": {"branch_id": shop.branches["here"]}}
    owner, other = await proof(shop), await proof(shop, OTHER)
    assert (await client.get(path)).json()["answers_partial"] == {}
    assert (await client.patch(path, json={"answers_partial": DRAFT})).status_code == 409
    assert (await client.patch(path, json={"otp_verification": other})).status_code == 404
    assert (await client.get(path, headers={PROOF: other})).status_code == 404
    refused = await client.post(
        "/v1/public/applications", headers=key(), json=submit_body(shop, other, sid)
    )
    assert refused.status_code == 404
    saved = await client.patch(
        path, json={"otp_verification": owner, "step": "answers", "answers_partial": DRAFT}
    )
    assert saved.status_code == 200
    assert saved.json()["answers_partial"] == DRAFT
    assert (await client.get(path)).json()["answers_partial"] == {}
    resumed = await client.get(path, headers={PROOF: owner})
    assert resumed.json()["answers_partial"] == DRAFT
    assert "no-store" in resumed.headers["cache-control"]
    attempted = await client.patch(
        path, json={"otp_verification": owner, "answers_partial": {"grant_id": "not-a-grant"}}
    )
    assert attempted.status_code == 422
    async with shop.session() as db:
        row = await db.get(ApplySession, sid)
        assert row
        assert row.answers_partial["walk_in"]["branch_id"] == shop.branches["here"]
        assert "grant_id" not in row.answers_partial
        assert row.phone_hash == phone_keys(shop.org, OWNER)[0]
    body = submit_body(shop, owner, sid)
    headers = key()
    response = await client.post("/v1/public/applications", headers=headers, json=body)
    assert response.status_code == 201
    repeated = await client.post("/v1/public/applications", headers=headers, json=body)
    assert repeated.json()["application_id"] == response.json()["application_id"]
    async with shop.session() as db:
        entry = await db.get(Application, response.json()["application_id"])
        assert entry
        assert entry.source_channel == "walk_in"
    assert (await client.get(path)).status_code == 404
    assert (
        await client.patch(path, json={"otp_verification": await proof(shop)})
    ).status_code == 404


@pytest.mark.parametrize(
    "state", ["expired", "consumed", "old-proof", "closed", "different-requisition"]
)
async def test_unavailable_resume_cannot_read_or_submit(
    state: str, shop: Any, client: AsyncClient, key: Any
) -> None:
    sid, token = await start(client, shop), await proof(shop)
    path = f"{ROOT}/{sid}"
    async with shop.session() as db:
        row = await db.get(ApplySession, sid)
        assert row
        row.phone_hash = phone_keys(shop.org, OWNER)[0]
        row.answers_partial = DRAFT
        if state == "expired":
            row.expires_at = clock.now() - timedelta(seconds=1)
        elif state in ("consumed", "old-proof"):
            used = await db.get(OtpVerification, token)
            assert used
            if state == "consumed":
                used.used_at = clock.now()
            else:
                used.expires_at = clock.now() - timedelta(seconds=1)
        elif state == "different-requisition":
            row.requisition_id = "req_other"
        else:
            row.submitted_at = clock.now()
    status = 422 if state in ("consumed", "old-proof") else 404
    assert (await client.get(path, headers={PROOF: token})).status_code == status
    assert (
        await client.patch(path, json={"otp_verification": token, "step": "new"})
    ).status_code == status
    result = await client.post(
        "/v1/public/applications", headers=key(), json=submit_body(shop, token, sid)
    )
    assert result.status_code == status


async def test_board_link_checks_current_grant_on_each_access(
    client: AsyncClient, shop: Any, core: Any, monkeypatch: pytest.MonkeyPatch, key: Any
) -> None:
    sid = await start(client, shop)
    path = f"{ROOT}/{sid}"
    token = await proof(shop)
    expected = {
        "grant_id": "grt_resume",
        "resana_user_id": "usr_resume",
        "resana_application_id": "mapp_resume",
    }
    async with shop.session() as db:
        row = await db.get(ApplySession, sid)
        assert row
        row.answers_partial = expected
    active = True
    changes: dict[str, Any] = {}

    async def authorized(application_id: str, *, org_id: str, grant_id: str) -> dict[str, Any]:
        assert org_id == shop.org
        assert grant_id == "grt_resume"
        assert application_id == "mapp_resume"
        if not active:
            raise Problem(403, "grant-revoked", "Withdrawn")
        return {
            "id": application_id,
            "org_id": shop.org,
            "external_job_id": shop.openings["here"],
            "user_id": "usr_resume",
            "grant_id": grant_id,
            "applicant": {"phones": [OWNER]},
            **changes,
        }

    monkeypatch.setattr(core, "job_application", authorized, raising=False)
    assert (await client.get(path)).json()["answers_partial"] == {}
    assert (
        await client.patch(path, json={"otp_verification": await proof(shop, OTHER)})
    ).status_code == 404
    first = await client.patch(path, json={"otp_verification": token, "answers_partial": DRAFT})
    assert first.status_code == 200
    assert first.json()["answers_partial"] == DRAFT
    for field in ("org_id", "id", "external_job_id", "user_id", "grant_id", "applicant"):
        changes[field] = {"phones": []} if field == "applicant" else "different"
        assert (await client.get(path, headers={PROOF: token})).status_code == 404
        changes.clear()
    active = False
    assert (await client.get(path, headers={PROOF: token})).status_code == 404
    assert (
        await client.patch(path, json={"otp_verification": token, "step": "other"})
    ).status_code == 404
    refused = await client.post(
        "/v1/public/applications", headers=key(), json=submit_body(shop, token, sid)
    )
    assert refused.status_code == 404
    async with shop.session() as db:
        row = await db.get(ApplySession, sid)
        assert row
        assert row.submitted_at is None
        assert all(row.answers_partial[k] == v for k, v in expected.items())
    active = True
    accepted = await client.post(
        "/v1/public/applications", headers=key(), json=submit_body(shop, token, sid)
    )
    assert accepted.status_code == 201
    async with shop.session() as db:
        submitted = await db.get(Application, accepted.json()["application_id"])
        assert submitted
        assert submitted.source_channel == "resana"
        assert submitted.grant_id == expected["grant_id"]
        assert submitted.resana_application_id == expected["resana_application_id"]


async def test_saved_tracking_and_requested_continue_message(
    client: AsyncClient, shop: Any, core: Any, key: Any
) -> None:
    opening = shop.openings["here"]
    async with shop.session() as db:
        db.add(
            Publication(
                id="pub_resume",
                tenant_id=shop.org,
                opening_id=opening,
                mode="qr",
                channel="qr",
                tracking_code="flyer",
            )
        )
    created = await client.post(ROOT, json={"opening_id": opening, "tracking_code": "flyer"})
    sid = created.json()["id"]
    token = await proof(shop)
    for _ in range(2):
        saved = await client.patch(
            f"{ROOT}/{sid}",
            json={
                "otp_verification": token,
                "answers_partial": DRAFT,
                "request_continue_sms": True,
            },
        )
        assert saved.status_code == 200
        assert saved.json()["answers_partial"] == DRAFT
    notices = [n for n in core.notices if n.template == "fori.continue_apply"]
    assert len(notices) == 1
    assert "?session=" + sid in notices[0].data["text"]
    assert "otv_" not in notices[0].data["text"]
    result = await client.post(
        "/v1/public/applications", headers=key(), json=submit_body(shop, token, sid)
    )
    assert result.status_code == 201
    async with shop.session() as db:
        application = await db.get(Application, result.json()["application_id"])
        assert application
        assert application.tracking_code == "flyer"
        assert application.publication_id == "pub_resume"
        assert application.source_channel == "qr"


async def test_revised_role_cannot_reuse_an_old_answer(client: AsyncClient, shop: Any) -> None:
    token = await proof(shop)
    path = f"{ROOT}/{await start(client, shop)}"
    answers = {"document:health_card": "have", "custom:1": "yes", "custom:2": "no"}
    saved = await client.patch(
        path, json={"otp_verification": token, "answers_partial": {"answers": answers}}
    )
    assert saved.status_code == 200
    assert saved.json()["answers_partial"] == {"answers": answers}
    for invalid in ({"custom:1": "unavailable"}, {"document:other": "have"}, {"custom:3": "no"}):
        response = await client.patch(
            path, json={"otp_verification": token, "answers_partial": {"answers": invalid}}
        )
        assert response.status_code == 422
    async with shop.session() as db:
        job = await db.get(Requisition, shop.requisition)
        assert job
        job.rule_set_version += 1
    fresh = await client.get(path, headers={PROOF: token})
    assert fresh.json()["answers_partial"] == {"answers": {"document:health_card": "have"}}


@pytest.mark.parametrize("band", ["young_worker", "adult"])
async def test_age_band_controls_shift_choices_on_save_submit_and_fix(
    band: str, client: AsyncClient, shop: Any, key: Any
) -> None:
    sid, token = await start(client, shop), await proof(shop)
    path = f"{ROOT}/{sid}"
    shifts = ["morning", "night"]
    expected = shifts if band == "adult" else ["morning"]
    draft = {"answers": {"legal_age_band": band}, "shifts": shifts}
    saved = await client.patch(path, json={"otp_verification": token, "answers_partial": draft})
    assert saved.status_code == 200
    assert saved.json()["answers_partial"]["shifts"] == expected
    async with shop.session() as db:
        row = await db.get(ApplySession, sid)
        assert row
        assert row.answers_partial["shifts"] == expected
        # Draft written before shift eligibility was checked.
        row.answers_partial = {"shift": shifts, "answers": {"legal_age_band": band}}
    restored = await client.get(path, headers={PROOF: token})
    assert restored.json()["answers_partial"]["shift"] == expected
    body = submit_body(shop, token, sid)
    body["answers"] = [{"question_id": "legal_age_band", "value": band}]
    body["shift_availability"] = shifts
    submitted = await client.post("/v1/public/applications", headers=key(), json=body)
    assert submitted.status_code == 201
    app_id = submitted.json()["application_id"]
    async with shop.session() as db:
        entry = await db.get(Application, app_id)
        assert entry
        assert entry.shift_availability == expected
    corrected = await client.patch(
        "/v1/public/applications/" + submitted.json()["candidate_token"],
        json={"answers": [{"question_id": "legal_age_band", "value": "young_worker"}]},
    )
    assert corrected.status_code == 200
    async with shop.session() as db:
        entry = await db.get(Application, app_id)
        assert entry
        assert entry.shift_availability == ["morning"]


async def test_night_only_answer_retains_the_review_route(
    client: AsyncClient, shop: Any, key: Any
) -> None:
    sid, token = await start(client, shop), await proof(shop)
    body = submit_body(shop, token, sid)
    body["answers"] = [{"question_id": "legal_age_band", "value": "young_worker"}]
    body["shift_availability"] = ["night"]
    result = await client.post("/v1/public/applications", headers=key(), json=body)
    assert result.status_code == 201
    assert result.json()["actions"]["human_review"] is True
    async with shop.session() as db:
        entry = await db.get(Application, result.json()["application_id"])
        assert entry
        assert entry.shift_availability == []
        assert entry.status == "not_eligible"


@pytest.mark.parametrize("action", ["save", "submit", "direct"])
async def test_minimum_age_keeps_only_anonymous_outcome(
    action: str, client: AsyncClient, shop: Any, key: Any, core: Any
) -> None:
    owner, other = await proof(shop), await proof(shop, OTHER)
    sid = await start(client, shop)
    path = f"{ROOT}/{sid}"
    saved = await client.patch(path, json={"otp_verification": owner, "answers_partial": DRAFT})
    assert saved.status_code == 200

    async def attempt(token: str) -> Any:
        if action == "save":
            return await client.patch(
                path,
                json={
                    "otp_verification": token,
                    "request_continue_sms": True,
                    "answers_partial": {
                        "name": "Discard me",
                        "answers": {"legal_age_band": "under_15"},
                    },
                },
            )
        body = submit_body(shop, token, sid)
        if action == "direct":
            body.pop("apply_session_id")
        body["answers"] = [{"question_id": "legal_age_band", "value": "under_15"}]
        return await client.post("/v1/public/applications", headers=key(), json=body)

    if action != "direct":
        assert (await attempt(other)).status_code == 404
        assert (await client.get(path, headers={PROOF: owner})).json()["answers_partial"] == DRAFT
    token = other if action == "direct" else owner
    refused = await attempt(token)
    assert refused.status_code == 422
    assert refused.json()["code"] == "under_legal_age"
    assert "Discard me" not in refused.text
    assert (await attempt(token)).json()["code"] == "otp_invalid"
    assert not core.notices
    async with shop.session() as db:
        assert await db.get(OtpVerification, token) is None
        assert await db.scalar(select(Application.id)) is None
        assert await db.scalar(select(Applicant.id)) is None
        outcome = (
            await db.scalars(select(FunnelEvent).where(FunnelEvent.kind == "under_age"))
        ).one()
        assert outcome.tenant_id == shop.org
        assert outcome.requisition_id is None
        assert outcome.opening_id is None
        assert outcome.step is None
        row = await db.get(ApplySession, sid)
        if action == "direct":
            assert row
            assert row.answers_partial == DRAFT
        else:
            assert row is None
