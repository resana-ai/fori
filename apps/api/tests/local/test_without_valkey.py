"""Valkey away: what people do on the pages goes on and is still done once; reads of an assistant
go on; its change, which only the shared memory keeps from happening twice, is refused."""

from typing import Any

import pytest
from fori_support import Call
from httpx import AsyncClient
from sqlalchemy import func, select

from fori_api.models import Note

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture(autouse=True)
def nobody_there(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORI_REDIS_URL", "redis://127.0.0.1:1/0")


async def test_the_page_goes_on_and_only_an_agents_change_is_refused(
    client: AsyncClient, tool: Call, act: Any, shop: Any, key: Any
) -> None:
    sara = await shop.person("سارا کریمی")
    act("manager")
    path, sent = f"/v1/applications/{sara}/notes", {"body": "شیفت صبح را ترجیح می‌دهد"}
    keyed = key()
    first = await client.post(path, json=sent, headers=keyed)
    assert first.is_success, first.text
    again = await client.post(path, json=sent, headers=keyed)
    assert again.json() == first.json()

    act("manager", agent=True)
    assert "items" in await tool("get_application_timeline", application_id=sara)
    asked = {"application_id": sara, "body": "از طرف دستیار"}
    said = await tool("add_application_note", key="k1", **asked)
    assert "nothing was done" in said["error"]
    async with shop.session() as session:
        assert await session.scalar(select(func.count()).select_from(Note)) == 1
