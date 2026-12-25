"""Every tool of the manifest is called once, with valid values, against the real API and a real
database. A tool that calls a route that is gone, or sends it something it refuses, fails here.

Each call has records of its own, so one tool cannot spoil the next. A tool that waits for a person
is approved, because only then is its route called."""

import json
from datetime import UTC, datetime, timedelta
from functools import partial
from itertools import count
from typing import Any

import pytest
from fori_support import (
    Addresses,
    Call,
    NoValueError,
    Repeats,
    arguments,
    choices,
    example,
    refused,
)
from httpx import AsyncClient
from pydantic import TypeAdapter

from fori_api import clock
from fori_api import models as m
from fori_api.ids import new_id
from fori_api.mcp.catalog import ACTIONS
from fori_api.mcp.page_actions import api_routes, body_type
from fori_api.services.common import cipher

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
# tool -> why it cannot be called here
NOT_CALLED: dict[str, str] = {}
START = datetime.now(UTC).date() + timedelta(days=20)


async def world(shop: Any, case: int, *, draft_offer: bool = True) -> dict[str, Any]:
    """New records of every kind the tools name by id."""
    now, here = clock.now(), shop.branches["here"]
    people = {
        key: await shop.person(name, status=status)
        for key, name, status in (
            ("application_id", "سارا کریمی", "interviewed"),
            ("offered", "نیما رستگار", "on_hold"),
            ("booked", "لاله توانا", "booked"),
            ("waiting", "کیان فرهادی", "eligible"),
            ("asked", "پریسا نوید", "on_hold"),
        )
    }
    # Distinguish every tool and option even with the shared, frozen test clock.
    mark = f"c{case:06x}d"
    pay = {"min": 150_000_000, "max": None, "period": "monthly", "insurance": True}
    ids = {
        name: new_id(prefix)
        for name, prefix in {
            "region_id": "rgn",
            "own_branch": "brn",
            "slot_id": "slt",
            "other_slot": "slt",
            "booking_id": "bkg",
            "entry_id": "wte",
            "thread_id": "thr",
            "task_id": "tsk",
            "view_id": "viw",
            "publication_id": "pub",
            "offer_id": "ofr",
            "batch_id": "bat",
            "replacement_id": "rpl",
            "request_id": "drq",
            "review_id": "rev",
            "template_id": "tpl",
            "offer_template": "otp",
            "closure_id": "cls",
            "decision_id": "dec",
        }.items()
    }
    t: dict[str, Any] = {"tenant_id": shop.org}
    async with shop.session() as session:
        session.add(m.Region(id=ids["region_id"], name="مرکز", **t))
        session.add(
            m.Branch(
                id=ids["own_branch"],
                code=mark.upper(),
                public_code=mark,
                name="پاسداران",
                city="تهران",
                address_text="خیابان اصلی، پلاک ۲",
                **t,
            )
        )
        await session.flush()
        for name, days in (("slot_id", 3), ("other_slot", 4)):
            session.add(
                m.Slot(
                    id=ids[name],
                    branch_id=here,
                    kind="group_interview",
                    starts_at=now + timedelta(days=days, seconds=case),
                    duration_min=60,
                    capacity=5,
                    effective_capacity=5,
                    booked_count=1 if name == "slot_id" else 0,
                    **t,
                )
            )
        await session.flush()
        session.add_all(
            [
                m.Booking(
                    id=ids["booking_id"],
                    slot_id=ids["slot_id"],
                    application_id=people["booked"],
                    status="booked",
                    booked_at=now,
                    proposed_slot_id=ids["other_slot"],
                    **t,
                ),
                m.Decision(
                    id=ids["decision_id"],
                    application_id=people["asked"],
                    branch_id=here,
                    type="hold",
                    decided_by="admin",
                    decided_at=now,
                    previous_status="interviewed",
                    **t,
                ),
                m.WaitlistEntry(
                    id=ids["entry_id"], branch_id=here, application_id=people["waiting"], **t
                ),
                m.InboxThread(
                    id=ids["thread_id"],
                    branch_id=here,
                    application_id=people["application_id"],
                    channel="web",
                    sla_due_at=now + timedelta(hours=4),
                    **t,
                ),
                m.Task(
                    id=ids["task_id"],
                    branch_id=here,
                    kind="call",
                    ref=people["application_id"],
                    title="تماس با متقاضی",
                    assignee_id="admin",
                    due_at=now,
                    **t,
                ),
                m.SavedView(
                    id=ids["view_id"], owner_id="admin", resource="applications", name="من", **t
                ),
                m.Publication(
                    id=ids["publication_id"],
                    opening_id=shop.openings["here"],
                    channel=f"site-{mark}"[:12],
                    mode="guided_manual",
                    status="published",
                    tracking_code=mark,
                    **t,
                ),
                m.Offer(
                    id=ids["offer_id"],
                    application_id=people["offered"],
                    branch_id=here,
                    opening_id=shop.openings["here"],
                    role_title="صندوقدار",
                    shift={"key": "morning", "name": "صبح", "start": "07:00", "end": "15:00"},
                    pay_enc=cipher().encrypt(shop.org, json.dumps(pay)),
                    contract_type="part_time",
                    start_date=START,
                    response_hours=48,
                    created_by="admin",
                    status="draft" if draft_offer else "sent",
                    sent_at=None if draft_offer else now,
                    expires_at=None if draft_offer else now + timedelta(days=2),
                    **t,
                ),
                m.OfferBatch(
                    id=ids["batch_id"],
                    offer_ids=[ids["offer_id"]],
                    created_by_type="agent",
                    created_by_id="admin",
                    status="draft",
                    **t,
                ),
                m.Replacement(
                    id=ids["replacement_id"],
                    opening_id=shop.openings["here"],
                    branch_id=here,
                    reason="manual",
                    shift_key="morning",
                    start_date=START,
                    status="open",
                    **t,
                ),
                m.DocumentRequest(
                    id=ids["request_id"],
                    application_id=people["application_id"],
                    branch_id=here,
                    items=[{"id": "itm_1", "doc_type": "health_card", "status": "requested"}],
                    requested_by="admin",
                    due_at=now + timedelta(days=3),
                    status="open",
                    **t,
                ),
                m.ReviewRequest(
                    id=ids["review_id"],
                    application_id=people["application_id"],
                    reason="سابقه‌ام درست خوانده نشده است",
                    status="open",
                    due_at=now + timedelta(days=3),
                    **t,
                ),
                m.RoleTemplate(id=ids["template_id"], title=f"نقش {mark}", lint_version="1", **t),
                m.OfferTemplate(
                    id=ids["offer_template"], name="ساده", contract_type="part_time", **t
                ),
                m.BranchClosure(
                    id=ids["closure_id"],
                    branch_id=ids["own_branch"],
                    day=START,
                    kind="closure",
                    **t,
                ),
            ]
        )
    return {
        **ids,
        **people,
        "branch_id": here,
        "opening_id": shop.openings["here"],
        "requisition_id": shop.requisition,
        "item_id": "itm_1",
        "code": mark.upper()[::-1],
        "shift_key": "morning",
        "title": f"نقش تازه {mark}",
        "url": f"https://example.com/{mark}",
        "external_url": f"https://example.com/{mark}",
        "channel": "poster",
        "provider": "jobinja",
        "start": "09:00",
        "end": "13:00",
        "phone": "09121112233",
        "import_phone": f"09128{case:06d}",
        "expected_count": 1,
        "duration_min": 60,
        "weekdays": [0, 1],
        "user_id": "manager",
        "start_date": START.isoformat(),
        "type": "shift_coverage",
        "key": "morning",
        "condition": "فقط بانوان (بخش ویژه‌ی بانوان)",
    }


def table(w: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The values a schema alone cannot tell, by tool or by tool and choice."""
    return {
        "get_branch_funnel": {"branch_id": w["branch_id"]},
        "create_opening": {"title": "فروشنده"},
        "decide_application": {"type": "hold"},
        "update_many_applications": {"action": "hold"},
        "reply_to_applicant": {"template": "thanks"},
        "add_application_note": {"body": "دقیق و خوش‌برخورد"},
        "update_requisition": {"description": "کار در شعبه، با آموزش."},
        "update_offer_draft": {"response_hours": 24},
        "update_slot": {"capacity": 6},
        "set_my_preferences": {"notifications": {"inbox": ["push"]}},
        "set_opening_headcount": {"headcount": 2},
        "update_publication": {"declared_cost_toman": 1_000_000},
        "update_branch": {"branch_id": w["own_branch"], "district": "۳"},
        "change_branch": {"branch_id": w["own_branch"]},
        "set_branch_hours": {"branch_id": w["own_branch"]},
        "set_branch_staff": {"branch_id": w["own_branch"]},
        "delete_item": {"branch_id": w["own_branch"]},
        "save_offer_template": {"template_id": w["offer_template"]},
        "ask_replacements": {"application_ids": [w["asked"]]},
        "send_offer": {"offer_ids": [w["offer_id"]], "channels": ["sms"]},
        "check_ad_wording": {"title": "صندوقدار"},
        "import_applicant": {"applicant": {"name": "بهاره کاظمی", "phone": w["import_phone"]}},
    }


SENT_OFFER = {"withdraw_offer", "extend_offer", "record_start"}


async def approved(client: AsyncClient, act: Any, key: Any, held: dict[str, Any]) -> dict[str, Any]:
    act("admin")
    detail = f"/v1/agent-actions/{held['action_id']}"
    path = detail + "/approve"
    info = (await client.get(detail)).json()
    if info["approvals_required"] == 2:
        act("reviewer1")
        reviews: dict[str, Any] = {}
        if info["tool"] == "send_offer":
            offered = (
                await client.get(
                    "/v1/offers", params={"ready": True, "batch_id": info["summary"]["batch_id"]}
                )
            ).json()
            reviews = {"reviewed": {item["id"]: item["review"]["revision"] for item in offered}}
        first = await client.post(path, json={"expected_approvals": 0, **reviews}, headers=key())
        assert first.status_code == 200, first.text
        assert first.json()["status"] == "pending", first.text
        act("reviewer2")
        answer = await client.post(path, json={"expected_approvals": 1, **reviews}, headers=key())
    else:
        answer = await client.post(path, json={}, headers=key())
    act("admin", agent=True)
    data: dict[str, Any] = answer.json()
    if answer.status_code == 200 and not data.get("error"):
        return data
    problem = data.get("error") or data
    return {"error": {"status": problem.get("status", answer.status_code), **problem}}


async def test_every_tool_reaches_its_route_with_valid_values(
    tool: Call, act: Any, shop: Any, client: AsyncClient, key: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    repeats = Repeats(monkeypatch)
    addresses = Addresses(monkeypatch)
    act("admin", agent=True)
    listed = await client.post(
        "/mcp/",
        headers={"authorization": "Bearer x", "accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    tools = listed.json()["result"]["tools"]
    assert len(tools) > 100
    async with shop.session() as session:
        rules = {"id": new_id("rls"), "version": 1, "lint_version": "1"}
        session.add(m.RuleSet(tenant_id=shop.org, requisition_id=shop.requisition, **rules))
        requisition = await session.get(m.Requisition, shop.requisition)
        assert requisition is not None
        requisition.rule_set_version = 1
    cases = count(1)
    sent = await world(shop, next(cases), draft_offer=False)
    waits = await tool("withdraw_offer", key="every:first", offer_id=sent["offer_id"])
    failed: dict[str, str] = {}
    for listed_tool in tools:
        name = listed_tool["name"]
        if name in NOT_CALLED:
            continue
        choice, options = choices(listed_tool)
        for option in options:
            label = f"{name} {option}".strip()
            w = await world(shop, next(cases), draft_offer=name not in SENT_OFFER)
            w["action_id"] = waits["action_id"]
            fixed = table(w)
            given = {**fixed.get(name, {}), **fixed.get(label, {})}
            known = listed_tool["inputSchema"].get("properties", {})
            if choice:
                given[choice] = option
                given.update({n: w[n] for n in known if n in w and n not in given})
            try:
                if choice and "values" in known and "values" not in given:
                    choices_by_route = ACTIONS[name].route
                    assert isinstance(choices_by_route, dict)
                    route = api_routes()[choices_by_route[option]]
                    if (model := body_type(route)) is not None:
                        schema = TypeAdapter(model).json_schema()
                        given["values"] = example(schema, schema, "values", w)
                filled = arguments(listed_tool, w, given)
                if wrong := await addresses(ACTIONS.get(name), option, filled, partial(tool, name)):
                    failed[f"{label} address"] = wrong
                ask = partial(tool, name, key=f"every:{label}", **filled)
                answer = await ask()
            except NoValueError as exc:
                failed[label] = f"no value for {exc}"
                continue
            reads = listed_tool["annotations"]["readOnlyHint"]
            if not reads and (wrong := await repeats(ask, answer)):
                failed[label] = wrong
                continue
            if answer.get("status") == "pending_approval":
                answer = await approved(client, act, key, answer)
            if said := refused(answer):
                failed[label] = said
    assert failed == {}
    assert set(NOT_CALLED) <= {t["name"] for t in tools}
