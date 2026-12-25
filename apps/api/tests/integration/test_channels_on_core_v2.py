"""The company's own channel and the job boards on Resana Core v2: a Telegram, Bale or Eitaa
channel the company connected in Resana takes the ad through Core's connector (``post`` with an
"apply" button, ``update`` when the ad is filled), and a job board that has no API on Core v2 is
posted by hand with the guided pack, as the browser companion of the old Core is off by default.

Core v2 needs a bot token that Bale or Telegram verify to connect a channel, so these tests answer
``GET /connections`` and ``POST /connectors/{provider}/{action}`` with Core v2's shapes
(``tests/oldcore.py``); everything else reaches the real Core."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api.db import tenant_session
from fori_api.models.work import Task

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def actions(channels: Any, action: str) -> list[dict[str, Any]]:
    return [
        kwargs
        for name, kwargs in channels.calls
        if name == "connector_action" and kwargs["action"] == action
    ]


async def test_the_ad_goes_to_the_companys_channel_and_is_edited_when_filled(
    channels: Any, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    opening_id = world["openings"][world["a"]]
    opening = await h.ok(await client.get(f"/v1/openings/{opening_id}"))
    own = next(p for p in opening["publications"] if p["channel"] == "own_channel")
    assert own["status"] == "live"
    # the chain has two openings: each posted to the channel once
    assert len(channels.channel_posts) == 2
    post = next(
        p for p in channels.channel_posts if p["url"].endswith(f"/a/{own['tracking_code']}")
    )
    assert "صندوقدار" in post["text"]
    posted = next(
        c for c in actions(channels, "post") if c["idempotency_key"] == f"pub:{own['id']}:posted"
    )
    assert posted["provider"] == "bale"
    assert posted["payload"]["connection_id"] == "con_demo_bale"
    assert posted["payload"]["button_label"] == "ارسال درخواست"

    shown = {c["channel"]: c for c in await h.ok(await client.get("/v1/channels"))}
    assert shown["own_channel"]["available"] is True
    assert shown["own_channel"]["name"] == "کانال بله شرکت"
    assert shown["own_channel"]["connection_id"] == "con_demo_bale"
    assert (shown["board:bale"]["mode"], shown["board:bale"]["connection_id"]) == (
        "api",
        "con_demo_bale",
    )
    assert "board:telegram" not in shown
    # no browser companion on Core v2: a job board is posted by hand
    assert shown["board:divar"]["mode"] == "guided_manual"
    assert shown["board:jobinja"]["mode"] == "guided_manual"
    assert "companion" not in shown["board:divar"] or shown["board:divar"]["companion"] is None

    telegram = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:telegram"},
            headers=h.key(),
        ),
        201,
    )
    assert telegram["status"] == "unavailable"
    assert "telegram" in telegram["error"]
    bale = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:bale"},
            headers=h.key(),
        ),
        201,
    )
    assert (bale["mode"], bale["status"]) == ("api", "live")
    assert len(channels.channel_posts) == 3

    await h.ok(await client.post(f"/v1/openings/{opening_id}/close", headers=h.key()))
    edits = actions(channels, "update")
    assert {e["idempotency_key"] for e in edits} == {
        f"pub:{own['id']}:closed",
        f"pub:{bale['id']}:closed",
    }
    edited = {e["payload"]["external_ref"] for e in edits}
    assert [
        p["text"].startswith("✅ تکمیل شد") for p in channels.channel_posts if p["id"] in edited
    ]
    assert all(
        p["text"].startswith("✅ تکمیل شد") for p in channels.channel_posts if p["id"] in edited
    )
    other = [p for p in channels.channel_posts if p["id"] not in edited]
    assert len(other) == 1
    assert not other[0]["text"].startswith("✅"), "the other branch's ad stays"
    closed = await h.ok(await client.get(f"/v1/openings/{opening_id}/publications"))
    assert {p["status"] for p in closed if p["channel"] in ("own_channel", "board:bale")} == {
        "closed"
    }


async def test_a_channel_that_broke_in_resana_is_no_longer_offered(
    channels: Any, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    opening_id = world["openings"][world["b"]]
    opening = await h.ok(await client.get(f"/v1/openings/{opening_id}"))
    by_channel = {p["channel"]: p for p in opening["publications"]}
    assert by_channel["own_channel"]["status"] == "live"
    channels.channel_connections[0]["status"] = "broken"
    shown = {c["channel"]: c for c in await h.ok(await client.get("/v1/channels"))}
    assert shown["own_channel"]["available"] is False
    assert shown["own_channel"]["connection_id"] is None
    assert "board:bale" not in shown
    assert by_channel["resana"]["status"] == "published"
    assert by_channel["qr"]["status"] == "live"


async def test_a_job_board_without_an_api_is_posted_by_hand_with_the_guided_pack(
    app: Any, people: Any, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    opening_id = world["openings"][world["a"]]
    posted = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:divar"},
            headers=h.key(),
        ),
        201,
    )
    assert (posted["mode"], posted["status"]) == ("guided_manual", "awaiting_manual")
    pack = await h.ok(await client.get(f"/v1/publications/{posted['id']}/guided-pack"))
    assert posted["short_link"] in str(pack)
    async with tenant_session(app.state.sessionmaker, people.org("org_test")) as session:
        [task] = (await session.scalars(select(Task).where(Task.ref == posted["id"]))).all()
    assert task.kind == "post_guided"
    assert "دیوار" in task.title

    # nothing of the old Core's browser companion answers without the setting
    shown = await h.ok(await client.get(f"/v1/openings/{opening_id}/companion"))
    assert shown == {"available": False, "status": None, "tasks": []}
    assert (
        await client.post(f"/v1/publications/{posted['id']}/sync", headers=h.key())
    ).status_code == 409

    done = await h.ok(
        await client.post(
            f"/v1/publications/{posted['id']}/mark-posted",
            json={"external_url": "https://divar.ir/v/cashier"},
            headers=h.key(),
        )
    )
    assert done["status"] == "live"
    await h.ok(await client.post(f"/v1/openings/{opening_id}/close", headers=h.key()))
    closing = next(
        p
        for p in await h.ok(await client.get(f"/v1/openings/{opening_id}/publications"))
        if p["id"] == posted["id"]
    )
    assert closing["status"] == "removal_pending"


async def test_an_ad_posted_while_the_companion_was_on_is_closed_by_hand_when_it_is_off(
    app: Any,
    world: dict[str, Any],
    client: AsyncClient,
    h: Any,
    monkeypatch: pytest.MonkeyPatch,
    channels: Any,
) -> None:
    from fori_api.db import system_session
    from fori_api.models.hiring import Publication

    opening_id = world["openings"][world["a"]]
    posted = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:quera", "mode": "guided_manual"},
            headers=h.key(),
        ),
        201,
    )
    async with system_session(app.state.sessionmaker) as session:
        row = await session.get(Publication, posted["id"])
        assert row is not None
        row.mode, row.status = "companion", "live"
        row.links = {"manage_url": "https://quera.org/manage/1"}
    await h.ok(await client.post(f"/v1/openings/{opening_id}/close", headers=h.key()))
    async with system_session(app.state.sessionmaker) as session:
        row = await session.get(Publication, posted["id"])
        assert row is not None
        assert row.status == "closed"
        assert row.error == "the browser companion is off: close the ad on the board by hand"
    assert not [c for c in channels.calls if c[0].startswith("companion")]
