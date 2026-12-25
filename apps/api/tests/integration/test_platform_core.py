"""Fori's Platform client against the real Resana Core (the vendored ``platform/core``).

Every call Fori makes to ``/platform/v1`` is exercised here with the shape Fori sends and the fields
Fori reads, so this module is the executable contract between Fori and Core: when it fails, either
Core lacks the endpoint or shape (ask Core) or Fori calls it wrongly.
"""

import asyncio
import hashlib
import secrets
import time
from collections.abc import Callable
from typing import Any

import httpx
import jwt
import pytest
from fastapi import FastAPI
from prometheus_client import REGISTRY
from pydantic import SecretStr

from fori_api.errors import Problem
from fori_api.platform.http import HttpPlatform
from fori_api.platform.models import Notification, Recipient

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def _platform(app: FastAPI) -> Any:
    return app.state.platform


def _phone() -> tuple[str, str]:
    digits = f"98912{secrets.randbelow(10**7):07d}"
    return f"+{digits}", digits


async def test_identity_users_orgs_members_and_authz(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    org = people.org("org_test")
    admin, viewer = people.uid("usr_admin"), people.uid("usr_viewer")
    assert await platform.authz_check(
        subject=f"user:{admin}", relation="owner", object=f"org:{org}"
    )
    assert not await platform.authz_check(
        subject=f"user:{viewer}", relation="owner", object=f"org:{org}"
    )
    assert await platform.authz_check(
        subject=f"user:{viewer}", relation="member", object=f"org:{org}"
    )
    user = await platform.get_user(admin)
    assert user.name == "نگار احمدی"
    assert {(o.id, o.role) for o in user.orgs} >= {(org, "owner")}
    profile = await platform.org_profile(org)
    assert profile["name"] == "شرکت آزمایشی"
    assert profile["verified"] is True  # Resana operations verified the test chain
    members = {m.user_id: m.role for m in await platform.org_members(org)}
    assert members[admin] == "owner"
    assert members[people.uid("usr_lead")] == "interviewer"


async def test_a_call_without_its_core_scope_is_refused_and_reported(
    app: FastAPI, people: Any
) -> None:
    """Core checks the scope of every route. A client whose manifest lacks one (Pazira's lists
    no ``core.people:read``) is refused even with a fresh token; Fori logs the missing scope
    (``platform_scope_missing``) and counts it."""
    settings = _platform(app)._settings.model_copy(
        update={
            "platform_client_id": "pazira-api",
            "platform_client_secret": SecretStr("pazira-api-dev-secret"),
        }
    )
    sample = ("fori_platform_scope_missing_total", {"scope": "core.people:read"})
    before = REGISTRY.get_sample_value(*sample) or 0
    pazira = HttpPlatform(settings)
    try:
        with pytest.raises(Problem) as exc:
            await pazira.get_user(people.uid("usr_admin"))
    finally:
        await pazira.aclose()
    assert exc.value.status == 503
    assert REGISTRY.get_sample_value(*sample) == before + 1
    # Fori's own client lists it: the same call answers
    assert (await _platform(app).get_user(people.uid("usr_admin"))).name == "نگار احمدی"


async def test_relations_are_written_and_removed(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    lead = f"user:{people.uid('usr_lead')}"
    branch = f"branch:brn_{secrets.token_hex(6)}"
    org = people.org("org_test")
    await platform.authz_write(subject=lead, relation="shift_lead", object=branch, org_id=org)
    assert await platform.authz_check(
        subject=lead, relation="shift_lead", object=branch, org_id=org
    )
    await platform.authz_delete(subject=lead, relation="shift_lead", object=branch, org_id=org)
    platform._authz_cache.clear()
    assert not await platform.authz_check(
        subject=lead, relation="shift_lead", object=branch, org_id=org
    )


async def test_phone_codes_are_sent_and_verified(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    phone, digits = _phone()
    binding = hashlib.sha256(phone.encode()).hexdigest()
    started = time.time()
    challenge = await platform.send_otp(destination=phone, purpose="apply", binding=binding)
    assert challenge.id
    assert digits[-4:] not in challenge.destination_masked or "*" in challenge.destination_masked
    code = await asyncio.to_thread(
        people.core.mail_to,
        f"{digits}@{people.core.sms_domain}",
        after=started,
        pattern=r"\b(\d{6})\b",
    )
    assert (
        await platform.verify_otp(otp_id=challenge.id, code=f"{(int(code) + 1) % 10**6:06d}")
        is None
    )
    proof = await platform.verify_otp(otp_id=challenge.id, code=code)
    assert isinstance(proof, str)
    assert proof


async def test_applicant_sms_notifications_reach_the_phone(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    phone, digits = _phone()
    started = time.time()
    text = f"یادآوری مصاحبه {secrets.token_hex(3)}"
    notification_id = await platform.notify(
        Notification(
            recipient=Recipient(phone=phone),
            template="fori.reminder",
            data={"text": text},
            channels=["sms"],
            org_id=people.org("org_test"),
            respect_quiet_hours=False,
            idempotency_key=secrets.token_hex(8),
        )
    )
    assert notification_id
    delivered = await asyncio.to_thread(
        people.core.mail_to,
        f"{digits}@{people.core.sms_domain}",
        after=started,
        pattern=r"(یادآوری مصاحبه \w+)",
    )
    assert delivered == text


async def test_staff_notifications_by_template(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    notification_id = await platform.notify(
        Notification(
            recipient=Recipient(user_id=people.uid("usr_manager")),
            template="fori.review_requested",
            data={"application_id": "app_1", "branch_id": "brn_1"},
            channels=["in_app"],
            org_id=people.org("org_test"),
            idempotency_key=secrets.token_hex(8),
        )
    )
    assert notification_id


async def test_files_upload_download_and_delete(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    content = "کارت سلامت".encode() * 10
    file_id = await platform.store_file(
        filename="health-card.txt",
        content_type="text/plain",
        data=content,
        purpose="fori.document",
        org_id=people.org("org_test"),
    )
    url = await platform.file_url(file_id, ttl_seconds=60, org_id=people.org("org_test"))
    async with httpx.AsyncClient() as http:
        downloaded = await http.get(url)
    assert downloaded.status_code == 200
    assert downloaded.content == content
    await platform.delete_file(file_id, org_id=people.org("org_test"))


async def test_documents_are_rendered_from_fori_templates(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    file_id = await platform.render_document(
        template="fori.offer_letter",
        data={"name": "مهدیس رضایی", "role_title": "صندوقدار", "start_date": "۱۴۰۵/۰۹/۲۰"},
        org_id=people.org("org_test"),
    )
    assert file_id


async def test_consent_grants_are_created_and_revoked(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    grant_id = await platform.create_grant(
        subject=f"user:{people.uid('usr_member')}",
        audience=f"org:{people.org('org_test')}",
        purpose="fori_hire_handover",
        data=["name", "phone"],
        org_id=people.org("org_test"),
    )
    assert grant_id
    await platform.revoke_grant(grant_id)


async def test_entitlements_come_from_fori_plans(
    app: FastAPI, people: Any, plan: Callable[[str], None]
) -> None:
    """The plan Core holds for the organisation, from deploy/resana/product.yaml."""
    plan("fori-trial")
    trial = await _platform(app).entitlements(people.org("org_test"))
    assert trial.plan == "trial"
    assert trial.limits["active_branches"] == 3
    assert trial.limits["open_requisitions"] == 1
    assert not trial.has("mcp")
    plan("fori-enterprise")
    enterprise = await _platform(app).entitlements(people.org("org_test"))
    assert enterprise.limits["open_requisitions"] == -1, "no cap is written as -1 for Fori"
    assert enterprise.has("mcp")


async def test_usage_is_metered(app: FastAPI, people: Any) -> None:
    await _platform(app).report_usage(
        org_id=people.org("org_test"),
        metric="active_branch",
        quantity=2,
        idempotency_key=secrets.token_hex(8),
    )


async def test_ai_suggestions_degrade_to_nothing(app: FastAPI, people: Any) -> None:
    """Rules decide, models suggest: without a configured model Fori gets no suggestion, not an
    error."""
    platform = _platform(app)
    polished = await platform.polish_text(
        prompt="prompts/fori/ad_polish",
        text="کار در صندوق فروشگاه",
        fields={"role": "صندوقدار"},
        org_id=people.org("org_test"),
    )
    assert polished is None or isinstance(polished, str)


async def test_webhooks_lifecycle(app: FastAPI, people: Any) -> None:
    platform = _platform(app)
    org = people.org("org_test")
    created = await platform.create_webhook(
        org_id=org, url=people.core.hook_url, events=["fori.candidate.hired"]
    )
    assert created["id"]
    assert any(h["id"] == created["id"] for h in await platform.webhooks(org))
    await platform.delete_webhook(org_id=org, webhook_id=created["id"])


async def test_connections_are_listed(app: FastAPI, people: Any) -> None:
    assert await _platform(app).connections(people.org("org_test")) == []


async def test_unknown_ids_are_not_found(app: FastAPI) -> None:
    with pytest.raises(Problem) as missing:
        await _platform(app).get_user("usr_does_not_exist")
    assert missing.value.status == 404


async def test_a_token_for_kadr_is_issued_for_kadr_alone(app: FastAPI, people: Any) -> None:
    """The Kadr hand-over's token: Core's client credentials for another product. Kadr's manifest
    accepts kadr.transfers:write from Fori and Fori's client lists it, so Core issues a short token
    whose audience is Kadr only; Kadr checks it against Core's keys, and Core's own API refuses it."""
    token = await _platform(app).product_token(product="kadr", scope="kadr.transfers:write")
    keys = jwt.PyJWKClient(f"{people.core.url}/.well-known/jwks.json")
    key = await asyncio.to_thread(keys.get_signing_key_from_jwt, token)
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        audience="kadr",
        issuer=people.core.url,
    )
    assert claims["aud"] in ("kadr", ["kadr"])
    assert claims["azp"] == "fori-api"
    assert claims["scope"].split() == ["kadr.transfers:write"]
    assert claims["exp"] - claims["iat"] <= 300
    async with httpx.AsyncClient(timeout=10) as http:
        refused = await http.get(
            f"{people.core.platform_url}/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert refused.status_code == 401, refused.text
    with pytest.raises(Problem):  # Fori may not ask for what Kadr does not accept from it
        await _platform(app).product_token(product="kadr", scope="kadr.settings:write")
