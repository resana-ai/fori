"""The calls Fori, Moaref, Pazira and Niroo make, in the shapes each one sends, against the real
Core over Postgres, Valkey and Mailpit. Products register their plans the way they do in
production (``PUT /products/{id}``); SMS goes through the e-mail gateway and is read back from
Mailpit."""

import secrets
from typing import Any

import pytest
from harness import Core, Person, accept_invitation, new_org, service, sign_up

pytestmark = pytest.mark.integration

V1 = "/platform/v1"


def _plans(product: str) -> dict[str, Any]:
    return {
        "unlimited_limit": -1,
        "limits": {
            "seats": {"en": "Seats", "fa": "صندلی", "kind": "count"},
            "sms": {"en": "SMS", "fa": "پیامک", "kind": "count", "unit": "sms"},
            "reports": {"en": "Reports", "fa": "گزارش", "kind": "flag"},
        },
        "plans": [
            {
                "id": f"{product}-free",
                "name_en": "Free",
                "name_fa": "رایگان",
                "default": True,
                "limits": {"seats": 3, "sms": 50},
            },
            {
                "id": f"{product}-pro",
                "name_en": "Pro",
                "name_fa": "حرفه‌ای",
                "price_month_irr": 1000,
                "limits": {"seats": None, "sms": None, "reports": 1},
            },
        ],
    }


async def _register(core: Core, product: str, client_id: str, **extra: Any) -> None:
    body = {**_plans(product), **extra}
    response = await core.http.put(
        f"{V1}/products/{product}", json=body, headers=await service(core, client_id)
    )
    assert response.status_code == 200, response.text


async def _owner_with_org(core: Core, name: str) -> tuple[Person, str]:
    person = await sign_up(core, name)
    org = await new_org(core, person, f"{name} Co")
    return person, org


async def test_fori_entitlements_usage_and_staff_plan_change(core: Core, staff: Person) -> None:
    await _register(core, "fori", "fori-api")
    _, org = await _owner_with_org(core, "Fori Owner")
    fori = await service(core, "fori-api")

    free = await core.http.get(f"{V1}/entitlements", params={"org_id": org}, headers=fori)
    assert free.status_code == 200, free.text
    assert free.json()["plan"] == "free"
    assert free.json()["limits"]["seats"] == 3
    assert free.json()["features"] == []

    used = await core.http.post(
        f"{V1}/usage",
        json={"metric": "reports_exported", "quantity": 2, "org_id": org},
        headers={**fori, "Idempotency-Key": "u-1"},
    )
    assert used.status_code == 202
    assert used.json()["replayed"] is False
    again = await core.http.post(
        f"{V1}/usage",
        json={"metric": "reports_exported", "quantity": 2, "org_id": org},
        headers={**fori, "Idempotency-Key": "u-1"},
    )
    assert again.json()["replayed"] is True

    refused = await core.http.post(
        f"{V1}/orgs/{org}/subscription",
        json={"product": "fori", "plan_id": "fori-pro"},
        headers=(await sign_up(core, "Not Staff")).auth(),
    )
    assert refused.status_code == 403
    moved = await core.http.post(
        f"{V1}/orgs/{org}/subscription",
        json={"product": "fori", "plan_id": "fori-pro"},
        headers=staff.auth(),
    )
    assert moved.status_code == 200, moved.text
    pro = (await core.http.get(f"{V1}/entitlements", params={"org_id": org}, headers=fori)).json()
    assert pro["plan"] == "pro"
    assert pro["limits"]["seats"] == -1  # Fori's manifest writes "no cap" as -1
    assert pro["features"] == ["reports"]
    assert pro["usage"]["reports_exported"] == 2


async def test_fori_notifies_members_and_texts_applicants(core: Core) -> None:
    await _register(core, "fori", "fori-api")
    owner, org = await _owner_with_org(core, "Fori Manager")
    fori = await service(core, "fori-api", org)

    sent = await core.http.post(
        f"{V1}/notifications",
        json={
            "user_ids": [owner.user_id],
            "kind": "fori.slot_booked",
            "title": {"fa": "نوبت رزرو شد", "en": "A slot was booked"},
            "link": "https://fori.resana.test/slots",
        },
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert sent.status_code == 202, sent.text
    templated = await core.http.post(
        f"{V1}/notifications",
        json={
            "recipient": {"user_id": owner.user_id},
            "template": "fori.offer_sent",
            "data": {"title": "Offer sent", "text": "Sara has an offer"},
            "channels": ["in_app"],
            "org_id": org,
        },
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert templated.status_code == 202, templated.text
    assert templated.json()["id"]
    inbox = (await core.http.get(f"{V1}/notifications", headers=owner.auth())).json()
    titles = {n["title"] for n in inbox["items"]}
    assert {"A slot was booked", "Offer sent"} <= titles or "نوبت رزرو شد" in titles
    assert inbox["unread"] >= 2

    texted = await core.http.post(
        f"{V1}/messages",
        json={
            "channel": "sms",
            "to": "09121234567",
            "subject": "Interview",
            "body": "Your interview is tomorrow at 10",
            "locale": "en",
            "transactional": True,
            "retain_recipient": False,
        },
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert texted.status_code == 202, texted.text
    message_id = texted.json()["id"]
    await core.deliver_mail()
    caught = await core.mailpit.texts_to("989121234567@sms.resana.test")
    assert any("interview is tomorrow" in (m.get("Text") or "") for m in caught)
    status = await core.http.get(f"{V1}/messages/{message_id}", headers=fori)
    assert status.json()["status"] in ("sent", "delivered")
    ent = (await core.http.get(f"{V1}/entitlements", headers=fori)).json()
    assert ent["usage"]["sms"] >= 1  # Core meters SMS itself


async def test_files_by_ticket_url_and_delete(core: Core) -> None:
    _, org = await _owner_with_org(core, "File Keeper")
    fori = await service(core, "fori-api", org)
    payload = b"name,phone\nSara,0912\n"
    ticket = await core.http.post(
        f"{V1}/files",
        json={
            "filename": "export.csv",
            "content_type": "text/csv",
            "size": len(payload),
            "purpose": "export",
            "org_id": org,
        },
        headers=fori,
    )
    assert ticket.status_code == 201, ticket.text
    file_id = ticket.json()["file_id"]
    put = await core.http.put(ticket.json()["upload_url"], content=payload)
    assert put.status_code == 204, put.text
    info = (await core.http.get(f"{V1}/files/{file_id}", headers=fori)).json()
    assert info["purpose"] == "export"
    link = await core.http.get(f"{V1}/files/{file_id}/url", params={"ttl": 60}, headers=fori)
    assert link.json()["ttl"] == 60
    fetched = await core.http.get(link.json()["url"])
    assert fetched.content == payload
    gone = await core.http.delete(f"{V1}/files/{file_id}", headers=fori)
    assert gone.status_code == 204
    assert (await core.http.get(f"{V1}/files/{file_id}", headers=fori)).status_code == 404

    direct = await core.http.post(
        f"{V1}/files/direct",
        files={"file": ("id.txt", b"national id scan", "text/plain")},
        data={"purpose": "new_hire_document", "org_id": org},
        headers=await service(core, "pazira-api", org),
    )
    assert direct.status_code == 201, direct.text
    assert direct.json()["scan"] in ("clean", "skipped", "pending")


async def test_webhook_alias_and_connection_list(core: Core) -> None:
    _, org = await _owner_with_org(core, "Hook Owner")
    fori = await service(core, "fori-api", org)
    made = await core.http.post(
        f"{V1}/webhooks",
        json={
            "org_id": org,
            "url": f"{core.base_url}/healthz",
            "events": ["fori.job.published"],
        },
        headers=fori,
    )
    assert made.status_code == 201, made.text
    hook = made.json()["id"]
    listed = (await core.http.get(f"{V1}/webhooks", params={"org_id": org}, headers=fori)).json()
    assert hook in {h["id"] for h in listed["items"]}
    paused = await core.http.patch(
        f"{V1}/webhook-subscriptions/{hook}", json={"active": False}, headers=fori
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["active"] is False
    assert (await core.http.delete(f"{V1}/webhooks/{hook}", headers=fori)).status_code == 204
    connections = await core.http.get(
        f"{V1}/connections", params={"org_id": org, "kind": "messenger"}, headers=fori
    )
    assert connections.status_code == 200, connections.text
    assert connections.json()["items"] == []


async def test_pazira_reads_a_fori_hire_only_with_consent(core: Core) -> None:
    _, org = await _owner_with_org(core, "Hire Owner")
    hired = await sign_up(core, "New Hire")
    fori = await service(core, "fori-api", org)
    pazira = await service(core, "pazira-api", org)
    put = await core.http.put(
        f"{V1}/hires/apl-1",
        json={
            "name": "Sara Ahmadi",
            "mobile": "09120000000",
            "position_title": "Cashier",
            "start_date": "2026-12-20",
            "resana_user_id": hired.user_id,
        },
        headers=fori,
    )
    assert put.status_code == 200, put.text
    blocked = await core.http.get(f"{V1}/products/fori/hires/apl-1", headers=pazira)
    assert blocked.status_code == 403
    grant = await core.http.post(
        f"{V1}/grants",
        json={"subject": hired.user_id, "audience": org, "purpose": "pazira.onboarding"},
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert grant.status_code == 201, grant.text
    read = await core.http.get(f"{V1}/products/fori/hires/apl-1", headers=pazira)
    assert read.status_code == 200, read.text
    assert read.json()["name"] == "Sara Ahmadi"
    assert read.json()["consent_grant_id"] == grant.json()["id"]
    other = await core.http.get(
        f"{V1}/products/fori/hires/apl-1", headers=await service(core, "moaref-api", org)
    )
    assert other.status_code == 403  # the grant is for Pazira, not every product
    active = await core.http.get(f"{V1}/products", params={"status": "active"}, headers=pazira)
    assert active.status_code == 200, active.text


async def test_a_grant_can_name_a_hire_of_someone_without_an_account(core: Core) -> None:
    _, org = await _owner_with_org(core, "Ref Owner")
    fori = await service(core, "fori-api", org)
    pazira = await service(core, "pazira-api", org)
    put = await core.http.put(
        f"{V1}/hires/apl-ref",
        json={"name": "Reza Karimi", "mobile": "09121111111", "position_title": "Driver"},
        headers=fori,
    )
    assert put.status_code == 200, put.text
    assert (
        await core.http.get(f"{V1}/products/fori/hires/apl-ref", headers=pazira)
    ).status_code == 403

    no_contact = await core.http.post(
        f"{V1}/grants",
        json={"subject": "hire:fori:apl-ref", "audience": org, "purpose": "pazira.onboarding"},
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert no_contact.status_code == 422, no_contact.text

    grant = await core.http.post(
        f"{V1}/grants",
        json={
            "subject": "hire:fori:apl-ref",
            "contact": "09121111111",
            "audience": org,
            "purpose": "pazira.onboarding",
        },
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert grant.status_code == 201, grant.text
    assert grant.json()["subject"] == "hire:fori:apl-ref"
    read = await core.http.get(f"{V1}/products/fori/hires/apl-ref", headers=pazira)
    assert read.status_code == 200, read.text
    assert read.json()["consent_grant_id"] == grant.json()["id"]

    unknown = await core.http.post(
        f"{V1}/grants",
        json={"subject": "user:usr_missing", "audience": org, "purpose": "pazira.onboarding"},
        headers={**fori, "Idempotency-Key": secrets.token_hex(8)},
    )
    assert unknown.status_code == 404, unknown.text


async def test_handoff_carries_a_file_to_another_product(core: Core) -> None:
    person = await sign_up(core, "Hand Off")
    ticket = await core.http.post(
        f"{V1}/files",
        json={"filename": "cv.txt", "content_type": "text/plain", "size": 9},
        headers=person.auth(),
    )
    assert ticket.status_code == 201, ticket.text
    await core.http.put(ticket.json()["upload_url"], content=b"my resume")
    started = await core.http.post(
        f"{V1}/products/kadr/handoffs",
        json={"file_id": ticket.json()["file_id"], "purpose": "import_resume"},
        headers=person.auth(),
    )
    assert started.status_code == 201, started.text
    assert started.json()["redirect_url"].endswith(started.json()["id"])
    kadr = await service(core, "kadr")
    claimed = await core.http.get(f"{V1}/handoffs/{started.json()['id']}", headers=kadr)
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["purpose"] == "import_resume"
    assert (await core.http.get(claimed.json()["file_url"])).content == b"my resume"


async def test_labor_law_packs_are_published_by_staff(core: Core, staff: Person) -> None:
    reader = await sign_up(core, "Pack Reader")
    body = {
        "year": 1405,
        "effective_from": "2026-03-21",
        "source_ref": "Supreme Labour Council resolution 1405",
        "reviewed_by": "Resana legal review",
        "values": {"minimum_monthly_wage_irr": 104000000, "housing_allowance_irr": 9000000},
    }
    refused = await core.http.post(
        f"{V1}/reference/labor-law/packs", json=body, headers=reader.auth()
    )
    assert refused.status_code == 403
    published = await core.http.post(
        f"{V1}/reference/labor-law/packs", json=body, headers=staff.auth()
    )
    assert published.status_code == 201, published.text
    version = published.json()["version"]
    assert version.endswith("-1405-r1")
    pazira = await service(core, "pazira-api")
    listed = await core.http.get(
        f"{V1}/reference/labor-law/packs", params={"year": 1405}, headers=pazira
    )
    assert listed.json()["items"][0]["version"] == version
    one = await core.http.get(f"{V1}/reference/labor-law/packs/{version}", headers=pazira)
    assert one.json()["values"]["minimum_monthly_wage_irr"] == 104000000
    holidays = await core.http.get(
        f"{V1}/reference/holidays", params={"year": 1405}, headers=pazira
    )
    assert holidays.status_code == 200, holidays.text


async def test_moaref_product_roles_and_applications(core: Core) -> None:
    owner, org = await _owner_with_org(core, "Roles Owner")
    member = await sign_up(core, "Team Member")
    invite = await core.http.post(
        f"{V1}/orgs/{org}/invitations",
        json={"email": member.email, "role": "viewer"},
        headers=owner.auth(org),
    )
    assert invite.status_code == 201, invite.text
    await accept_invitation(core, member)
    members = (await core.http.get(f"{V1}/orgs/{org}/members", headers=owner.auth(org))).json()
    assert member.user_id in {m["user_id"] for m in members["items"]}
    roles = await core.http.put(
        f"{V1}/orgs/{org}/members/{member.user_id}/product-roles",
        json={"product": "moaref", "roles": ["moaref_hr"]},
        headers=owner.auth(org),
    )
    assert roles.status_code == 200, roles.text
    read = await core.http.get(
        f"{V1}/orgs/{org}/members/{member.user_id}/product-roles",
        headers=await service(core, "moaref-api", org),
    )
    assert read.json()["roles"] == ["moaref_hr"]
