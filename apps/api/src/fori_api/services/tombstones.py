"""Tombstones (Core's account erasure): accounts Core erased and organisations their owners closed.

Event handlers, public lookups, the API and the MCP server check them, so a replay, a retry, a late
webhook or an import never brings an erased person's data back, and a closed organisation is no
longer served. Both tables are system tables: a check works in any session.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.errors import Problem
from fori_api.models.platform import ClosedOrg, ErasedUser


async def erased(session: AsyncSession, user_id: str | None) -> bool:
    if not user_id:
        return False
    return await session.get(ErasedUser, user_id) is not None


async def erased_among(session: AsyncSession, user_ids: Iterable[str]) -> set[str]:
    wanted = sorted(set(user_ids))
    if not wanted:
        return set()
    return set(
        (
            await session.scalars(select(ErasedUser.user_id).where(ErasedUser.user_id.in_(wanted)))
        ).all()
    )


async def closed(session: AsyncSession, org_id: str | None) -> bool:
    if not org_id:
        return False
    return await session.get(ClosedOrg, org_id) is not None


async def refuse_gone(session: AsyncSession, *, user_id: str | None, org_id: str | None) -> None:
    """Answer as Core does: 401 for a token of an erased account (a token issued before the
    erasure is still signed), 404 for a closed organisation."""
    row = (
        await session.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM erased_users WHERE user_id = :u), "
                "EXISTS (SELECT 1 FROM closed_orgs WHERE org_id = :o)"
            ),
            {"u": user_id or "", "o": org_id or ""},
        )
    ).one()
    if row[0]:
        raise Problem(401, "invalid-token", "This Resana account was erased")
    if row[1]:
        raise Problem(404, "not-found", "This organisation was closed")


def _when(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


async def record_erasure(
    session: AsyncSession, user_id: str, *, requested_at: Any = None, erased_at: Any = None
) -> ErasedUser:
    """The tombstone, written before anything is erased (in the same transaction); the row is
    locked so two deliveries of the account's events count once."""
    await session.execute(
        insert(ErasedUser)
        .values(
            user_id=user_id,
            requested_at=_when(requested_at),
            erased_at=_when(erased_at),
            recorded_at=clock.now(),
            counts={},
        )
        .on_conflict_do_nothing(index_elements=[ErasedUser.user_id])
    )
    row = await session.get(ErasedUser, user_id, with_for_update=True, populate_existing=True)
    if row is None:  # pragma: no cover - inserted or already there just above
        raise RuntimeError(f"no tombstone for {user_id}")
    if row.erased_at is None and _when(erased_at) is not None:
        row.requested_at, row.erased_at = _when(requested_at), _when(erased_at)
    return row


def add_counts(row: ErasedUser, counts: dict[str, int]) -> None:
    total = dict(row.counts)
    for name, value in counts.items():
        if value:
            total[name] = int(total.get(name, 0)) + int(value)
    row.counts = total


async def record_closure(session: AsyncSession, org_id: str, closed_at: Any = None) -> bool:
    """True the first time the organisation's closure is recorded."""
    result = await session.execute(
        insert(ClosedOrg)
        .values(org_id=org_id, closed_at=_when(closed_at) or clock.now(), recorded_at=clock.now())
        .on_conflict_do_nothing(index_elements=[ClosedOrg.org_id])
    )
    return bool(getattr(result, "rowcount", 0))
