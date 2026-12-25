"""The booking engine against PostgreSQL: no overbooking under a race, holds that expire, the FIFO
waitlist, reschedules and moves, slot cancellation, check-in paths, no-shows and offline sync."""

import asyncio
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.db import tenant_session
from fori_api.models.scheduling import WaitlistEntry
from fori_api.services import messaging, scheduling
from fori_common.persian import to_latin_digits

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

TOMORROW_18 = "2026-11-02T18:00:00+03:30"
TOMORROW_19 = "2026-11-02T19:00:00+03:30"


async def manual_slot(
    client: AsyncClient, h: Any, branch_id: str, starts_at: str = TOMORROW_18, capacity: int = 1
) -> dict[str, Any]:
    return dict(
        await h.ok(
            await client.post(
                "/v1/slots",
                json={
                    "branch_id": branch_id,
                    "starts_at": starts_at,
                    "duration_min": 60,
                    "capacity": capacity,
                },
                headers=h.key(),
            ),
            201,
        )
    )


def phone_of(h: Any, i: int) -> str:
    """Applicant ``i`` of this test, on a number of its own: each applicant's texts land in
    their own Mailpit box, apart from other tests' applicants."""
    return f"{to_latin_digits(h.PHONE)[:-2]}{i + 50:02d}"


async def applicants(client: AsyncClient, world: dict[str, Any], h: Any, n: int) -> list[str]:
    tokens = []
    for i in range(n):
        result = await h.apply_to(client, world, phone=phone_of(h, i), name=f"متقاضی {i} تست")
        assert result["status"] == "eligible"
        tokens.append(result["candidate_token"])
    return tokens


async def hold_and_book(client: AsyncClient, h: Any, token: str, slot_id: str) -> dict[str, Any]:
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": slot_id},
            headers=h.key(),
        )
    )
    return dict(
        await h.ok(
            await client.post(
                f"/v1/public/applications/{token}/bookings",
                json={"hold_token": held["hold_token"]},
                headers=h.key(),
            )
        )
    )


async def test_five_people_racing_for_two_seats_get_two_holds(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"], capacity=2)
    assert slot["free"] == 2
    tokens = await applicants(client, world, h, 5)
    responses = await asyncio.gather(
        *(
            client.post(
                f"/v1/public/applications/{token}/bookings",
                json={"slot_id": slot["id"]},
                headers=h.key(),
            )
            for token in tokens
        )
    )
    assert sorted(r.status_code for r in responses) == [200, 200, 409, 409, 409]
    full = next(r.json() for r in responses if r.status_code == 409)
    assert full["code"] == "slot_full"
    assert full["waitlist_available"] is True
    assert full["alternatives"], "the nearest free slots come with the refusal"
    after = await h.ok(await client.get(f"/v1/slots/{slot['id']}"))
    assert (after["booked"], after["free"]) == (2, 0)


async def test_a_second_hold_replaces_the_first_and_an_expired_hold_frees_the_seat(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    first = await manual_slot(client, h, world["a"])
    second = await manual_slot(client, h, world["a"], starts_at=TOMORROW_19)
    [token, other] = await applicants(client, world, h, 2)
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": first["id"]},
            headers=h.key(),
        )
    )
    await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": second["id"]},
            headers=h.key(),
        )
    )
    assert (await h.ok(await client.get(f"/v1/slots/{first['id']}")))["free"] == 1
    stale = await client.post(
        f"/v1/public/applications/{token}/bookings",
        json={"hold_token": held["hold_token"]},
        headers=h.key(),
    )
    assert stale.status_code == 409  # the replaced hold is cancelled

    clock.travel(timedelta(minutes=11))
    assert await scheduling.expire_holds(app.state.sessionmaker, app.state.platform) == 1
    assert (await h.ok(await client.get(f"/v1/slots/{second['id']}")))["free"] == 1
    await hold_and_book(client, h, other, second["id"])
    assert (await h.ok(await client.get(f"/v1/slots/{second['id']}")))["free"] == 0


async def test_an_expired_hold_cannot_be_confirmed(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"])
    [token] = await applicants(client, world, h, 1)
    held = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": slot["id"]},
            headers=h.key(),
        )
    )
    clock.travel(timedelta(minutes=10, seconds=1))
    late = await client.post(
        f"/v1/public/applications/{token}/bookings",
        json={"hold_token": held["hold_token"]},
        headers=h.key(),
    )
    assert late.status_code == 410
    assert late.json()["code"] == "hold_expired"
    assert (await h.ok(await client.get(f"/v1/slots/{slot['id']}")))["free"] == 1


async def test_the_waitlist_is_first_in_first_out_and_a_decline_passes_the_seat_on(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"])
    booker, first, second = await applicants(client, world, h, 3)
    booked = await hold_and_book(client, h, booker, slot["id"])
    for token in (first, second):
        joined = await h.ok(
            await client.post(
                f"/v1/public/applications/{token}/waitlist",
                json={"branch_id": world["a"]},
                headers=h.key(),
            ),
            201,
        )
        assert joined["status"] == "waiting"
    line = await h.ok(await client.get("/v1/waitlist", params={"branch_id": world["a"]}))
    assert [row["position"] for row in line] == [1, 2]
    assert line[0]["first_name"] == "متقاضی"

    # the booker cancels: the seat is held for the first in line, who passes on it
    cancelled = await h.ok(
        await client.post(
            f"/v1/public/bookings/{booked['links']['confirm'].rsplit('/', 1)[1]}/cancel",
            headers=h.key(),
        )
    )
    assert cancelled["status"] == "cancelled"
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    offer = h.sent_link(phone_of(h, 1), "/w/")
    declined = await h.ok(
        await client.post(f"/v1/public/waitlist/{offer}/decline", headers=h.key())
    )
    assert declined["status"] == "declined"

    # …so it goes to the second person, who takes it; the first stays first in line
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    taken = await h.ok(
        await client.post(
            f"/v1/public/waitlist/{h.sent_link(phone_of(h, 2), '/w/')}/accept",
            headers=h.key(),
        )
    )
    assert taken["status"] == "booked"
    line = await h.ok(await client.get("/v1/waitlist", params={"branch_id": world["a"]}))
    assert len(line) == 1
    assert line[0]["status"] == "waiting"
    gone = await client.post(f"/v1/public/waitlist/{offer}/accept", headers=h.key())
    assert gone.status_code == 410


async def test_unanswered_waitlist_offers_expire_and_three_remove_the_person(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"])
    booker, waiting = await applicants(client, world, h, 2)
    booked = await hold_and_book(client, h, booker, slot["id"])
    await h.ok(
        await client.post(
            f"/v1/public/applications/{waiting}/waitlist",
            json={"branch_id": world["a"]},
            headers=h.key(),
        ),
        201,
    )
    await h.ok(
        await client.post(
            f"/v1/bookings/{booked['booking_id']}/cancel",
            json={"reason": "تغییر برنامه‌ی شعبه"},
            headers=h.key(),
        )
    )
    line = await h.ok(await client.get("/v1/waitlist", params={"branch_id": world["a"]}))
    assert line[0]["status"] == "offered"

    clock.travel(timedelta(minutes=31))
    assert await scheduling.expire_holds(app.state.sessionmaker, app.state.platform) == 1
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        entry = await session.scalar(select(WaitlistEntry))
        assert entry is not None
        assert (entry.status, entry.unanswered_offers) == ("waiting", 1)
        assert entry.declined_slot_ids == [slot["id"]]
        await scheduling._unanswered(session, entry, "slt_x")
        await scheduling._unanswered(session, entry, "slt_y")
        assert (entry.status, entry.left_reason) == ("left", "unanswered")
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    assert h.sent_link(phone_of(h, 1), "/me/")


async def test_reschedule_twice_then_the_limit(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_manager")
    slots = [
        await manual_slot(client, h, world["a"], starts_at=f"2026-11-0{day}T18:00:00+03:30")
        for day in (2, 3, 4, 5)
    ]
    [token] = await applicants(client, world, h, 1)
    booked = await hold_and_book(client, h, token, slots[0]["id"])
    assert booked["reschedules_left"] == 2
    confirm = booked["links"]["confirm"].rsplit("/", 1)[1]
    for target, left in ((slots[1], 1), (slots[2], 0)):
        moved = await h.ok(
            await client.post(
                f"/v1/public/bookings/{confirm}/reschedule",
                json={"slot_id": target["id"]},
                headers=h.key(),
            )
        )
        assert moved["reschedules_left"] == left
        assert moved["slot"]["slot_id"] == target["id"]
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    current = portal["applications"][0]["booking"]
    assert current["slot"]["slot_id"] == slots[2]["id"]
    assert current["qr_svg"].startswith("<svg")  # the attendance QR on the phone
    third = await client.post(
        f"/v1/public/bookings/{token}/reschedule",
        json={"slot_id": slots[3]["id"]},
        headers=h.key(),
    )
    assert third.status_code == 422
    assert third.json()["code"] == "reschedule_limit_reached"
    assert [
        s["free"] for s in [await h.ok(await client.get(f"/v1/slots/{s['id']}")) for s in slots]
    ] == [
        1,
        1,
        0,
        1,
    ]


async def test_the_24_hour_check(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"], starts_at="2026-11-03T18:00:00+03:30")
    other = await manual_slot(client, h, world["a"], starts_at="2026-11-04T18:00:00+03:30")
    [token] = await applicants(client, world, h, 1)
    booked = await hold_and_book(client, h, token, slot["id"])
    confirm = booked["links"]["confirm"].rsplit("/", 1)[1]
    options = await h.ok(
        await client.post(
            f"/v1/public/bookings/{confirm}/confirm",
            json={"answer": "reschedule"},
            headers=h.key(),
        )
    )
    assert other["id"] in {s["slot_id"] for s in options["alternatives"]}
    assert slot["id"] not in {s["slot_id"] for s in options["alternatives"]}
    mine = await h.ok(await client.get(f"/v1/public/bookings/{confirm}"))
    assert mine["status"] == "booked"
    qr = await h.ok(await client.get(f"/v1/public/bookings/{confirm}/qr"))
    assert qr["qr_token"].startswith(booked["booking_id"])
    assert qr["qr_svg"].startswith("<svg")
    assert "viewBox" in qr["qr_svg"]  # scales to its box
    gone = await h.ok(
        await client.post(
            f"/v1/public/bookings/{confirm}/confirm",
            json={"answer": "not_coming"},
            headers=h.key(),
        )
    )
    assert gone["status"] == "cancelled"
    assert (await h.ok(await client.get(f"/v1/slots/{slot['id']}")))["free"] == 1
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    assert portal["applications"][0]["status"] == "eligible"
    assert portal["applications"][0]["actions"]["book"] is True
    again = await client.post(
        f"/v1/public/bookings/{confirm}/confirm", json={"answer": "coming"}, headers=h.key()
    )
    assert again.status_code == 409


async def test_the_branch_proposes_a_move_and_it_happens_only_on_consent(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"])
    later = await manual_slot(client, h, world["a"], starts_at=TOMORROW_19)
    wrong = await h.ok(
        await client.post(
            "/v1/slots",
            json={
                "branch_id": world["a"],
                "kind": "trial_shift",
                "starts_at": "2026-11-02T09:00:00+03:30",
                "duration_min": 240,
                "capacity": 2,
                "trial_pay": 30_000_000,
            },
            headers=h.key(),
        ),
        201,
    )
    [token] = await applicants(client, world, h, 1)
    booked = await hold_and_book(client, h, token, slot["id"])
    refused = await client.post(
        f"/v1/bookings/{booked['booking_id']}/move", json={"slot_id": wrong["id"]}, headers=h.key()
    )
    assert refused.status_code == 422
    proposed = await h.ok(
        await client.post(
            f"/v1/bookings/{booked['booking_id']}/move",
            json={"slot_id": later["id"]},
            headers=h.key(),
        )
    )
    assert proposed["status"] == "proposed"
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    assert portal["applications"][0]["booking"]["proposed"]["slot_id"] == later["id"]
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    # the move's own SMS (its /c/ link is a move token), not the booking's confirmation before it
    offer = await h.sms(phone_of(h, 0), lambda text: "پیشنهاد می‌کند وقتت" in text)
    move = re.search(r"/c/(\S+)", offer).group(1)  # type: ignore[union-attr]
    declined = await h.ok(
        await client.post(
            f"/v1/public/bookings/{move}/move", json={"accept": False}, headers=h.key()
        )
    )
    assert declined["slot"]["slot_id"] == slot["id"]
    await h.ok(
        await client.post(
            f"/v1/bookings/{booked['booking_id']}/move",
            json={"slot_id": later["id"]},
            headers=h.key(),
        )
    )
    accepted = await h.ok(
        await client.post(
            f"/v1/public/bookings/{move}/move", json={"accept": True}, headers=h.key()
        )
    )
    assert accepted["slot"]["slot_id"] == later["id"]
    assert accepted["reschedules_left"] == 2, "a move the branch asked for is not the applicant's"
    nothing = await client.post(
        f"/v1/public/bookings/{token}/move", json={"accept": True}, headers=h.key()
    )
    assert nothing.status_code == 409


async def test_cancelling_a_slot_tells_bookers_and_holds_the_nearest_alternative(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"], capacity=2)
    [token] = await applicants(client, world, h, 1)
    await hold_and_book(client, h, token, slot["id"])
    response = await client.get(f"/v1/slots/{slot['id']}")
    missing = await client.patch(
        f"/v1/slots/{slot['id']}", json={"status": "cancelled", "reason": "تعمیرات"}
    )
    assert missing.status_code == 428
    stale = await client.patch(
        f"/v1/slots/{slot['id']}",
        json={"status": "cancelled", "reason": "تعمیرات"},
        headers={"If-Match": '"999"'},
    )
    assert stale.status_code == 412
    cancelled = await h.ok(
        await client.patch(
            f"/v1/slots/{slot['id']}",
            json={"status": "cancelled", "reason": "تعمیرات"},
            headers={"If-Match": response.headers["etag"]},
        )
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["free"] == 0
    await messaging.dispatch_due(app.state.sessionmaker, app.state.platform)
    await h.sms(phone_of(h, 0), lambda text: "تعمیرات" in text)
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    card = portal["applications"][0]
    assert card["waitlist"][0]["status"] == "offered", "an alternative seat is held for them"
    assert card["booking"]["status"] == "held"


async def test_capacity_changes_respect_bookings_and_feed_the_waitlist(
    people: Any,
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"], capacity=2)
    booker_a, booker_b, waiting = await applicants(client, world, h, 3)
    await hold_and_book(client, h, booker_a, slot["id"])
    await hold_and_book(client, h, booker_b, slot["id"])
    await h.ok(
        await client.post(
            f"/v1/public/applications/{waiting}/waitlist",
            json={"branch_id": world["a"]},
            headers=h.key(),
        ),
        201,
    )
    etag = (await client.get(f"/v1/slots/{slot['id']}")).headers["etag"]
    below = await client.patch(
        f"/v1/slots/{slot['id']}", json={"capacity": 1}, headers={"If-Match": etag}
    )
    assert below.status_code == 422
    assert below.json()["code"] == "capacity_below_booked"
    raised = await h.ok(
        await client.patch(
            f"/v1/slots/{slot['id']}",
            json={"capacity": 3, "host_user_ids": [people.uid("usr_lead")]},
            headers={"If-Match": etag},
        )
    )
    assert raised["capacity"] == 3
    assert raised["host_user_ids"] == [people.uid("usr_lead")]
    line = await h.ok(await client.get("/v1/waitlist", params={"branch_id": world["a"]}))
    assert line[0]["status"] == "offered"


async def test_check_in_by_code_qr_and_hand_with_undo_and_no_shows(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"], capacity=4)
    one, two, three = await applicants(client, world, h, 3)
    first = await hold_and_book(client, h, one, slot["id"])
    second = await hold_and_book(client, h, two, slot["id"])
    third = await hold_and_book(client, h, three, slot["id"])
    early = await client.post(f"/v1/bookings/{third['booking_id']}/no-show", headers=h.key())
    assert early.status_code == 409

    codes = {b["checkin_code"] for b in (first, second, third)}
    unused = next(f"{n:04d}" for n in range(10_000) if f"{n:04d}" not in codes)
    clock.travel(timedelta(days=1, hours=8, minutes=5))  # 18:05 on the day
    as_user("usr_lead")
    wrong = await client.post(
        f"/v1/bookings/{first['booking_id']}/check-in",
        json={"method": "code", "code": unused},
        headers=h.key(),
    )
    assert wrong.status_code == 422
    by_code = await h.ok(
        await client.post(
            f"/v1/bookings/{first['booking_id']}/check-in",
            json={"method": "code", "code": first["checkin_code"]},
            headers=h.key(),
        )
    )
    assert (by_code["status"], by_code["late"], by_code["duplicate"]) == ("attended", True, False)
    again = await h.ok(
        await client.post(
            f"/v1/slots/{slot['id']}/check-in",
            json={"code": first["checkin_code"]},
            headers=h.key(),
        )
    )
    assert again["duplicate"] is True
    qr = await h.ok(await client.get(f"/v1/public/bookings/{two}/qr"))
    by_qr = await h.ok(
        await client.post(
            f"/v1/slots/{slot['id']}/check-in", json={"qr_token": qr["qr_token"]}, headers=h.key()
        )
    )
    assert by_qr["status"] == "attended"
    bad_qr = await client.post(
        f"/v1/bookings/{third['booking_id']}/check-in",
        json={"method": "qr", "qr_token": qr["qr_token"]},
        headers=h.key(),
    )
    assert bad_qr.status_code == 422
    unknown = await client.post(
        f"/v1/slots/{slot['id']}/check-in", json={"code": unused}, headers=h.key()
    )
    assert unknown.status_code == 404
    nothing = await client.post(f"/v1/slots/{slot['id']}/check-in", json={}, headers=h.key())
    assert nothing.status_code == 422

    undone = await h.ok(
        await client.post(f"/v1/bookings/{first['booking_id']}/undo-check-in", headers=h.key())
    )
    assert undone["status"] == "booked"
    no_show = await h.ok(
        await client.post(f"/v1/bookings/{third['booking_id']}/no-show", headers=h.key())
    )
    assert no_show["status"] == "no_show"
    fixed = await h.ok(
        await client.post(
            f"/v1/bookings/{third['booking_id']}/check-in",
            json={"method": "paper"},
            headers=h.key(),
        )
    )
    assert fixed["status"] == "attended"
    clock.travel(timedelta(hours=3))
    too_late = await client.post(
        f"/v1/bookings/{second['booking_id']}/undo-check-in", headers=h.key()
    )
    assert too_late.status_code == 409
    assert too_late.json()["code"] == "undo_window_passed"
    attendance = await h.ok(await client.get(f"/v1/slots/{slot['id']}/attendance"))
    assert sorted(r["status"] for r in attendance["rows"]) == ["attended", "attended", "booked"]
    printed = await h.ok(await client.get(f"/v1/slots/{slot['id']}/attendance/print"))
    assert printed["file_id"]
    day = await h.ok(await client.get("/v1/bookings", params={"day": "2026-11-02"}))
    assert len(day) == 3
    attended = await h.ok(
        await client.get("/v1/bookings", params={"day": "2026-11-02", "status": "attended"})
    )
    assert len(attended) == 2


async def test_the_no_show_sweep_offers_one_rebooking(
    app: Any,
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    h: Any,
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"])
    later = await manual_slot(client, h, world["a"], starts_at="2026-11-04T18:00:00+03:30")
    [token] = await applicants(client, world, h, 1)
    await hold_and_book(client, h, token, slot["id"])
    clock.travel(timedelta(days=1, hours=11))  # 21:00, two hours after the end
    assert await scheduling.mark_no_shows(app.state.sessionmaker) == 0
    clock.travel(timedelta(hours=2))
    assert await scheduling.mark_no_shows(app.state.sessionmaker) == 1
    portal = await h.ok(await client.get(f"/v1/public/me/{token}"))
    card = portal["applications"][0]
    assert card["rebook_allowed"] is True
    assert card["actions"]["book"] is True
    rebooked = await hold_and_book(client, h, token, later["id"])
    assert rebooked["status"] == "booked"
    again = await client.post(
        f"/v1/public/applications/{token}/bookings",
        json={"slot_id": slot["id"]},
        headers=h.key(),
    )
    assert again.status_code in (409, 410)


async def test_offline_sync_applies_in_order_and_reports_conflicts(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_manager")
    slot = await manual_slot(client, h, world["a"], capacity=3)
    one, two = await applicants(client, world, h, 2)
    first = await hold_and_book(client, h, one, slot["id"])
    second = await hold_and_book(client, h, two, slot["id"])
    await h.ok(
        await client.post(
            f"/v1/bookings/{second['booking_id']}/cancel",
            json={"reason": "درخواست متقاضی"},
            headers=h.key(),
        )
    )
    portal = await h.ok(await client.get(f"/v1/public/me/{one}"))
    application_id = portal["applications"][0]["application_id"]
    clock.travel(timedelta(days=1, hours=8))
    at = clock.now().isoformat()
    items = [
        {
            "idempotency_key": "op-0001-checkin",
            "op": "check_in",
            "client_at": at,
            "booking_id": first["booking_id"],
            "method": "manual",
        },
        {
            "idempotency_key": "op-0002-cancelled",
            "op": "check_in",
            "client_at": at,
            "booking_id": second["booking_id"],
        },
        {
            "idempotency_key": "op-0003-note",
            "op": "note",
            "client_at": at,
            "application_id": application_id,
            "note": "خوش‌برخورد و دقیق",
        },
        {
            "idempotency_key": "op-0004-decision",
            "op": "decision",
            "client_at": at,
            "application_id": application_id,
            "decision": {"type": "hold"},
        },
        {
            "idempotency_key": "op-0005-empty",
            "op": "decision",
            "client_at": at,
            "application_id": application_id,
        },
    ]
    synced = await h.ok(
        await client.post(
            "/v1/offline-sync", json={"device_id": "phone-1", "items": items}, headers=h.key()
        )
    )
    assert [r["result"] for r in synced["results"]] == [
        "applied",
        "conflict",
        "applied",
        "applied",
        "conflict",
    ]
    replay = await h.ok(
        await client.post(
            "/v1/offline-sync",
            json={"device_id": "phone-1", "items": items[:1]},
            headers=h.key(),
        )
    )
    assert replay["results"][0]["result"] == "duplicate"


async def test_slot_listing_generation_and_shift_lead_scope(
    people: Any, client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    as_user("usr_manager")
    hosted = await manual_slot(client, h, world["a"])
    etag = (await client.get(f"/v1/slots/{hosted['id']}")).headers["etag"]
    await h.ok(
        await client.patch(
            f"/v1/slots/{hosted['id']}",
            json={"host_user_ids": [people.uid("usr_lead")]},
            headers={"If-Match": etag},
        )
    )
    other = await manual_slot(client, h, world["a"], starts_at=TOMORROW_19)
    etag = (await client.get(f"/v1/slots/{other['id']}")).headers["etag"]
    await h.ok(
        await client.patch(
            f"/v1/slots/{other['id']}",
            json={"host_user_ids": [people.uid("usr_manager")]},
            headers={"If-Match": etag},
        )
    )
    duplicate = await client.post(
        "/v1/slots",
        json={
            "branch_id": world["a"],
            "starts_at": TOMORROW_18,
            "duration_min": 60,
            "capacity": 1,
        },
        headers=h.key(),
    )
    assert duplicate.status_code == 409
    preview = await h.ok(
        await client.post(
            "/v1/slots/generate",
            json={"branch_ids": [world["a"]], "horizon_days": 7, "dry_run": True},
            headers=h.key(),
        )
    )
    assert preview["dry_run"] is True
    assert preview["count"] == 0, "the rolling horizon is already generated"
    week = await h.ok(
        await client.get(
            "/v1/slots", params={"branch_id": world["a"], "from": "2026-11-02", "to": "2026-11-02"}
        )
    )
    assert {s["id"] for s in week} >= {hosted["id"], other["id"]}
    free = await h.ok(
        await client.get(
            "/v1/slots",
            params={"from": "2026-11-02", "to": "2026-11-02", "only_free": True},
        )
    )
    assert all(s["free"] > 0 for s in free)
    too_long = await client.get("/v1/slots", params={"from": "2026-11-01", "to": "2026-12-15"})
    assert too_long.status_code == 422

    as_user("usr_lead")
    mine = await h.ok(
        await client.get("/v1/slots", params={"from": "2026-11-02", "to": "2026-11-02"})
    )
    ids = {s["id"] for s in mine}
    assert hosted["id"] in ids
    assert other["id"] not in ids
    denied = await client.get(f"/v1/slots/{other['id']}")
    assert denied.status_code == 403
    assert denied.json()["code"] == "branch_scope_denied"
    lead_create = await client.post(
        "/v1/slots",
        json={"branch_id": world["a"], "starts_at": TOMORROW_19, "duration_min": 60, "capacity": 1},
        headers=h.key(),
    )
    assert lead_create.status_code == 403

    as_user("usr_manager_b")
    elsewhere = await client.post(
        "/v1/slots",
        json={"branch_id": world["a"], "starts_at": TOMORROW_19, "duration_min": 60, "capacity": 1},
        headers=h.key(),
    )
    assert elsewhere.status_code == 403


async def test_waitlist_removal_only_with_a_reason(
    client: AsyncClient, as_user: Callable[..., Any], world: dict[str, Any], h: Any
) -> None:
    [token] = await applicants(client, world, h, 1)
    entry = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/waitlist",
            json={"branch_id": world["a"]},
            headers=h.key(),
        ),
        201,
    )
    assert entry["first_in_line"] is True
    as_user("usr_manager")
    no_reason = await client.delete(f"/v1/waitlist/{entry['entry_id']}")
    assert no_reason.status_code == 422
    removed = await client.delete(
        f"/v1/waitlist/{entry['entry_id']}", params={"reason": "خودش زنگ زد"}
    )
    assert removed.status_code == 204
    assert await h.ok(await client.get("/v1/waitlist", params={"branch_id": world["a"]})) == []
    rejoined = await h.ok(
        await client.post(
            f"/v1/public/applications/{token}/waitlist",
            json={"branch_id": world["a"]},
            headers=h.key(),
        ),
        201,
    )
    assert rejoined["status"] == "waiting"
    not_mine = await client.post(
        f"/v1/public/applications/{token}/waitlist",
        json={"branch_id": "br_unknown"},
        headers=h.key(),
    )
    assert not_mine.status_code == 422
