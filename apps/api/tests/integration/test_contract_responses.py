"""Contract: every staff read endpoint answers with a body that matches its documented OpenAPI
schema, on real data (the schema the web apps' types are generated from)."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from fori_api import clock
from fori_api.db import tenant_session
from fori_api.ids import new_id
from fori_api.models.agents import AgentAction
from fori_api.models.decisions import OfferBatch
from fori_api.schemas.work import KadrJob, KadrJobPage
from fori_api.services import kadr, messaging
from fori_api.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.contract, pytest.mark.anyio]

SKIP = {
    "/v1/branches/import-template",  # text/csv
    "/v1/document-requests/{request_id}/items/{item_id}/view",  # needs a file id query
}


def validator_for(spec: dict[str, Any], schema: dict[str, Any]) -> Draft202012Validator:
    resource = Resource.from_contents(spec, default_specification=DRAFT202012)
    registry: Registry = Registry().with_resource("urn:fori-openapi", resource)
    return Draft202012Validator(_rebase(schema), registry=registry)


def _rebase(node: Any) -> Any:
    """Point ``#/components/...`` references at the registered OpenAPI document."""
    if isinstance(node, dict):
        return {
            k: (
                f"urn:fori-openapi{v}"
                if k == "$ref" and isinstance(v, str) and v.startswith("#")
                else _rebase(v)
            )
            for k, v in node.items()
        }
    if isinstance(node, list):
        return [_rebase(v) for v in node]
    return node


async def test_every_read_endpoint_matches_its_documented_schema(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person = await h.interviewed(client, as_user, world, "09120001234")
    as_user("usr_manager")
    decision = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/decisions", json={"type": "offer"}, headers=h.key()
        ),
        201,
    )
    request = await h.ok(
        await client.post(
            f"/v1/applications/{person['id']}/document-requests",
            json={"doc_types": ["health_card"]},
            headers=h.key(),
        ),
        201,
    )
    await h.ok(
        await client.post(
            f"/v1/public/applications/{person['candidate_token']}/messages",
            json={"text": "سلام"},
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_admin")
    export = await h.ok(
        await client.post("/v1/exports", json={"kind": "funnel"}, headers=h.key()), 202
    )
    upload = await h.ok(
        await client.post(
            "/v1/branches/import",
            files={
                "file": ("b.csv", "code,name,address\nNEW-01,تازه,خیابان یک".encode(), "text/csv")
            },
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_admin", scopes=frozenset({"fori.referrals:write"}))
    referral = await h.ok(
        await client.post(
            "/v1/referrals",
            json={"requisition_id": world["requisition_id"], "referral_ref": "ref-contract"},
            headers=h.key(),
        ),
        201,
    )
    as_user("usr_admin")
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        batch = OfferBatch(
            id=new_id("ofb"),
            tenant_id=people.org("org_test"),
            offer_ids=[decision["draft_offer_id"]],
            channels=["sms"],
            created_by_type="user",
            created_by_id=people.uid("usr_manager"),
        )
        session.add(batch)
        # what an agent's outward call leaves for a person (tests/integration/test_mcp.py)
        action = AgentAction(
            id=new_id("aga"),
            tenant_id=people.org("org_test"),
            tool="publish_opening",
            authority="outward",
            arguments={"requisition_id": world["requisition_id"]},
            summary={"title": "صندوقدار", "branch_ids": [world["a"]]},
            requested_by=people.uid("usr_hq"),
            requested_by_type="agent",
            agent="agt_contract",
            expires_at=clock.now() + timedelta(days=1),
        )
        session.add(action)
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    threads = await h.ok(await client.get("/v1/inbox"))
    slots = await h.ok(
        await client.get("/v1/slots", params={"branch_id": world["a"], "from": "2026-11-01"})
    )
    detail = await h.ok(await client.get(f"/v1/applications/{person['id']}"))
    publications = await h.ok(
        await client.get(f"/v1/openings/{world['openings'][world['a']]}/publications")
    )
    guided = next(p for p in publications if p["channel"] == "guided_manual")
    replacement = await h.ok(
        await client.post(
            "/v1/replacements",
            json={
                "opening_id": world["openings"][world["b"]],
                "shift_key": "morning",
                "start_date": (clock.now().date() + timedelta(days=7)).isoformat(),
            },
            headers=h.key(),
        ),
        201,
    )
    ids = {
        "action_id": action.id,
        "applicant_id": detail["applicant_id"],
        "application_id": person["id"],
        "batch_id": batch.id,
        "branch_id": world["a"],
        "export_id": export["id"],
        "import_id": upload["id"],
        "item_id": request["items"][0]["item_id"],
        "offer_id": decision["draft_offer_id"],
        "opening_id": world["openings"][world["a"]],
        "publication_id": guided["id"],
        "referral_id": referral["id"],
        "region_id": world["region"],
        "replacement_id": replacement["id"],
        "request_id": request["id"],
        "requisition_id": world["requisition_id"],
        "slot_id": slots[0]["id"],
        "thread_id": threads[0]["id"],
        "year": "1405",
    }

    # The interviewed applicant is now at offer stage. Keep this one eligible and opted in.
    consenting = await h.apply_to(client, world, phone="09120001235", pool_opt_in=True)

    async def job_page(platform: Any, org_id: str, **params: Any) -> KadrJobPage:
        assert org_id == people.org("org_test")
        return KadrJobPage(items=[KadrJob(id="job_one", title="Support", status="open")])

    monkeypatch.setenv("FORI_KADR_API_URL", "https://kadr.invalid")
    get_settings.cache_clear()
    monkeypatch.setattr(kadr, "search_jobs", job_page)

    spec = app.openapi()
    checked: list[str] = []
    for path, operations in spec["paths"].items():
        operation = operations.get("get")
        if operation is None or path.startswith("/v1/public/") or path in SKIP:
            continue
        if "referral" in path:
            as_user("usr_admin", scopes=frozenset({"fori.referrals:write"}))
        elif "/ops/" in path:
            as_user("usr_ops", org=None, scopes=frozenset({"fori.ops:write"}))
        else:
            as_user("usr_admin")
        refs = ids
        if path.endswith(("/kadr-jobs", "/kadr-job-search")):
            refs = {**ids, "application_id": consenting["application_id"]}
        url = path.format_map(refs)
        params = {"from": "2026-11-01"} if path in ("/v1/bookings",) else {}
        if path == "/v1/waitlist":
            params = {"branch_id": world["a"]}
        response = await client.get(url, params=params)
        if response.status_code == 404 and path == "/v1/hires/{application_id}":
            continue  # not a hire yet: a documented problem
        assert response.status_code == 200, (
            f"GET {path}: {response.status_code} {response.text[:300]}"
        )
        content = operation["responses"]["200"].get("content", {})
        if "application/json" not in content or not response.headers["content-type"].startswith(
            "application/json"
        ):
            continue
        schema = content["application/json"].get("schema") or {}
        errors = sorted(validator_for(spec, schema).iter_errors(response.json()), key=str)
        assert not errors, f"GET {path} does not match its schema: {errors[0].message}"
        checked.append(path)
    assert len(checked) >= 60, checked


async def test_effectful_product_routes_replay_with_the_same_key(
    app: Any, client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    from fastapi.routing import APIRoute

    from fori_api.api import v1
    from fori_api.idempotency import IdempotentRoute

    effectful = [
        r
        for module in vars(v1).values()
        if hasattr(module, "router")
        for r in module.router.routes
        if isinstance(r, APIRoute) and (r.methods or set()) & {"POST", "PUT", "PATCH", "DELETE"}
    ]
    assert len(effectful) > 100
    assert [r.path for r in effectful if not isinstance(r, IdempotentRoute)] == []

    body = {
        "title": "نظافت‌کار",
        "employment_type": "part_time",
        "pay": {"min": 130_000_000, "period": "monthly", "insurance": True},
        "shifts": [{"name": "صبح", "weekdays": [0, 1, 2], "start": "06:00", "end": "12:00"}],
        "allocations": [{"branch_id": world["b"], "headcount": 1}],
    }
    key = h.key()
    first = await client.post("/v1/requisitions", json=body, headers=key)
    again = await client.post("/v1/requisitions", json=body, headers=key)
    assert first.status_code == again.status_code == 201
    assert again.json()["id"] == first.json()["id"]
    assert again.headers["idempotent-replayed"] == "true"
    drafts = await h.ok(await client.get("/v1/requisitions", params={"status": "draft"}))
    assert [r["id"] for r in drafts["items"]] == [first.json()["id"]]
    reused = await client.post("/v1/requisitions", json={**body, "title": "دیگر"}, headers=key)
    assert reused.status_code == 422
    assert reused.json()["code"] == "idempotency_key_reused"

    # a phone on a weak network retries the submission: one application, the same answer
    proof = await h.verified_phone(client, "09120005678")
    submission = {
        "requisition_id": world["requisition_id"],
        "otp_verification": proof,
        "name": "تلاش دوباره",
        "branch_prefs": [world["a"]],
        "shift_availability": ["morning"],
        "answers": [
            {"question_id": "legal_age_band", "value": "adult"},
            {"question_id": "shift_coverage", "value": 4},
        ],
        "consent": {"notice_version": "fori-notice-1405-11"},
    }
    retry_key = {**h.key(), **h.ip_of("09120005678")}
    applied = await client.post("/v1/public/applications", json=submission, headers=retry_key)
    retried = await client.post("/v1/public/applications", json=submission, headers=retry_key)
    assert applied.status_code == retried.status_code == 201
    assert retried.json()["application_id"] == applied.json()["application_id"]
    assert retried.headers["idempotent-replayed"] == "true"
