from fastapi import APIRouter

from fori_api.deps import PlatformDep, PublicDB
from fori_api.idempotency import IdempotentRoute
from fori_api.schemas.common import Me, OrgOut
from fori_api.security import CurrentPrincipal
from fori_api.services import installs

router = APIRouter(tags=["me"], route_class=IdempotentRoute)

# Relations this product checks; the web app uses them to show only what the user may do.
PRODUCT_RELATIONS = ("owner", "admin", "member")


@router.get("/me", summary="The calling user, their organisations and their permissions here")
async def get_me(
    principal: CurrentPrincipal,
    platform: PlatformDep,
    session: PublicDB,
    include_mcp: bool = False,
) -> Me:
    user = await platform.get_user(principal.sub)
    org_id = principal.org_id or (user.orgs[0].id if user.orgs else None)
    # while Fori is uninstalled for the organisation, Core refuses to answer for it: no relations,
    # and the console shows why
    installed = not await installs.uninstalled(session, org_id)
    relations = [
        relation
        for relation in PRODUCT_RELATIONS
        if org_id
        and installed
        and await platform.authz_check(
            subject=principal.subject, relation=relation, object=f"org:{org_id}"
        )
    ]
    # Only the branch console asks for this. Recheck membership before the service-token call.
    # MCP independently enforces both the feature and the caller's branch access at execution.
    mcp_enabled = None
    if (
        include_mcp
        and installed
        and principal.is_human
        and org_id
        and any(org.id == org_id for org in user.orgs)
    ):
        mcp_enabled = (await platform.entitlements(org_id)).has("mcp")
    return Me(
        mcp_enabled=mcp_enabled,
        id=user.id,
        name=user.name,
        org_id=org_id,
        orgs=[OrgOut(id=o.id, name=o.name, role=o.role) for o in user.orgs],
        relations=relations,
        scopes=sorted(principal.scopes),
        is_agent=principal.is_agent,
        installed=installed,
    )
