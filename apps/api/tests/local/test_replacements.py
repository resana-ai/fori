"""A lost offer opens a search; the list is ordered by facts the manager sees; a person asks; the
first yes takes the seat; the offer that follows is a draft."""

import asyncio
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api import clock
from fori_api.models import Application, Offer, Opening, Replacement, ScheduledMessage, Setting
from fori_api.services import offers

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
START = "2026-11-10"


async def sent_offer(client: AsyncClient, shop: Any, key: Any, application_id: str) -> str:
    drafted = await client.post(
        f"/v1/applications/{application_id}/offers",
        json={"shift_key": "morning", "start_date": START},
        headers=key(),
    )
    assert drafted.status_code == 201, drafted.text
    offer_id = str(drafted.json()["id"])
    sent = await client.post(
        "/v1/offers/send", json={"offer_ids": [offer_id], "expected_count": 1}, headers=key()
    )
    assert sent.status_code == 200, sent.text
    return offer_id


async def decline(shop: Any, offer_id: str) -> None:
    async with shop.session() as session:
        await offers.decline(session, await session.get(Offer, offer_id), None)


async def link_of(shop: Any, application_id: str) -> str:
    async with shop.session() as session:
        message = await session.scalar(
            select(ScheduledMessage).where(
                ScheduledMessage.application_id == application_id,
                ScheduledMessage.kind == "replacement",
            )
        )
    return str(message.data["variables"]["replace_url"].rsplit("/r/", 1)[1])


async def ask(client: AsyncClient, key: Any, row_id: str, ids: list[str]) -> Any:
    return await client.post(
        f"/v1/replacements/{row_id}/ask",
        json={"application_ids": ids, "expected_count": len(ids)},
        headers=key(),
    )


@pytest.fixture
async def search(client: AsyncClient, shop: Any, key: Any) -> Any:
    """``await search()``: Sara declined the offer at the branch, so a search is open."""

    async def make() -> str:
        sara = await shop.person("سارا کریمی")
        await decline(shop, await sent_offer(client, shop, key, sara))
        rows = (await client.get("/v1/replacements", params={"status": "open"})).json()
        assert [r["reason"] for r in rows] == ["declined"]
        return str(rows[0]["id"])

    return make


async def test_a_declined_offer_opens_a_search_ordered_by_visible_facts(
    client: AsyncClient, shop: Any, search: Any
) -> None:
    far = await shop.person("مینا", prefs=("far",))
    near = await shop.person("رضا", prefs=("near",))
    here = await shop.person("نگار")
    new = await shop.person("امید", status="eligible")
    night = await shop.person("کاوه", shifts=("night",))
    await shop.person("لیلا", status="booked")
    await shop.person("مهدی", status="on_hold", pending_outcome="queued")
    await shop.person("هانیه", status="needs_review")
    row_id = await search()
    found = (await client.get(f"/v1/replacements/{row_id}")).json()
    assert [c["application_id"] for c in found["candidates"]] == [here, near, far, new, night]
    facts = {c["application_id"]: c["facts"] for c in found["candidates"]}
    assert facts[here]["distance_km"] == 0
    assert 1 < facts[near]["distance_km"] < 4
    assert 14 < facts[far]["distance_km"] < 22
    assert facts[new]["interviewed"] is False
    assert facts[night]["shift_suits"] is False
    assert "score" not in str(found)


async def test_the_first_yes_takes_the_seat_and_gets_a_draft(
    client: AsyncClient, shop: Any, key: Any, search: Any, core: Any
) -> None:
    one, two = await shop.person("نگار"), await shop.person("رضا", prefs=("near",))
    row_id = await search()
    asked = await ask(client, key, row_id, [one, two])
    assert asked.status_code == 200, asked.text
    assert [i["state"] for i in asked.json()["invites"]] == ["open", "open"]
    assert asked.json()["candidates"] == []
    links = [await link_of(shop, i) for i in (one, two)]
    page = (await client.get(f"/v1/public/replacements/{links[0]}")).json()
    assert (page["state"], page["role_title"]) == ("open", "صندوقدار")
    assert page["branch"]["name"] == "صادقیه"
    answers = await asyncio.gather(
        *(
            client.post(f"/v1/public/replacements/{t}/answer", json={"yes": True}, headers=key())
            for t in links
        )
    )
    assert sorted(a.status_code for a in answers) == [200, 410]
    winner = (one, two)[[a.status_code for a in answers].index(200)]
    loser = links[[a.status_code for a in answers].index(410)]
    assert (await client.get(f"/v1/public/replacements/{loser}")).json()["state"] == "taken"
    assert "fori.replacement_taken" in [n.template for n in core.notices]
    drafted = await client.post(f"/v1/replacements/{row_id}/offer", headers=key())
    assert drafted.status_code == 201, drafted.text
    async with shop.session() as session:
        offer = await session.get(Offer, drafted.json()["offer_id"])
        assert (offer.application_id, offer.status) == (winner, "draft")
        assert (offer.branch_id, offer.start_date) == (shop.branches["here"], date(2026, 11, 10))
    again = await client.post(f"/v1/replacements/{row_id}/reopen", headers=key())
    assert again.status_code == 409


async def test_a_no_keeps_the_seat_open_and_a_late_yes_is_refused(
    client: AsyncClient, shop: Any, key: Any, search: Any
) -> None:
    one, two = await shop.person("نگار"), await shop.person("رضا")
    row_id = await search()
    await ask(client, key, row_id, [one, two])
    first, second = await link_of(shop, one), await link_of(shop, two)
    no = await client.post(
        f"/v1/public/replacements/{first}/answer", json={"yes": False}, headers=key()
    )
    assert no.json()["state"] == "no"
    item = (await client.get("/v1/replacements")).json()[0]
    assert (item["status"], item["asked"], item["said_no"]) == ("open", 2, 1)
    clock.freeze(clock.now().replace(day=2))
    late = await client.post(
        f"/v1/public/replacements/{second}/answer", json={"yes": True}, headers=key()
    )
    assert late.status_code == 410
    assert (await client.get(f"/v1/public/replacements/{second}")).json()["state"] == "late"


async def test_only_a_person_asks_and_only_in_their_branch(
    client: AsyncClient, shop: Any, key: Any, search: Any, as_user: Callable[..., None]
) -> None:
    one = await shop.person("نگار")
    row_id = await search()
    as_user("manager", agent="agent:niroo")
    refused = await ask(client, key, row_id, [one])
    assert refused.status_code == 403
    assert refused.json()["code"] == "human_action_required"
    as_user("manager_b")
    assert (await client.get("/v1/replacements")).json() == []
    assert (await client.get(f"/v1/replacements/{row_id}")).status_code == 403
    as_user("viewer")
    assert (await client.get("/v1/replacements")).status_code == 403
    as_user("manager")
    changed = await ask(client, key, row_id, [one, "app_unknown"])
    assert changed.status_code == 409
    async with shop.session() as session:
        assert (
            await session.scalars(
                select(ScheduledMessage.id).where(ScheduledMessage.kind == "replacement")
            )
        ).all() == []


async def test_nobody_under_18_is_listed_for_a_night_shift(
    client: AsyncClient, shop: Any, key: Any
) -> None:
    await shop.person("جوان", shifts=("night",), age="young_worker")
    adult = await shop.person("بزرگسال", shifts=("night",))
    body = {"opening_id": shop.openings["here"], "start_date": START}
    made = await client.post("/v1/replacements", json={**body, "shift_key": "night"}, headers=key())
    assert made.status_code == 201, made.text
    assert [c["application_id"] for c in made.json()["candidates"]] == [adult]
    unknown = await client.post(
        "/v1/replacements", json={**body, "shift_key": "noon"}, headers=key()
    )
    assert unknown.status_code == 422


async def test_a_no_start_frees_the_seat_only_when_a_person_asks(
    client: AsyncClient, shop: Any, key: Any, core: Any
) -> None:
    sara, other = await shop.person("سارا"), await shop.person("نگار")
    offer_id = await sent_offer(client, shop, key, sara)
    async with shop.session() as session:
        await offers.accept(session, core, await session.get(Offer, offer_id))
    full = await client.post(
        "/v1/replacements",
        json={"opening_id": shop.openings["here"], "shift_key": "morning", "start_date": START},
        headers=key(),
    )
    assert full.status_code == 409
    assert full.json()["code"] == "no_free_seat"
    recorded = await client.post(f"/v1/offers/{offer_id}/no-start", headers=key())
    assert recorded.status_code == 200, recorded.text

    async def filled() -> int:
        async with shop.session() as session:
            return int((await session.get(Opening, shop.openings["here"])).filled_count)

    row = (await client.get("/v1/replacements")).json()[0]
    assert row["reason"] == "no_start"
    assert await filled() == 1
    asked = await ask(client, key, row["id"], [other])
    assert asked.status_code == 200, asked.text
    assert await filled() == 0


async def test_a_person_not_interviewed_yet_is_interviewed_before_an_offer(
    client: AsyncClient, shop: Any, key: Any, search: Any
) -> None:
    new = await shop.person("امید", status="eligible")
    row_id = await search()
    await ask(client, key, row_id, [new])
    link = await link_of(shop, new)
    await client.post(f"/v1/public/replacements/{link}/answer", json={"yes": True}, headers=key())
    refused = await client.post(f"/v1/replacements/{row_id}/offer", headers=key())
    assert refused.status_code == 409
    assert refused.json()["code"] == "interview_first"
    again = await client.post(f"/v1/replacements/{row_id}/reopen", headers=key())
    assert again.status_code == 200
    assert again.json()["status"] == "open"


async def test_the_branch_can_turn_automatic_searches_off(
    client: AsyncClient, shop: Any, key: Any
) -> None:
    async with shop.session() as session:
        session.add(
            Setting(
                id="set_local",
                tenant_id=shop.org,
                key="scheduling",
                value={"replacement_search": False, "replacement_answer_hours": 3},
            )
        )
    sara = await shop.person("سارا")
    await decline(shop, await sent_offer(client, shop, key, sara))
    async with shop.session() as session:
        assert (await session.scalars(select(Replacement.id))).all() == []
        assert (await session.get(Application, sara)).status == "on_hold"
    made = await client.post(
        "/v1/replacements",
        json={"opening_id": shop.openings["here"], "shift_key": "morning", "start_date": START},
        headers=key(),
    )
    assert made.json()["answer_hours"] == 3
