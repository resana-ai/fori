"""Requisitions and openings: role templates, only allowed rules, the discrimination lint that
blocks publishing, transparent pay with the legal minimum, rules versions, preview and re-evaluation,
shares per branch, pause/resume/close, copies for the next peak, channels, posters and the
guided-publishing loop."""

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SHIFT = {
    "key": "morning",
    "name": "صبح",
    "weekdays": [0, 1, 2, 3, 4, 5],
    "start": "07:00",
    "end": "15:00",
}
PAY = {"min": 150_000_000, "max": 170_000_000, "period": "monthly", "insurance": True}


def draft_body(world: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "title": "انباردار",
        "description": "چیدمان قفسه‌ها و تحویل بار.",
        "employment_type": "full_time",
        "pay": PAY,
        "shifts": [SHIFT],
        "required_documents": ["national_id_card"],
        "allocations": [{"branch_id": world["a"], "headcount": 2}],
        "channels": ["resana", "guided_manual", "qr"],
        **changes,
    }


async def create(client: AsyncClient, h: Any, body: dict[str, Any]) -> Any:
    return await client.post("/v1/requisitions", json=body, headers=h.key())


async def test_role_templates_and_rules_that_are_not_allowed(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    templates = await h.ok(await client.get("/v1/role-templates"))
    assert {"cashier", "warehouse", "courier"} <= {t["id"] for t in templates if t["system"]}
    own = await h.ok(
        await client.post(
            "/v1/role-templates",
            json={
                "title": "باریستا",
                "default_shifts": [SHIFT],
                "default_documents": ["health_card"],
                "default_rules": [{"type": "shift_coverage", "params": {"min_per_week": 2}}],
            },
            headers=h.key(),
        ),
        201,
    )
    etag = f'"{own["version"]}"'
    assert (
        await client.patch(f"/v1/role-templates/{own['id']}", json={"title": "باریستای ارشد"})
    ).status_code == 428
    renamed = await h.ok(
        await client.patch(
            f"/v1/role-templates/{own['id']}",
            json={
                "title": "باریستای ارشد",
                "default_documents": ["health_card", "national_id_card"],
            },
            headers={"If-Match": etag},
        )
    )
    assert renamed["title"] == "باریستای ارشد"
    stale = await client.patch(
        f"/v1/role-templates/{own['id']}", json={"title": "دوباره"}, headers={"If-Match": etag}
    )
    assert stale.status_code == 412
    system = await client.patch("/v1/role-templates/cashier", json={"title": "x y"})
    assert system.status_code == 409
    bad_rule = await client.post(
        "/v1/role-templates",
        json={"title": "نگهبان", "default_rules": [{"type": "gender", "params": {"only": "man"}}]},
        headers=h.key(),
    )
    assert bad_rule.status_code == 422
    assert bad_rule.json()["code"] == "rule_not_allowed"

    from_template = await h.ok(
        await create(
            client,
            h,
            {
                "role_template_id": own["id"],
                "employment_type": "part_time",
                "pay": PAY,
                "allocations": [{"branch_id": world["a"], "headcount": 1}],
            },
        ),
        201,
    )
    assert from_template["title"] == "باریستای ارشد"
    assert from_template["required_documents"] == ["health_card", "national_id_card"]
    from_system = await h.ok(
        await create(
            client,
            h,
            {
                "role_template_id": "cashier",
                "employment_type": "part_time",
                "pay": PAY,
                "allocations": [{"branch_id": world["b"], "headcount": 1}],
            },
        ),
        201,
    )
    assert from_system["title"] == "صندوقدار"
    assert (
        await client.delete(f"/v1/role-templates/{own['id']}", headers=h.key())
    ).status_code == 204
    assert (await client.delete("/v1/role-templates/cashier", headers=h.key())).status_code == 409

    for rules, ordering in (
        ([{"type": "gender", "params": {}}], None),
        ([{"type": "shift_coverage", "params": {"min_per_week": 3}, "branch_ids": ["br_x"]}], None),
        (
            [
                {
                    "type": "custom_yes_no",
                    "params": {"key": f"q{i}", "question": "آیا موتور دارید؟", "required": "yes"},
                }
                for i in range(3)
            ],
            None,
        ),
        ([], ["height"]),
    ):
        refused = await create(client, h, draft_body(world, rules=rules, ordering=ordering))
        assert refused.status_code == 422, rules
        assert refused.json()["code"] == "rule_not_allowed"
    unknown = await create(
        client, h, draft_body(world, allocations=[{"branch_id": "br_nope", "headcount": 1}])
    )
    assert unknown.status_code == 422
    no_shifts = await create(client, h, draft_body(world, shifts=[]))
    assert no_shifts.status_code == 422


async def test_a_discriminatory_term_blocks_publishing_until_fixed(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    created = await create(client, h, draft_body(world, title="انباردار آقا"))
    requisition = await h.ok(created, 201)
    assert created.headers["location"] == f"/v1/requisitions/{requisition['id']}"
    assert requisition["status"] == "draft"
    assert any(f["severity"] == "block" for f in requisition["lint_findings"])
    blocked = await client.post(f"/v1/requisitions/{requisition['id']}/open", headers=h.key())
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "discriminatory_term"
    checked = await h.ok(
        await client.post(
            f"/v1/requisitions/{requisition['id']}/lint",
            json={"title": "انباردار", "description": "سابقه کار حداقل ۲ سال"},
            headers=h.key(),
        )
    )
    assert checked["blocking"] == 0
    with_rules = await h.ok(
        await client.post(
            f"/v1/requisitions/{requisition['id']}/lint",
            json={
                "title": "انباردار",
                "rules": [
                    {
                        "type": "custom_yes_no",
                        "params": {"key": "q1", "question": "آیا مجرد هستید؟", "required": "yes"},
                    }
                ],
            },
            headers=h.key(),
        )
    )
    assert with_rules["blocking"] >= 1
    assert all(f["field"].startswith("rules[") for f in with_rules["findings"])
    fixed = await h.ok(
        await client.patch(
            f"/v1/requisitions/{requisition['id']}",
            json={"title": "انباردار", "deadline": "2026-12-20"},
            headers={"If-Match": f'"{requisition["version"]}"'},
        )
    )
    assert fixed["lint_findings"] == []
    opened = await h.ok(
        await client.post(f"/v1/requisitions/{requisition['id']}/open", headers=h.key())
    )
    assert opened["status"] == "open"
    again = await client.post(f"/v1/requisitions/{requisition['id']}/open", headers=h.key())
    assert again.status_code == 409


async def test_pay_below_the_legal_minimum_needs_a_declared_basis(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    low = {"min": 60_000_000, "period": "monthly", "insurance": False}
    requisition = await h.ok(await create(client, h, draft_body(world, pay=low)), 201)
    assert requisition["pay_issues"] == ["below_minimum"]
    refused = await client.post(f"/v1/requisitions/{requisition['id']}/open", headers=h.key())
    assert refused.status_code == 422
    assert refused.json()["code"] == "pay_below_minimum"
    assert refused.json()["minimum"] == {"amount": 125_000_000, "currency": "IRR"}
    inverted = await h.ok(
        await create(
            client, h, draft_body(world, pay={**PAY, "min": 200_000_000, "max": 150_000_000})
        ),
        201,
    )
    assert (
        await client.post(f"/v1/requisitions/{inverted['id']}/open", headers=h.key())
    ).status_code == 422
    current = await client.get(f"/v1/requisitions/{requisition['id']}")
    declared = await h.ok(
        await client.patch(
            f"/v1/requisitions/{requisition['id']}",
            json={"pay": {**low, "basis": "پاره‌وقت روزانه ۴ ساعت"}},
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert declared["pay_issues"] == []
    await h.ok(await client.post(f"/v1/requisitions/{requisition['id']}/open", headers=h.key()))


async def test_rules_versions_preview_and_reevaluation_never_reject(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    rid = world["requisition_id"]
    booked = await h.apply_to(client, world, phone="09123330001")
    slot = booked["slots"][0]
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{booked['candidate_token']}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=h.key(),
        )
    )
    await h.ok(
        await client.post(
            f"/v1/public/applications/{booked['candidate_token']}/bookings",
            json={"hold_token": held["hold_token"]},
            headers=h.key(),
        )
    )
    eligible = await h.apply_to(client, world, phone="09123330002")
    current = await client.get(f"/v1/requisitions/{rid}/rules")
    rules = await h.ok(current)
    assert any(r["platform"] for r in rules["rules"])
    stricter = {
        "rules": [{"type": "shift_coverage", "params": {"min_per_week": 5}}],
        "ordering": ["applied_at", "shift_overlap"],
    }
    preview = await h.ok(
        await client.post(f"/v1/requisitions/{rid}/rules/preview", json=stricter, headers=h.key())
    )
    coverage = next(i for i in preview["impact"] if i["type"] == "shift_coverage")
    assert coverage["excluded"] is None, "fewer than 10 applicants: not enough data"
    assert preview["enough_data"] is False
    stale = await client.put(
        f"/v1/requisitions/{rid}/rules", json=stricter, headers={"If-Match": '"99"'}
    )
    assert stale.status_code == 412
    saved = await h.ok(
        await client.put(
            f"/v1/requisitions/{rid}/rules",
            json=stricter,
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert saved["version"] == rules["version"] + 1
    versions = await h.ok(await client.get(f"/v1/requisitions/{rid}/rules/versions"))
    assert [v["version"] for v in versions] == [saved["version"], rules["version"]]
    dry = await h.ok(
        await client.post(f"/v1/requisitions/{rid}/rules/reevaluate", json={}, headers=h.key())
    )
    assert (dry["dry_run"], dry["changed"], dry["flagged_bookings"]) == (True, 2, 1)
    real = await h.ok(
        await client.post(
            f"/v1/requisitions/{rid}/rules/reevaluate", json={"dry_run": False}, headers=h.key()
        )
    )
    assert real["to_not_eligible"] == 2
    detail = await h.ok(await client.get(f"/v1/applications/{booked['application_id']}"))
    assert detail["status"] == "booked", "a booking is never cancelled by a rule change"
    assert detail["needs_human_check"] is True
    other = await h.ok(await client.get(f"/v1/applications/{eligible['application_id']}"))
    assert other["status"] == "not_eligible"


async def test_shares_pause_resume_close_and_copies(
    plan: Callable[[str], None],
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    rid = world["requisition_id"]
    current = await client.get(f"/v1/requisitions/{rid}")
    shares = await h.ok(
        await client.put(
            f"/v1/requisitions/{rid}/allocations",
            json={
                "items": [{"branch_id": world["a"], "headcount": 3}],
                "reason": "شعبه‌ی تجریش تأمین شد",
            },
            headers={"If-Match": current.headers["etag"]},
        )
    )
    by_branch = {o["branch_id"]: o for o in shares["openings"]}
    assert by_branch[world["a"]]["headcount"] == 3
    assert by_branch[world["b"]]["status"] == "closed"
    assert [(c["from_headcount"], c["to_headcount"]) for c in shares["history"]] == [(1, 3), (2, 0)]
    history = await h.ok(await client.get(f"/v1/requisitions/{rid}/allocations"))
    assert len(history["history"]) == 2

    as_user("usr_manager")
    pubs = await h.ok(
        await client.get(f"/v1/openings/{world['openings'][world['a']]}/publications")
    )
    guided = next(p for p in pubs if p["channel"] == "guided_manual")
    await h.ok(
        await client.post(
            f"/v1/publications/{guided['id']}/mark-posted",
            json={"external_url": "https://divar.ir/v/sdg"},
            headers=h.key(),
        )
    )
    as_user("usr_admin")
    paused = await h.ok(await client.post(f"/v1/requisitions/{rid}/pause", headers=h.key()))
    assert paused["status"] == "paused"
    page = await h.ok(await client.get(f"/v1/public/openings/{world['slug_a']}"))
    assert page["status"] == "paused"
    assert page["questions"] is None
    closed_for_apply = await client.post(
        "/v1/public/applications",
        json={
            "requisition_id": rid,
            "otp_verification": await h.verified_phone(client, "09123330010"),
            "name": "دیرآمده",
            "branch_prefs": [world["a"]],
            "shift_availability": ["morning"],
            "answers": [],
            "consent": {"notice_version": "fori-notice-1405-11"},
        },
        headers={**h.key(), **h.ip_of("09123330010")},
    )
    assert closed_for_apply.status_code == 410
    resumed = await h.ok(await client.post(f"/v1/requisitions/{rid}/resume", headers=h.key()))
    assert resumed["status"] == "open"
    not_paused = await client.post(f"/v1/requisitions/{rid}/resume", headers=h.key())
    assert not_paused.status_code == 409
    closed = await h.ok(await client.post(f"/v1/requisitions/{rid}/close", headers=h.key()))
    assert closed["status"] == "closed"
    as_user("usr_manager")
    tasks = await h.ok(await client.get("/v1/tasks"))
    assert any(t["kind"] == "remove_guided" for t in tasks)
    as_user("usr_admin")
    page = await h.ok(await client.get(f"/v1/public/openings/{world['slug_a']}"))
    assert page["status"] == "closed"
    assert (
        await client.patch(
            f"/v1/requisitions/{rid}",
            json={"title": "x y z"},
            headers={"If-Match": f'"{closed["version"]}"'},
        )
    ).status_code == 409

    copy = await h.ok(await client.post(f"/v1/requisitions/{rid}/duplicate", headers=h.key()), 201)
    assert copy["copied_from"] == rid
    assert copy["pay_confirmed"] is False
    assert {o["branch_id"] for o in copy["openings"]} == {world["a"], world["b"]}
    unconfirmed = await client.post(f"/v1/requisitions/{copy['id']}/open", headers=h.key())
    assert unconfirmed.status_code == 409
    assert unconfirmed.json()["code"] == "pay_not_confirmed"
    await h.ok(
        await client.patch(
            f"/v1/requisitions/{copy['id']}",
            json={"pay_confirmed": True},
            headers={"If-Match": f'"{copy["version"]}"'},
        )
    )
    plan("fori-trial")  # one open requisition at a time: the copy takes it…
    opened = await h.ok(await client.post(f"/v1/requisitions/{copy['id']}/open", headers=h.key()))
    assert opened["status"] == "open"
    second = await h.ok(
        await client.post(f"/v1/requisitions/{rid}/duplicate", headers=h.key()), 201
    )
    await h.ok(
        await client.patch(
            f"/v1/requisitions/{second['id']}",
            json={"pay_confirmed": True},
            headers={"If-Match": f'"{second["version"]}"'},
        )
    )
    limited = await client.post(f"/v1/requisitions/{second['id']}/open", headers=h.key())
    assert limited.status_code == 402  # …and a second one waits for a bigger plan
    assert limited.json()["code"] == "plan_limit_reached"

    listing = await h.ok(await client.get("/v1/requisitions", params={"status": "closed"}))
    assert [r["id"] for r in listing["items"]] == [rid]
    searched = await h.ok(await client.get("/v1/requisitions", params={"q": "صندوق"}))
    assert len(searched["items"]) == 3
    as_user("usr_manager_b")
    theirs = await h.ok(await client.get("/v1/requisitions"))
    assert {r["id"] for r in theirs["items"]} == {rid, copy["id"], second["id"]}
    as_user("usr_viewer")
    assert (await client.get("/v1/requisitions")).status_code == 403


async def test_branch_managers_see_only_their_share(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    only_b = await h.ok(
        await create(
            client, h, draft_body(world, allocations=[{"branch_id": world["b"], "headcount": 1}])
        ),
        201,
    )
    as_user("usr_manager")
    denied = await client.get(f"/v1/requisitions/{only_b['id']}")
    assert denied.status_code == 403
    assert denied.json()["code"] == "branch_scope_denied"
    shared = await h.ok(await client.get(f"/v1/requisitions/{world['requisition_id']}"))
    assert [o["branch_id"] for o in shared["openings"]] == [world["a"]]
    cannot_draft = await create(client, h, draft_body(world))
    assert cannot_draft.status_code == 403
    as_user("usr_region")
    drafted = await h.ok(await create(client, h, draft_body(world)), 201)
    assert drafted["status"] == "draft"


async def test_ad_preview_and_ai_polish_that_must_keep_every_fact(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    rid = world["requisition_id"]
    preview = await h.ok(
        await client.post(
            f"/v1/requisitions/{rid}/ad-preview",
            json={"branch_ids": [world["a"]], "channels": ["own_channel", "guided_manual"]},
            headers=h.key(),
        )
    )
    assert [i["channel"] for i in preview["items"]] == ["own_channel", "guided_manual"]
    assert all("صادقیه" in i["text"] for i in preview["items"])
    # the test Core has no AI provider: the deterministic text stands and nothing is invented
    unavailable = await h.ok(
        await client.post(
            f"/v1/requisitions/{rid}/ad-preview",
            json={"polish": True, "branch_ids": [world["a"]], "channels": ["resana"]},
            headers=h.key(),
        )
    )
    assert unavailable["items"][0]["polished"] is None
    assert unavailable["items"][0]["match_ok"] is False


async def test_policy_reviews_are_requested_by_an_admin(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    rid = world["requisition_id"]
    review = await h.ok(
        await client.post(
            f"/v1/requisitions/{rid}/policy-reviews",
            json={
                "condition": "فقط بانوان (بخش بانوان)",
                "legal_basis": "آیین‌نامه‌ی اماکن ویژه‌ی بانوان",
            },
            headers=h.key(),
        ),
        201,
    )
    assert review["status"] == "pending"
    listed = await h.ok(await client.get(f"/v1/requisitions/{rid}/policy-reviews"))
    assert [r["id"] for r in listed] == [review["id"]]
    as_user("usr_hq")
    refused = await client.post(
        f"/v1/requisitions/{rid}/policy-reviews",
        json={"condition": "فقط آقایان", "legal_basis": "کار سنگین شبانه در انبار"},
        headers=h.key(),
    )
    assert refused.status_code == 403


async def test_openings_channels_posters_and_the_guided_loop(
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    opening_id = world["openings"][world["a"]]
    listed = await h.ok(await client.get("/v1/openings"))
    assert {o["opening_id"] for o in listed["items"]} == set(world["openings"].values())
    assert all(o["free_seats_7d"] > 0 for o in listed["items"])
    by_region = await h.ok(await client.get("/v1/openings", params={"region_id": world["region"]}))
    assert len(by_region["items"]) == 2
    one = await h.ok(
        await client.get(
            "/v1/openings",
            params={"branch_ids": [world["b"]], "requisition_id": world["requisition_id"]},
        )
    )
    assert [o["opening_id"] for o in one["items"]] == [world["openings"][world["b"]]]

    # An unconnected board offers a manual posting pack, never an automated post.
    channels = await h.ok(await client.get("/v1/channels"))
    boards = {c["channel"]: c for c in channels if c["channel"].startswith("board:")}
    assert "board:divar" in boards
    for board in boards.values():
        assert board["mode"] == "guided_manual"
        assert board["available"] is True
        assert board.get("connection_id") is None
    pubs = await h.ok(await client.get(f"/v1/openings/{opening_id}/publications"))
    guided = next(p for p in pubs if p["channel"] == "guided_manual")
    resana = next(p for p in pubs if p["channel"] == "resana")
    wrong = await client.post(
        f"/v1/publications/{resana['id']}/mark-posted",
        json={"external_url": "https://divar.ir/v/abc"},
        headers=h.key(),
    )
    assert wrong.status_code == 409
    as_user("usr_manager")
    posted = await h.ok(
        await client.post(
            f"/v1/publications/{guided['id']}/mark-posted",
            json={"external_url": "https://divar.ir/v/abc"},
            headers=h.key(),
        )
    )
    assert posted["status"] == "live"
    tasks = await h.ok(await client.get("/v1/tasks"))
    assert not any(t["kind"] == "post_guided" for t in tasks)
    svg = await client.get(
        f"/v1/openings/{opening_id}/poster", params={"variant": "bw", "size": "A5"}
    )
    assert svg.status_code == 200
    assert svg.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in svg.text
    as_user("usr_admin")
    current = await client.get(f"/v1/openings/{opening_id}")
    patched = await h.ok(
        await client.patch(
            f"/v1/publications/{guided['id']}",
            json={"declared_cost": 2_500_000},
            headers={"If-Match": f'"{posted["version"]}"'},
        )
    )
    assert patched["declared_cost"] == {"amount": 2_500_000, "currency": "IRR"}
    own = next(p for p in pubs if p["channel"] == "own_channel")  # no channel connected
    removed = await client.delete(f"/v1/publications/{own['id']}", headers=h.key())
    assert removed.status_code == 204

    as_user("usr_manager")
    paused = await h.ok(await client.post(f"/v1/openings/{opening_id}/pause", headers=h.key()))
    assert paused["status"] == "paused"
    twice = await h.ok(await client.post(f"/v1/openings/{opening_id}/pause", headers=h.key()))
    assert twice["status"] == "paused", "pausing again changes nothing"
    cannot_reopen = await client.post(f"/v1/openings/{opening_id}/reopen", headers=h.key())
    assert cannot_reopen.status_code == 403
    as_user("usr_region")
    reopened = await h.ok(await client.post(f"/v1/openings/{opening_id}/reopen", headers=h.key()))
    assert reopened["status"] == "open"
    current = await client.get(f"/v1/openings/{opening_id}")
    raised = await h.ok(
        await client.patch(
            f"/v1/openings/{opening_id}",
            json={"headcount": 4},
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert raised["headcount"] == 4
    closed = await h.ok(await client.post(f"/v1/openings/{opening_id}/close", headers=h.key()))
    assert closed["status"] == "closed"
    removal = await h.ok(await client.get(f"/v1/openings/{opening_id}/publications"))
    guided_after = next(p for p in removal if p["channel"] == "guided_manual")
    assert guided_after["status"] == "removal_pending"
    as_user("usr_manager")
    done = await h.ok(
        await client.post(f"/v1/publications/{guided_after['id']}/mark-removed", headers=h.key())
    )
    assert done["status"] == "removed"
    as_user("usr_manager_b")
    assert (await client.get(f"/v1/openings/{opening_id}")).status_code == 403
