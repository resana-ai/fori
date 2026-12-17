"""Request-scoped dependencies: the tenant-bound DB session and the Platform client."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.db import SessionMaker, set_tenant
from fori_api.platform import Platform, get_platform
from fori_api.security import CurrentPrincipal
from fori_api.services import tombstones

PlatformDep = Annotated[Platform, Depends(get_platform)]


def get_sessionmaker(request: Request) -> SessionMaker:
    sessionmaker: SessionMaker = request.app.state.sessionmaker
    return sessionmaker


async def tenant_db(request: Request, principal: CurrentPrincipal) -> AsyncIterator[AsyncSession]:
    """One transaction per request, scoped by RLS to the active organisation; an erased
    account's token and a closed organisation are refused as Core refuses them."""
    async with get_sessionmaker(request)() as session, session.begin():
        await tombstones.refuse_gone(session, user_id=principal.sub, org_id=principal.org_id)
        if principal.org_id:
            await set_tenant(session, principal.org_id)
        yield session


# scope="function": the transaction commits when the handler returns, before the response is sent,
# so a 2xx means the write is stored and the client's next request sees it.
TenantDB = Annotated[AsyncSession, Depends(tenant_db, scope="function")]


async def public_db(request: Request) -> AsyncIterator[AsyncSession]:
    """A transaction with no organisation yet: public handlers bind one after resolving a slug,
    tracking code or candidate token (``services.common.bind_tenant``)."""
    async with get_sessionmaker(request)() as session, session.begin():
        yield session


PublicDB = Annotated[AsyncSession, Depends(public_db, scope="function")]
