"""Ads in the company's own messenger channels through the old Core's integrations hub (only with
``FORI_LEGACY_CORE_INTEGRATIONS``), and applicants read from a board page into an ad's review
queue (``import_applicant``, which needs no old Core)."""

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

from fori_api.errors import Problem

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def _hub(platform: Any, provider: str | None = None) -> list[dict[str, Any]]:
    return [
        kwargs
        for name, kwargs in platform.calls
        if name == "integration_call" and provider in (None, kwargs["provider"])
    ]


@pytest.fixture
def telegram(legacy: Any) -> Any:
    legacy.integrations["telegram"] = {"send_message": {"message_id": "501", "chat_id": "@j"}}
    return legacy


@pytest.fixture
def failing_bale(legacy: Any) -> Any:
    legacy.integrations["bale"] = {
        "send_message": Problem(503, "upstream-unavailable", "Resana Core is unavailable")
    }
    return legacy


async def test_the_companys_bot_posts_the_ad_and_marks_it_filled(
    telegram: Any,
    world: dict[str, Any],
    client: AsyncClient,
    as_user: Callable[..., Any],
    h: Any,
) -> None:
    opening_id = world["openings"][world["a"]]
    opening = await h.ok(await client.get(f"/v1/openings/{opening_id}"))
    own = next(p for p in opening["publications"] if p["channel"] == "own_channel")
    assert own["status"] == "live"
    assert telegram.channel_posts == []
    assert [c["provider"] for c in _hub(telegram)][:2] == ["bale", "telegram"]
    posted = _hub(telegram, "telegram")
    assert len(posted) == 2
    mine = next(c for c in posted if c["idempotency_key"] == f"pub:{own['id']}:posted")
    assert mine["org_id"].startswith("org_")
    assert mine["action"] == "send_message"
    assert "صندوقدار" in mine["arguments"]["text"]
    [button] = mine["arguments"]["buttons"]
    assert button["text"] == "ارسال درخواست"
    assert button["url"].endswith(f"/a/{own['tracking_code']}")
    assert button["url"] in mine["arguments"]["text"]

    channels = await h.ok(await client.get("/v1/channels"))
    by_channel = {c["channel"]: c for c in channels}
    assert by_channel["own_channel"]["available"] is True
    assert by_channel["board:telegram"]["mode"] == "api"
    assert by_channel["board:telegram"]["connection_id"] == "hub:telegram"
    assert "board:bale" not in by_channel

    telegram.integrations["eitaa"] = {"send_message": {"message_id": "88"}}
    eitaa = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:eitaa"},
            headers=h.key(),
        ),
        201,
    )
    assert eitaa["status"] == "live"
    assert _hub(telegram, "eitaa")[-1]["idempotency_key"] == f"pub:{eitaa['id']}:posted"
    rubika = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:rubika"},
            headers=h.key(),
        ),
        201,
    )
    assert rubika["status"] == "unavailable"
    assert "rubika" in rubika["error"]

    before = len(_hub(telegram, "telegram"))
    await h.ok(await client.post(f"/v1/openings/{opening_id}/close", headers=h.key()))
    closing = _hub(telegram, "telegram")[before:]
    assert len(closing) == 1
    assert closing[0]["arguments"] == {
        "text": "✅ تکمیل شد؛ آگهی «صندوقدار» دیگر درخواست نمی‌گیرد.",
        "reply_to": "501",
    }
    assert closing[0]["idempotency_key"] == f"pub:{own['id']}:closed"
    assert _hub(telegram, "eitaa")[-1]["arguments"]["reply_to"] == "88"


async def test_a_bot_that_fails_does_not_stop_the_other_channels(
    failing_bale: Any, world: dict[str, Any], client: AsyncClient, h: Any
) -> None:
    opening = await h.ok(await client.get(f"/v1/openings/{world['openings'][world['a']]}"))
    by_channel = {p["channel"]: p for p in opening["publications"]}
    assert by_channel["own_channel"]["status"] == "failed"
    assert by_channel["resana"]["status"] == "published"
    assert by_channel["qr"]["status"] == "live"
