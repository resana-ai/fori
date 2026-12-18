"""Helpers shared by the use cases: rows by id with locks, tenant binding for public requests,
contact keys and field encryption, and the jalali month used for usage records.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Select, text
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.db import Base
from fori_api.domain.display import TEHRAN
from fori_api.problems import not_found
from fori_api.settings import get_settings
from fori_common.crypto import FieldCipher, contact_key
from fori_common.jalali import to_jalali


async def get[M: Base](
    session: AsyncSession, model: type[M], row_id: str, *, lock: bool = False
) -> M:
    """The row or 404; under RLS another organisation's row is simply not found."""
    row = await session.get(model, row_id, with_for_update=lock, populate_existing=lock)
    if row is None:
        raise not_found()
    return row


async def bind_tenant(session: AsyncSession, tenant_id: str) -> None:
    """Scope the rest of this transaction to one organisation (RLS on, bypass off)."""
    await session.execute(
        text(
            "SELECT set_config('app.bypass_rls', 'off', true), "
            "set_config('app.tenant_id', :t, true)"
        ),
        {"t": tenant_id},
    )


async def find_across_tenants[M](session: AsyncSession, stmt: Select[M]) -> M | None:
    """Resolve a public handle (slug, token hash, tracking code) to its row, whichever tenant.

    Only lookups by an unguessable or public key go through here; the caller then binds the tenant
    of the row with :func:`bind_tenant` before touching anything else. A row of a closed
    organisation is not found.
    """
    await session.execute(text("SELECT set_config('app.bypass_rls', 'on', true)"))
    try:
        found: M | None = (await session.scalars(stmt)).first()
    finally:
        await session.execute(text("SELECT set_config('app.bypass_rls', 'off', true)"))
    tenant_id = getattr(found, "tenant_id", None)
    if tenant_id and await session.scalar(
        text("SELECT EXISTS (SELECT 1 FROM closed_orgs WHERE org_id = :o)"), {"o": tenant_id}
    ):
        return None  # the organisation was closed: its public links are not served any more
    return found


def phone_keys(tenant_id: str, e164: str) -> tuple[str, str]:
    """(tenant-scoped hash for de-duplication, global lookup hash for "send my portal link")."""
    secret = get_settings().secret_bytes
    return contact_key(secret, tenant_id, e164), contact_key(secret, "global", e164)


def global_phone_key(e164: str) -> str:
    return contact_key(get_settings().secret_bytes, "global", e164)


def cipher() -> FieldCipher:
    return FieldCipher(get_settings().secret_bytes)


def jalali_month(at: datetime | None = None) -> str:
    """Billing month (Jalali, spec §13 q10): ``1405-11``."""
    j = to_jalali((at or clock.now()).astimezone(TEHRAN).date())
    return f"{j.year}-{j.month:02d}"


def ids(rows: Sequence[Any]) -> list[str]:
    return [str(r.id) for r in rows]
