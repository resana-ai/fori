"""Who may do what, where: Core organisation roles plus Fori's branch and region assignments.

Role labels of the spec (§3 "roles and access", §6): ``org:admin`` (owner/admin), ``org:recruiter``
(HQ), ``org:region_manager`` and ``org:branch_manager`` (``hiring_manager`` + an assignment),
``org:shift_lead`` (``interviewer`` + an assignment or a hosted slot) and ``org:viewer``. Each label
includes the higher ones and is always bound to the user's own branches or regions: a branch
manager of A never sees an applicant, slot or document of B (``branch-scope-denied``).
"""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api.deps import PlatformDep, TenantDB
from fori_api.errors import Problem
from fori_api.models.org import Branch, StaffAssignment
from fori_api.security import CurrentPrincipal, Principal, ensure_relation

LEVELS: dict[str, int] = {
    "viewer": 1,
    "shift_lead": 2,
    "branch_manager": 3,
    "region_manager": 4,
    "recruiter": 5,
    "admin": 6,
}
CORE_ROLES = ("owner", "admin", "recruiter", "hiring_manager", "interviewer", "viewer")


@dataclass(frozen=True, slots=True)
class Access:
    principal: Principal
    roles: frozenset[str]
    managed_branches: frozenset[str]  # branch manager assignments
    managed_regions: frozenset[str]
    region_branches: frozenset[str]  # every branch inside a managed region
    lead_branches: frozenset[str]  # shift lead assignments

    @property
    def user_id(self) -> str:
        return self.principal.sub

    @property
    def tenant_id(self) -> str:
        return self.principal.org_id or ""

    @property
    def is_admin(self) -> bool:
        return bool({"owner", "admin"} & self.roles)

    @property
    def is_hq(self) -> bool:
        return self.is_admin or "recruiter" in self.roles

    @property
    def is_viewer(self) -> bool:
        return "viewer" in self.roles

    @property
    def is_service(self) -> bool:
        """A product or customer system (client credentials); endpoints opt in explicitly."""
        return self.principal.kind == "service"

    def level(self) -> int:
        """The highest label this person holds anywhere in the organisation."""
        if self.is_admin:
            return LEVELS["admin"]
        if "recruiter" in self.roles:
            return LEVELS["recruiter"]
        if "hiring_manager" in self.roles and self.managed_regions:
            return LEVELS["region_manager"]
        if "hiring_manager" in self.roles and self.managed_branches:
            return LEVELS["branch_manager"]
        if self.lead_branches or "interviewer" in self.roles or "hiring_manager" in self.roles:
            return LEVELS["shift_lead"]
        return LEVELS["viewer"] if self.is_viewer else 0

    def branches(self, label: str) -> frozenset[str] | None:
        """Branch ids where the label applies; ``None`` means every branch (HQ)."""
        if self.is_hq or self.is_service or (label == "viewer" and self.is_viewer):
            return None
        need = LEVELS[label]
        scope: set[str] = set()
        if "hiring_manager" in self.roles:
            if need <= LEVELS["region_manager"]:
                scope |= self.region_branches
            if need <= LEVELS["branch_manager"]:
                scope |= self.managed_branches
        if need <= LEVELS["shift_lead"]:
            scope |= self.lead_branches | self.managed_branches | self.region_branches
        return frozenset(scope)

    def can(self, label: str, branch_id: str | None = None) -> bool:
        if self.is_service:
            return True
        if self.level() < LEVELS[label]:
            return False
        if branch_id is None:
            return True
        scope = self.branches(label)
        return scope is None or branch_id in scope

    def require(self, label: str, branch_id: str | None = None) -> None:
        if self.is_service:
            return
        if self.level() < LEVELS[label]:
            raise Problem(403, "forbidden", "Not allowed", required_role=f"org:{label}")
        if branch_id is not None and not self.can(label, branch_id):
            raise Problem(403, "branch-scope-denied", "Outside your branches", branch_id=branch_id)

    def require_all(self, label: str, branch_ids: Iterable[str]) -> None:
        for branch_id in branch_ids:
            self.require(label, branch_id)


async def load_access(session: AsyncSession, principal: Principal, roles: Iterable[str]) -> Access:
    rows = (
        await session.execute(
            select(
                StaffAssignment.scope_kind, StaffAssignment.scope_id, StaffAssignment.role
            ).where(StaffAssignment.user_id == principal.sub)
        )
    ).all()
    managed = {s for k, s, r in rows if k == "branch" and r == "manager"}
    leads = {s for k, s, r in rows if k == "branch" and r == "shift_lead"}
    regions = {s for k, s, r in rows if k == "region" and r == "manager"}
    region_branches: set[str] = set()
    if regions:
        region_branches = set(
            (await session.scalars(select(Branch.id).where(Branch.region_id.in_(regions)))).all()
        )
    return Access(
        principal=principal,
        roles=frozenset(roles),
        managed_branches=frozenset(managed),
        managed_regions=frozenset(regions),
        region_branches=frozenset(region_branches),
        lead_branches=frozenset(leads),
    )


async def core_roles(platform: PlatformDep, principal: Principal) -> set[str]:
    if principal.org_id is None:
        raise Problem(400, "org-required", "Organization header required")
    held: set[str] = set()
    for role in CORE_ROLES:
        if await platform.authz_check(
            subject=principal.subject, relation=role, object=f"org:{principal.org_id}"
        ):
            held.add(role)
    return held


def access(
    scope: str, label: str = "shift_lead", *, human: bool = False, service: bool = False
) -> Callable[..., Awaitable[Access]]:
    """Dependency: the token has ``scope``, the caller holds ``label`` somewhere (branch checks
    happen per resource with :meth:`Access.require`) and, if ``human``, is a person.

    ``service=True`` also admits service tokens (Moaref, Pazira, a customer system) that are
    connected to the organisation; they see the whole organisation for that one endpoint.
    """

    async def dependency(
        request: Request, principal: CurrentPrincipal, platform: PlatformDep, session: TenantDB
    ) -> Access:
        if scope not in principal.scopes:
            raise Problem(403, "insufficient-scope", "Missing scope", required_scope=scope)
        if human and not principal.is_human:
            raise Problem(
                403, "human-action-required", "A person must do this", requires_human=True
            )
        if principal.kind == "service":
            if not service:
                raise Problem(403, "forbidden", "Not allowed for service tokens")
            await ensure_relation(platform, principal, "member")
            result = Access(principal, frozenset({"service"}), *(frozenset(),) * 4)
            request.state.access = result
            return result
        roles = await core_roles(platform, principal)
        result = await load_access(session, principal, roles)
        result.require(label)
        request.state.access = result
        return result

    return dependency
