"""Branches and regions: codes and the QR code lock, archive rules, staff written to Core, shift
and capacity templates rebuilding slots, closures and short days that tell bookers, branch settings,
holidays, posters and the CSV import with a preview per row."""

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_regions_need_the_chain_plan_and_real_members(
    app: Any,
    people: Any,
    plan: Callable[[str], None],
    client: AsyncClient,
    world: dict[str, Any],
    h: Any,
) -> None:
    regions = await h.ok(await client.get("/v1/regions"))
    assert regions[0]["branch_count"] == 2
    assert regions[0]["manager_user_ids"] == [people.uid("usr_region")]
    stranger = await client.post(
        "/v1/regions", json={"name": "شرق", "manager_user_ids": ["usr_nobody"]}, headers=h.key()
    )
    assert stranger.status_code == 422
    current = await client.get(f"/v1/regions/{world['region']}")
    renamed = await h.ok(
        await client.patch(
            f"/v1/regions/{world['region']}",
            json={"name": "غرب و شمال تهران", "manager_user_ids": [people.uid("usr_hq")]},
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert renamed["manager_user_ids"] == [people.uid("usr_hq")]
    # Core's authorisation follows: the old region manager lost the relation, the new one has it
    region = f"region:{world['region']}"
    assert not await h.holds(app, people.uid("usr_region"), "manager", region)
    assert await h.holds(app, people.uid("usr_hq"), "manager", region)
    archived = await h.ok(
        await client.patch(
            f"/v1/regions/{world['region']}",
            json={"status": "archived"},
            headers={"If-Match": f'"{renamed["version"]}"'},
        )
    )
    assert archived["status"] == "archived"
    plan("fori-branch")  # no region managers on the Branch plan
    refused = await client.post("/v1/regions", json={"name": "شرق"}, headers=h.key())
    assert refused.status_code == 402
    assert refused.json()["feature"] == "region_manager"


async def test_branch_codes_lock_after_the_first_poster(
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    taken = await client.post(
        "/v1/branches",
        json={"code": "sdg-01", "name": "تکراری", "address_text": "تهران، خیابان آزادی"},
        headers=h.key(),
    )
    assert taken.status_code == 409
    created = await client.post(
        "/v1/branches",
        json={
            "code": "PRD-03",
            "name": "پردیس",
            "city": "پردیس",
            "address_text": "فاز ۱، بلوار اصلی",
        },
        headers=h.key(),
    )
    branch = await h.ok(created, 201)
    assert created.headers["location"] == f"/v1/branches/{branch['id']}"
    assert branch["public_code"].startswith("prd-03-")
    searched = await h.ok(await client.get("/v1/branches", params={"q": "پردیس"}))
    assert [b["id"] for b in searched["items"]] == [branch["id"]]
    by_region = await h.ok(await client.get("/v1/branches", params={"region_id": world["region"]}))
    assert len(by_region["items"]) == 2
    etag = (await client.get(f"/v1/branches/{branch['id']}")).headers["etag"]
    recoded = await h.ok(
        await client.patch(
            f"/v1/branches/{branch['id']}",
            json={
                "code": "PRD-04",
                "geo": {"lat": 35.74, "lng": 51.82},
                "region_id": world["region"],
            },
            headers={"If-Match": etag},
        )
    )
    assert recoded["code"] == "PRD-04"
    assert recoded["region_id"] == world["region"]
    poster = await client.get(f"/v1/branches/{branch['id']}/poster")
    assert poster.status_code == 200
    assert "<svg" in poster.text
    pdf = await h.ok(
        await client.get(
            f"/v1/branches/{branch['id']}/poster",
            params={"format": "pdf", "variant": "bw", "size": "A5"},
        )
    )
    assert (await h.download(pdf["url"])).content.startswith(b"%PDF")  # rendered by Core
    locked = await h.ok(await client.get(f"/v1/branches/{branch['id']}"))
    assert locked["code_locked"] is True
    refused = await client.patch(
        f"/v1/branches/{branch['id']}",
        json={"code": "PRD-05"},
        headers={"If-Match": f'"{locked["version"]}"'},
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "code_locked"
    landing = await h.ok(await client.get(f"/v1/public/branches/{branch['public_code']}/openings"))
    assert landing["openings"] == []
    assert landing["nearby"] == [], "no open ads in that city"

    as_user("usr_region")
    move = await client.patch(
        f"/v1/branches/{world['a']}",
        json={"region_id": None},
        headers={"If-Match": (await client.get(f"/v1/branches/{world['a']}")).headers["etag"]},
    )
    assert move.status_code == 403
    renamed = await h.ok(
        await client.patch(
            f"/v1/branches/{world['a']}",
            json={"phone": "02144000000"},
            headers={"If-Match": (await client.get(f"/v1/branches/{world['a']}")).headers["etag"]},
        )
    )
    assert renamed["phone"] == "02144000000"
    as_user("usr_lead")
    mine = await h.ok(await client.get("/v1/branches"))
    assert [b["id"] for b in mine["items"]] == [world["a"]]
    assert (await client.get(f"/v1/branches/{world['b']}")).status_code == 403


async def test_archiving_needs_a_quiet_branch(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    busy = await client.post(f"/v1/branches/{world['a']}/archive", headers=h.key())
    assert busy.status_code == 409
    assert busy.json()["code"] == "branch_in_use"
    await h.ok(
        await client.post(f"/v1/requisitions/{world['requisition_id']}/close", headers=h.key())
    )
    archived = await h.ok(await client.post(f"/v1/branches/{world['a']}/archive", headers=h.key()))
    assert archived["status"] == "archived"
    slots = await h.ok(
        await client.get(
            "/v1/slots", params={"branch_id": world["a"], "from": "2026-11-02", "to": "2026-11-02"}
        )
    )
    assert {s["status"] for s in slots} == {"cancelled"}
    landing = await h.ok(
        await client.get(
            f"/v1/public/branches/{world['branches']['SDG-01']['public_code']}/openings"
        )
    )
    assert landing["branch"]["status"] == "archived"
    archived_list = await h.ok(await client.get("/v1/branches", params={"status": "archived"}))
    assert [b["id"] for b in archived_list["items"]] == [world["a"]]
    restored = await h.ok(await client.post(f"/v1/branches/{world['a']}/restore", headers=h.key()))
    assert restored["status"] == "active"


async def test_staff_assignments_are_written_to_core(
    app: Any,
    people: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    unknown = await client.put(
        f"/v1/branches/{world['b']}/staff", json={"managers": ["usr_ghost"]}, headers=h.key()
    )
    assert unknown.status_code == 422
    staff = await h.ok(
        await client.put(
            f"/v1/branches/{world['b']}/staff",
            json={"managers": [people.uid("usr_manager")], "shift_leads": [people.uid("usr_lead")]},
            headers=h.key(),
        )
    )
    assert staff == {
        "managers": [people.uid("usr_manager")],
        "shift_leads": [people.uid("usr_lead")],
    }
    branch = f"branch:{world['b']}"
    assert await h.holds(app, people.uid("usr_manager"), "manager", branch)
    assert await h.holds(app, people.uid("usr_lead"), "shift_lead", branch)
    assert not await h.holds(app, people.uid("usr_manager_b"), "manager", branch)
    as_user("usr_manager_b")
    assert (await client.get(f"/v1/branches/{world['b']}")).status_code == 403
    as_user("usr_manager")
    assert (await h.ok(await client.get(f"/v1/branches/{world['b']}")))["managers"] == [
        people.uid("usr_manager")
    ]
    as_user("usr_hq")
    not_admin = await client.put(
        f"/v1/branches/{world['b']}/staff", json={"managers": []}, headers=h.key()
    )
    assert not_admin.status_code == 403


async def test_shift_and_capacity_templates_rebuild_future_slots(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    response = await client.get(f"/v1/branches/{world['b']}/shift-templates")
    assert await h.ok(response) == []
    shifts = await h.ok(
        await client.put(
            f"/v1/branches/{world['b']}/shift-templates",
            json={
                "items": [
                    {
                        "key": "morning",
                        "name": "صبح",
                        "weekdays": [0, 1, 2, 3, 4, 5],
                        "start": "07:00",
                        "end": "15:00",
                    },
                    {
                        "key": "night",
                        "name": "شب",
                        "weekdays": [0, 1, 2],
                        "start": "22:00",
                        "end": "06:00",
                    },
                ]
            },
            headers={"If-Match": response.headers["etag"]},
        )
    )
    assert [s["includes_night_hours"] for s in shifts] == [False, True]
    duplicate = await client.put(
        f"/v1/branches/{world['b']}/shift-templates",
        json={
            "items": [{"key": "a", "name": "x", "weekdays": [0], "start": "07:00", "end": "08:00"}]
            * 2
        },
        headers={"If-Match": '"0"'},
    )
    assert duplicate.status_code == 422

    as_user("usr_manager_b")
    current = await client.get(f"/v1/branches/{world['b']}/capacity-templates")
    before = await h.ok(current)
    assert len(before["items"]) == 1
    rebuilt = await h.ok(
        await client.put(
            f"/v1/branches/{world['b']}/capacity-templates",
            json={
                "items": [
                    {
                        "kind": "group_interview",
                        "weekdays": [0, 1, 2, 3, 4],
                        "start": "13:00",
                        "duration_min": 45,
                        "capacity": 6,
                        "overbook_cap": 1.0,
                    }
                ]
            },
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert rebuilt["slots_removed"] > 0
    assert rebuilt["slots_created"] > 0
    slots = await h.ok(
        await client.get(
            "/v1/slots", params={"branch_id": world["b"], "from": "2026-11-02", "to": "2026-11-08"}
        )
    )
    assert {s["display"].split()[-1] for s in slots} <= {"۱۳:۰۰"}
    stale = await client.put(
        f"/v1/branches/{world['b']}/capacity-templates",
        json={"items": []},
        headers={"If-Match": current.headers["etag"]},
    )
    assert stale.status_code == 412


async def test_closures_cancel_slots_and_short_days_keep_what_fits(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    result = await h.apply_to(client, world, phone="09125550001")
    slot = next(
        s
        for s in result["slots"]
        if s["branch_id"] == world["a"] and s["starts_at"].startswith("2026-11-02")
    )
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{result['candidate_token']}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=h.key(),
        )
    )
    await h.ok(
        await client.post(
            f"/v1/public/applications/{result['candidate_token']}/bookings",
            json={"hold_token": held["hold_token"]},
            headers=h.key(),
        )
    )
    as_user("usr_manager")
    closed = await h.ok(
        await client.post(
            f"/v1/branches/{world['a']}/closures",
            json={"day": "2026-11-02", "name": "تعمیرات برق"},
            headers=h.key(),
        ),
        201,
    )
    assert closed["slots_cancelled"] >= 2
    short = await h.ok(
        await client.post(
            f"/v1/branches/{world['a']}/closures",
            json={
                "day": "2026-11-03",
                "kind": "reduced_hours",
                "start": "10:00",
                "end": "14:00",
                "name": "نیم‌روز",
            },
            headers=h.key(),
        ),
        201,
    )
    assert short["slots_cancelled"] >= 1, "the 16:00 interview and the trial shift do not fit"
    days = await h.ok(
        await client.get(
            "/v1/slots", params={"branch_id": world["a"], "from": "2026-11-03", "to": "2026-11-03"}
        )
    )
    open_hours = sorted(s["display"].split()[-1] for s in days if s["status"] == "open")
    assert open_hours == ["۱۱:۰۰"]
    listed = await h.ok(await client.get(f"/v1/branches/{world['a']}/closures"))
    assert [c["kind"] for c in listed] == ["closure", "reduced_hours"]
    portal = await h.ok(await client.get(f"/v1/public/me/{result['candidate_token']}"))
    assert portal["applications"][0]["booking"]["status"] in ("cancelled", "held")
    other = await client.delete(
        f"/v1/branches/{world['b']}/closures/{closed['id']}", headers=h.key()
    )
    assert other.status_code == 403
    removed = await client.delete(
        f"/v1/branches/{world['a']}/closures/{closed['id']}", headers=h.key()
    )
    assert removed.status_code == 204
    as_user("usr_manager_b")
    wrong_branch = await client.delete(
        f"/v1/branches/{world['b']}/closures/{short['id']}", headers=h.key()
    )
    assert wrong_branch.status_code == 404


async def test_branch_settings_and_holidays(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_region")
    current = await client.get(f"/v1/branches/{world['a']}/settings")
    settings = await h.ok(current)
    assert settings["walk_in_enabled"] is True
    changed = await h.ok(
        await client.put(
            f"/v1/branches/{world['a']}/settings",
            json={
                **settings,
                "walk_in_enabled": False,
                "interviews_on_holidays": True,
                "send_link_daily_cap": 5,
            },
            headers={"If-Match": current.headers["etag"]},
        )
    )
    assert changed["interviews_on_holidays"] is True
    as_user("usr_manager")
    off = await client.post(
        "/v1/applications",
        json={
            "kind": "walk_in",
            "phone": "09125550002",
            "opening_id": world["openings"][world["a"]],
        },
        headers=h.key(),
    )
    assert off.status_code == 409
    as_user("usr_viewer")
    holidays = await h.ok(await client.get("/v1/calendar/holidays", params={"year": 1405}))
    assert holidays["days"]
    assert holidays["calendar_version"]


async def test_the_import_previews_every_row_and_commits_only_healthy_ones(
    client: AsyncClient, world: dict[str, Any], h: Any
) -> None:
    template = await client.get("/v1/branches/import-template")
    assert template.status_code == 200
    assert template.headers["content-type"].startswith("text/csv")
    header = template.text.splitlines()[0]
    rows = [
        header,
        "SDG-01,صادقیه نو,غرب تهران,تهران,صادقیه,بلوار کاشانی پلاک ۲,35.71,51.33,,,صبح: 07:00-15:00",
        "VNK-05,ونک,شمال تهران,تهران,ونک,میدان ونک,35.75,51.40,,02188000000,عصر: 15:00-23:00",
        "BAD CODE,بی‌نام,,,,خیابان,,,,,",
        "VNK-05,تکراری,,,,آدرس,,,,,",
        "GEO-09,جغرافیا,,,,آدرس,999,1,,,",
        "MAP-07,نقشه,,,,آدرس,,,ftp://map,,",
        "SHF-08,شیفت,,,,آدرس,,,,,صبح ساعت هفت",
    ]
    uploaded = await h.ok(
        await client.post(
            "/v1/branches/import",
            files={"file": ("branches.csv", "\n".join(rows).encode(), "text/csv")},
            headers=h.key(),
        ),
        201,
    )
    assert (uploaded["ok_count"], uploaded["error_count"]) == (2, 5)
    errors = {r["row"]: r["errors"] for r in uploaded["rows"] if r["errors"]}
    assert errors[4] == ["invalid_code"]
    assert errors[5][0].startswith("duplicate_code")
    assert errors[6] == ["invalid_geo"]
    assert errors[7] == ["broken_map_link"]
    assert errors[8][0].startswith("invalid_shift")
    preview = await h.ok(await client.get(f"/v1/branches/import/{uploaded['id']}"))
    assert preview["status"] == uploaded["status"]
    committed = await h.ok(
        await client.post(f"/v1/branches/import/{uploaded['id']}/commit", headers=h.key())
    )
    assert committed["committed_count"] == 2
    again = await h.ok(
        await client.post(f"/v1/branches/import/{uploaded['id']}/commit", headers=h.key())
    )
    assert again["committed_count"] == 2
    updated = await h.ok(await client.get(f"/v1/branches/{world['a']}"))
    assert updated["name"] == "صادقیه نو"
    regions = {r["name"] for r in await h.ok(await client.get("/v1/regions"))}
    assert "شمال تهران" in regions
    vanak = await h.ok(await client.get("/v1/branches", params={"q": "VNK"}))
    shifts = await h.ok(await client.get(f"/v1/branches/{vanak['items'][0]['id']}/shift-templates"))
    assert [s["name"] for s in shifts] == ["عصر"]
    broken = await client.post(
        "/v1/branches/import",
        files={"file": ("branches.xlsx", b"not a workbook", "application/vnd.ms-excel")},
        headers=h.key(),
    )
    assert broken.status_code == 422
