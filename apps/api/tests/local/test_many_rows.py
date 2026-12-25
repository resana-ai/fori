"""Lists stay cheap: the database's indexes match the models, and a longer list asks the database
no more often than a short one."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from alembic import command
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

from fori_api import clock
from fori_api.ids import new_id
from fori_api.migrate import config
from fori_api.models import InboxMessage, InboxThread
from fori_api.security import Principal

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@contextmanager
def statements() -> Iterator[list[str]]:
    seen: list[str] = []

    def note(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", note)


def test_the_migrations_and_the_models_agree(database_urls: tuple[str, str]) -> None:
    command.check(config(database_urls[0]))


async def test_the_inbox_shows_the_last_message_without_a_query_per_thread(
    client: AsyncClient, shop: Any, caller: dict[str, Principal], as_user: Callable[..., None]
) -> None:
    caller["now"] = Principal(
        sub="manager", scopes=frozenset({"fori.applications:read"}), org_id=shop.org, token="local"
    )

    async def write(name: str, *bodies: str) -> str:
        application = await shop.person(name)
        now = clock.now()
        thread = InboxThread(
            id=new_id("thr"),
            tenant_id=shop.org,
            branch_id=shop.branches["here"],
            application_id=application,
            channel="web",
            sla_due_at=now + timedelta(hours=4),
        )
        async with shop.session() as session:
            session.add(thread)
            await session.flush()
            for n, body in enumerate(bodies):
                session.add(
                    InboxMessage(
                        id=new_id("imsg"),
                        tenant_id=shop.org,
                        thread_id=thread.id,
                        direction="in",
                        body=body,
                        created_at=now + timedelta(seconds=n),
                    )
                )
        return thread.id

    first = await write("مینا رضایی", "سلام", "ساعت مصاحبه را می‌شود جابه‌جا کرد؟")
    with statements() as short:
        one = (await client.get("/v1/inbox")).json()
    assert [(t["id"], t["first_name"], t["preview"], t["branch"]["name"]) for t in one] == [
        (first, "مینا", "ساعت مصاحبه را می‌شود جابه‌جا کرد؟", "صادقیه")
    ]
    empty = await write("علی کریمی")
    for n in range(4):
        await write(f"نگار {n}", f"پیام {n}")
    with statements() as long:
        many = (await client.get("/v1/inbox")).json()
    assert len(many) == 6
    assert next(t for t in many if t["id"] == empty)["preview"] == ""
    assert len(long) == len(short)
    full = (await client.get(f"/v1/inbox/{first}")).json()
    assert [m["body"] for m in full["messages"]] == ["سلام", "ساعت مصاحبه را می‌شود جابه‌جا کرد؟"]
