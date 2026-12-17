"""Sign in with Resana: OIDC bearer tokens, scopes, active organisation and product relations.

- Tokens are verified against Resana identity's JWKS (RS256/ES256, issuer, audience).
- ``X-Resana-Org`` selects the active organisation; membership and product relations
  (e.g. ``fori_admin``) come from Core's authorisation (OpenFGA) via the Platform API, briefly
  cached.
- Agent tokens carry an ``act`` claim (RFC 8693); "human-only" actions reject them with 403.
  Core's MCP gateway sends delegated tokens: ``aud`` = this product, ``sub`` = the person the
  agent works for, ``scope`` = their scopes ∩ this product's, ``act`` = ``{sub: "resana-core",
  run: <agent run id>}``; the run id is kept on the principal and in every audit record.
- Service tokens (client credentials of a product or a customer system) carry
  ``token_type=service`` (or Resana Core's ``resana_actor=service``); they never pass a
  human-only check either.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import cache
from typing import Annotated, Any

import anyio
import jwt
from fastapi import Depends, Header, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from fori_api.domain.tokens import keyed_hash
from fori_api.errors import Problem
from fori_api.platform import Platform, get_platform
from fori_api.ratelimit import check
from fori_api.settings import get_settings

bearer = HTTPBearer(auto_error=False, description="Access token from Sign in with Resana")


@dataclass(frozen=True, slots=True)
class Principal:
    sub: str
    scopes: frozenset[str]
    org_id: str | None
    token: str = field(repr=False, default="")
    name: str | None = None
    agent: str | None = None  # set when an agent acts on behalf of `sub`
    kind: str = "user"  # user | service | agent
    run_id: str | None = None  # the agent run of a delegated token (act.run)
    client_id: str | None = None  # the OAuth client that obtained the token (azp / client_id)

    @property
    def is_agent(self) -> bool:
        return self.agent is not None

    @property
    def is_human(self) -> bool:
        """A person acting for themselves — not an agent, not a service account."""
        return self.kind == "user" and self.agent is None

    @property
    def subject(self) -> str:
        return f"user:{self.sub}"


@cache
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(str(get_settings().oidc_jwks_url), cache_keys=True, lifespan=300)


async def decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        # Core signs the bot's updates for Fori with the same keys; that is no access token
        if str(jwt.get_unverified_header(token).get("typ", "")).lower() == "resana-hook+jwt":
            raise jwt.InvalidTokenError("a hook delivery is not an access token")
        key = await anyio.to_thread.run_sync(_jwks().get_signing_key_from_jwt, token)
        claims: dict[str, Any] = jwt.decode(
            token,
            key.key,
            algorithms=["RS256", "ES256"],
            audience=[settings.oidc_audience, str(settings.mcp_resource_url).rstrip("/")],
            issuer=str(settings.oidc_issuer).rstrip("/"),
            options={"require": ["exp", "iat", "sub"]},
        )
    except (jwt.PyJWTError, jwt.PyJWKClientError) as exc:
        raise Problem(401, "invalid-token", "Invalid or expired token") from exc
    return claims


def actor_of(act: Any) -> tuple[str | None, str | None]:
    """(agent, run id) of an RFC 8693 ``act`` claim; a nested ``act`` (a chain of delegations)
    keeps the outermost actor and the first run id found along the chain."""
    if not isinstance(act, dict) or not act.get("sub"):
        return None, None
    agent = str(act.get("agent") or act["sub"])
    chain: Any = act
    while isinstance(chain, dict):
        run = chain.get("run") or chain.get("run_id")
        if run:
            return agent, str(run)[:120]
        chain = chain.get("act")
    return agent, None


def principal_from_claims(claims: dict[str, Any], token: str, org_id: str | None) -> Principal:
    """``org_id``: the ``X-Resana-Org`` header, else the organisation a delegated token was
    exchanged for (its ``org_id`` claim); a header naming another organisation is refused."""
    bound = claims.get("org_id")
    if bound and org_id and org_id != bound:
        raise Problem(403, "forbidden", "The token is for another organisation")
    org_id = org_id or (str(bound) if bound else None)
    scope = claims.get("scope", "")
    scopes = frozenset(scope.split() if isinstance(scope, str) else scope)
    agent, run_id = actor_of(claims.get("act"))
    if claims.get("agent_id"):  # Core names the agent itself; ``act.sub`` may be Core
        agent = str(claims["agent_id"])
    kind = (
        "agent"
        if agent or claims.get("resana_actor") == "agent"
        else "service"
        if claims.get("token_type") == "service" or claims.get("resana_actor") == "service"
        else "user"
    )
    client = claims.get("azp") or claims.get("client_id")
    return Principal(
        sub=str(claims["sub"]),
        scopes=scopes,
        org_id=org_id,
        token=token,
        name=claims.get("name"),
        agent=agent,
        kind=kind,
        run_id=run_id,
        client_id=str(client) if client else None,
    )


async def current_principal(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    x_resana_org: Annotated[
        str | None, Header(description="Active organisation id (org_…)")
    ] = None,
) -> Principal:
    if creds is None:
        raise Problem(401, "unauthenticated", "Authentication required")
    claims = await decode_token(creds.credentials)
    return principal_from_claims(claims, creds.credentials, x_resana_org)


async def staff_request(
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(current_principal)],
) -> Principal:
    """Share one verified user's minute budget across workspaces and refreshed sessions."""
    if principal.is_human:
        category = "user_read" if request.method in {"GET", "HEAD"} else "user_write"
        subject = keyed_hash(get_settings().secret_bytes, f"staff:{principal.sub}")
        await check(request, response, category, subject)
    return principal


# FastAPI shares this dependency between access and database dependencies within a request.
CurrentPrincipal = Annotated[Principal, Depends(staff_request)]


def require_scope(scope: str) -> Callable[..., Awaitable[Principal]]:
    async def dependency(principal: CurrentPrincipal) -> Principal:
        if scope not in principal.scopes:
            raise Problem(403, "insufficient-scope", "Missing scope", required_scope=scope)
        return principal

    return dependency


async def ensure_relation(platform: Platform, principal: Principal, *relations: str) -> str:
    """Return the first relation the principal holds on its active org, or raise 403."""
    if principal.org_id is None:
        raise Problem(400, "org-required", "Organization header required")
    for relation in relations:
        if await platform.authz_check(
            subject=principal.subject, relation=relation, object=f"org:{principal.org_id}"
        ):
            return relation
    raise Problem(403, "forbidden", "Not allowed", required_relation=list(relations))


def require(
    scope: str, *relations: str, human_only: bool = False
) -> Callable[..., Awaitable[Principal]]:
    """Scope + org membership/relation (+ optionally "a person, not an agent") in one dependency.

    ``require("fori.things:write", "fori_admin", "admin")`` passes if the token has the
    scope and the user holds any of the relations on the ``X-Resana-Org`` organisation
    (default: ``member``).
    """

    async def dependency(
        request: Request,
        principal: CurrentPrincipal,
        platform: Annotated[Platform, Depends(get_platform)],
    ) -> Principal:
        if scope not in principal.scopes:
            raise Problem(403, "insufficient-scope", "Missing scope", required_scope=scope)
        if human_only and principal.is_agent:
            raise Problem(403, "human-only", "Only a person can do this")
        relation = await ensure_relation(platform, principal, *(relations or ("member",)))
        request.state.relation = relation
        return principal

    return dependency
