"""Each branch controls its own booking window, independent of preference order."""

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from fori_api import clock
from fori_api.ids import new_id
from fori_api.models import Applicant, Application, Opening, Requisition, Slot
from fori_api.services import apply, config, scheduling, tokens

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def seed(shop: Any, prefs: tuple[str, ...]) -> tuple[str, str, dict[str, str]]:
    person = await shop.person("Sample", prefs=prefs, status="eligible")
    ids: dict[str, str] = {}
    async with shop.session() as session:
        for scope, group, value in [
            ("", "scheduling", config.SchedulingSettings(booking_cutoff_hours=6)),
            (shop.branches["here"], "branch", config.BranchSettings(booking_cutoff_hours=0)),
            (shop.branches["far"], "branch", config.BranchSettings(booking_cutoff_hours=12)),
        ]:
            await config.write(
                session,
                tenant_id=shop.org,
                group=group,
                scope_id=scope,
                value=value,
                if_match='"0"',
                user_id="admin",
            )
        for name, branch, hours in [
            ("closed", "far", 1),
            ("open", "here", 2),
            ("edge", "near", 6),
            ("default", "near", 7),
            ("later", "far", 14),
            ("latest", "here", 20),
        ]:
            ids[name] = new_id("slt")
            session.add(
                Slot(
                    id=ids[name],
                    tenant_id=shop.org,
                    branch_id=shop.branches[branch],
                    kind="group_interview",
                    starts_at=clock.now() + timedelta(hours=hours),
                    duration_min=50,
                    capacity=1,
                    effective_capacity=1,
                )
            )
        row = await session.get(Application, person)
        assert row
        token = await tokens.issue(session, row, "portal")
    return person, token, ids


@pytest.mark.parametrize("unavailable", ["closed", "filled", "draft", "suspended"])
async def test_invited_applicants_only_see_interviews_at_branches_still_booking(
    client: AsyncClient, shop: Any, unavailable: str
) -> None:
    person, token, ids = await seed(shop, ("here", "near", "far"))
    route = f"/v1/public/applications/{token}"
    trial = new_id("slt")
    async with shop.session() as session:
        opening = await session.get(Opening, shop.openings["here"])
        if unavailable == "suspended":
            opening.suspended = True
        else:
            opening.status = unavailable
        (await session.get(Opening, shop.openings["near"])).status = "paused"
        session.add(
            Slot(
                id=trial,
                tenant_id=shop.org,
                branch_id=shop.branches["here"],
                kind="trial_shift",
                starts_at=clock.now() + timedelta(days=2),
                duration_min=50,
                capacity=1,
                effective_capacity=1,
            )
        )
    expected = [ids["default"], ids["later"]]
    assert [s["slot_id"] for s in (await client.get(f"{route}/slots")).json()] == expected
    assert (
        await client.get(f"{route}/slots", params={"branch_id": shop.branches["here"]})
    ).json() == []
    trials = await client.get(f"{route}/slots", params={"kind": "trial_shift"})
    assert [s["slot_id"] for s in trials.json()] == [trial]
    [card] = (await client.get(f"/v1/public/me/{token}")).json()["applications"]
    assert card["actions"]["book"] is True
    assert {v["branch_id"] for v in card["verdicts"] if v["booking_open"]} == {
        shop.branches["far"],
        shop.branches["near"],
    }
    assert all(v["result"] == "eligible" for v in card["verdicts"])
    async with shop.session() as session:
        application = await session.get(Application, person)
        applicant = await session.get(Applicant, application.applicant_id)
        requisition = await session.get(Requisition, application.requisition_id)
        initial = await apply.result_view(session, application, applicant, requisition, token)
    assert [s["slot_id"] for s in initial["slots"]] == expected
    assert initial["actions"]["waitlist_branch_ids"] == []
    refused = await client.post(f"{route}/waitlist", json={"branch_id": shop.branches["here"]})
    assert refused.status_code == 410
    assert (
        await client.post(f"{route}/bookings", json={"slot_id": ids["default"]})
    ).status_code == 200


async def test_existing_hold_survives_close_but_no_new_move_to_closed_branches(
    client: AsyncClient, shop: Any
) -> None:
    _, token, ids = await seed(shop, ("here", "near", "far"))
    route = f"/v1/public/applications/{token}"
    booking = f"/v1/public/bookings/{token}"
    held = await client.post(f"{route}/bookings", json={"slot_id": ids["open"]})
    assert held.status_code == 200
    async with shop.session() as session:
        (await session.get(Opening, shop.openings["here"])).status = "filled"
        (await session.get(Opening, shop.openings["far"])).suspended = True
    confirmed = await client.post(
        f"{route}/bookings", json={"hold_token": held.json()["hold_token"]}
    )
    assert confirmed.status_code == 200
    offered = await client.post(f"{booking}/confirm", json={"answer": "reschedule"})
    assert [s["slot_id"] for s in offered.json()["alternatives"]] == [ids["default"]]
    moved = await client.post(f"{booking}/reschedule", json={"slot_id": ids["default"]})
    assert moved.status_code == 200


async def test_filled_branch_preserves_the_original_evaluation_without_booking(
    client: AsyncClient, shop: Any
) -> None:
    _, token, _ = await seed(shop, ("here",))
    async with shop.session() as session:
        (await session.get(Opening, shop.openings["here"])).status = "filled"
    [card] = (await client.get(f"/v1/public/me/{token}")).json()["applications"]
    assert card["verdicts"][0]["result"] == "eligible"
    assert card["actions"]["book"] is False
    assert card["actions"]["withdraw"] is True


async def test_a_waitlisted_interview_is_only_offered_while_accepting(
    client: AsyncClient, shop: Any, core: Any
) -> None:
    clock.freeze(clock.now().replace(hour=7, minute=0))
    _, token, ids = await seed(shop, ("here",))
    response = await client.post(
        f"/v1/public/applications/{token}/waitlist", json={"branch_id": shop.branches["here"]}
    )
    assert response.is_success
    entry_id = response.json()["entry_id"]
    async with shop.session() as session:
        (await session.get(Opening, shop.openings["here"])).status = "closed"
    async with shop.session() as session:
        assert await scheduling.offer_seat(session, core, ids["latest"]) is None
        (await session.get(Opening, shop.openings["here"])).status = "paused"
    async with shop.session() as session:
        # Pausing publication retains access for existing applicants.
        offer = await scheduling.offer_seat(session, core, ids["latest"])
        assert offer
        assert offer.id == entry_id
        assert offer.status == "offered"


@pytest.mark.parametrize("prefs", [("far", "near", "here"), ("here", "near", "far")])
async def test_cutoffs_apply_before_listing_in_any_order(
    client: AsyncClient, shop: Any, prefs: tuple[str, ...]
) -> None:
    person, token, ids = await seed(shop, prefs)
    route = f"/v1/public/applications/{token}"
    expected = [ids[name] for name in ("open", "default", "later", "latest")]
    result = await client.get(f"{route}/slots")
    assert result.status_code == 200
    assert [slot["slot_id"] for slot in result.json()] == expected
    async with shop.session() as session:
        application = await session.get(Application, person)
        assert application
        applicant = await session.get(Applicant, application.applicant_id)
        requisition = await session.get(Requisition, shop.requisition)
        assert applicant
        assert requisition
        initial = await apply.result_view(session, application, applicant, requisition, token)
        assert [slot["slot_id"] for slot in initial["slots"]] == expected
        assert initial["actions"]["waitlist_branch_ids"] == []
    assert (
        await client.post(f"{route}/bookings", json={"slot_id": ids["closed"]})
    ).status_code == 422
    hold = await client.post(f"{route}/bookings", json={"slot_id": ids["open"]})
    assert hold.status_code == 200
    done = await client.post(f"{route}/bookings", json={"hold_token": hold.json()["hold_token"]})
    assert done.status_code == 200
    booking = f"/v1/public/bookings/{token}"
    offered = await client.post(f"{booking}/confirm", json={"answer": "reschedule"})
    assert [slot["slot_id"] for slot in offered.json()["alternatives"]] == expected[1:]
    # The original branch still permits moving at two hours. The destination requires 12.
    moved = await client.post(f"{booking}/reschedule", json={"slot_id": ids["later"]})
    assert moved.status_code == 200
    assert moved.json()["slot"]["slot_id"] == ids["later"]


async def test_destination_with_shorter_deadline_cannot_bypass_original(
    client: AsyncClient,
    shop: Any,
) -> None:
    _, token, ids = await seed(shop, ("far", "near", "here"))
    route = f"/v1/public/applications/{token}/bookings"
    hold = await client.post(route, json={"slot_id": ids["later"]})
    done = await client.post(route, json={"hold_token": hold.json()["hold_token"]})
    assert done.status_code == 200
    clock.travel(timedelta(hours=2))
    booking = f"/v1/public/bookings/{token}"
    assert (await client.get(booking)).json()["reschedules_left"] == 0
    options = await client.post(f"{booking}/confirm", json={"answer": "reschedule"})
    assert options.status_code == 200
    assert options.json()["alternatives"] == []
    refused = await client.post(f"{booking}/reschedule", json={"slot_id": ids["latest"]})
    assert refused.status_code == 422
    assert (await client.get(booking)).json()["booking_id"] == done.json()["booking_id"]


async def test_full_slot_offers_only_available_branches_in_time_order(
    client: AsyncClient,
    shop: Any,
) -> None:
    _, token, ids = await seed(shop, ("far", "near", "here"))
    person = await shop.person("Contender", prefs=("far", "near", "here"), status="eligible")
    async with shop.session() as session:
        application = await session.get(Application, person)
        assert application
        other = await tokens.issue(session, application, "portal")
    body = {"slot_id": ids["later"]}
    held = await client.post(f"/v1/public/applications/{token}/bookings", json=body)
    assert held.status_code == 200
    conflict = await client.post(f"/v1/public/applications/{other}/bookings", json=body)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "slot_full"
    expected = [ids[name] for name in ("open", "default", "latest")]
    assert [slot["slot_id"] for slot in conflict.json()["alternatives"]] == expected
    listed = await client.get(f"/v1/public/applications/{other}/slots")
    assert [slot["slot_id"] for slot in listed.json()] == expected
    held = await client.post(
        f"/v1/public/applications/{other}/bookings", json={"slot_id": ids["open"]}
    )
    assert held.status_code == 200
