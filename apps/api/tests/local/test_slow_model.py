"""The ad preview is complete without a model: the optional edit has one short wait for all texts."""

import asyncio
import time
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from fori_api.api.v1 import requisitions

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_a_silent_model_leaves_every_text_as_it_is(
    client: AsyncClient,
    app: FastAPI,
    act: Any,
    shop: Any,
    key: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def silent(**_: Any) -> str:
        await asyncio.sleep(3600)
        return ""

    monkeypatch.setattr(app.state.platform, "polish_text", silent, raising=False)
    monkeypatch.setattr(requisitions, "POLISH_WAIT", 0.3)
    act("admin")
    started = time.monotonic()
    shown = await client.post(
        f"/v1/requisitions/{shop.requisition}/ad-preview",
        json={"polish": True, "channels": ["resana", "divar"]},
        headers=key(),
    )
    assert shown.status_code == 200, shown.text
    assert time.monotonic() - started < 5, "one wait, not one for each branch and channel"
    items = shown.json()["items"]
    assert len(items) == 6
    assert all("صندوقدار" in i["text"] for i in items)
    assert all(i["polished"] is None and i["match_ok"] is False for i in items)
