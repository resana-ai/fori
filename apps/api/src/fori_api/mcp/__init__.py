"""MCP server of this product, mounted at ``/mcp`` (Streamable HTTP, stateless JSON).

Core's MCP gateway publishes the tools as ``fori.<tool>`` with RFC 8693-exchanged tokens (``aud``
= fori, ``act`` = the gateway and the agent run); an external MCP client (Claude, an IDE) may also
call ``/mcp`` directly with a token Core issued for this resource (RFC 8707). Without a valid token
``/mcp`` answers 401 with ``WWW-Authenticate: Bearer resource_metadata=…`` pointing at this
server's RFC 9728 metadata, which names Core as the authorization server.

Tools authenticate exactly like REST (same token, scope, organisation relation and branch scope).
Each has a class (README "AI and agents", the manifest's ``tools``): ``read`` and ``write`` act at
once; ``outward`` and ``critical`` act only when Resana's policy allows it — a person approved
the call in Resana (Core's gateway asks before calling Fori) or gave the agent that autonomy —
and otherwise answer ``pending_approval`` with an agent action a person decides (ADR 0019).
"""

from collections.abc import Callable
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from uuid import uuid4

import structlog
from fastapi import APIRouter, Request
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError as SdkToolError
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from fori_api import __version__
from fori_api.access import Access
from fori_api.db import SessionMaker
from fori_api.errors import Problem
from fori_api.mcp.once import HEADER, Keep, MemoryKeep, Once, digest
from fori_api.platform import Platform
from fori_api.security import Principal, decode_token, ensure_relation, principal_from_claims
from fori_api.services import agent_actions
from fori_api.settings import Settings, get_settings

METADATA_PATH = "/.well-known/oauth-protected-resource"
log = structlog.get_logger()
KEY = "idempotency_key"  # the argument callers from before the header may still send

# The running tool call's arguments as they arrived: Resana compares them with what was approved.
arrived: ContextVar[dict[str, Any] | None] = ContextVar("fori_mcp_arguments", default=None)


class Authority(StrEnum):
    READ = "read"
    WRITE = "write"
    OUTWARD = "outward"
    CRITICAL = "critical"


@dataclass
class ToolDeps:
    sessionmaker: SessionMaker
    platform: Platform
    calls: Keep = field(default_factory=MemoryKeep)  # the memory of calls; Valkey once started


async def _caller(request: Any) -> str | None:
    """Who calls, from a verified token; None: the tool itself refuses the call."""
    auth = request.headers.get("authorization", "") if request is not None else ""
    if not auth.lower().startswith("bearer "):
        return None
    token = auth[7:].strip()
    try:
        claims = await decode_token(token)
        who = principal_from_claims(claims, token, request.headers.get("x-resana-org"))
    except Problem:
        return None
    return f"{who.org_id}|{who.sub}"


class Server(MCPServer[Any]):
    """Each call goes through :class:`Once`. ``keep`` is set by :func:`build_mcp`."""

    once = Once()
    keep: Callable[[], Keep]

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> Any:
        tool = self._tool_manager.get_tool(name)
        hints = tool.annotations if tool is not None else None
        reads = bool(hints and hints.read_only_hint)
        request = context.request_context.request if context is not None else None
        key = request.headers.get(HEADER) if request is not None and not reads else None
        sent = deepcopy(arguments)
        if tool is not None and not reads:
            # the tools' own memory of a call uses the same key; nobody has to invent one
            own = arguments.get(KEY) or uuid4().hex
            arguments = {**arguments, KEY: digest(key) if key else own}
            key = key or sent.get(KEY)

        async def run() -> Any:
            token = arrived.set(sent)
            try:
                return await super(Server, self).call_tool(name, arguments, context)
            finally:
                arrived.reset(token)

        who = await _caller(request) if tool is not None else None
        if who is None or tool is None:
            return await run()
        return await self.once(
            self.keep(),
            run,
            who=who,
            tool=name,
            arguments={k: v for k, v in sent.items() if k != KEY},
            key=key,
            output=tool.output_schema,
            approved=bool(not reads and hints and hints.open_world_hint),
        )


class ToolError(SdkToolError):
    """Shown to the agent as a tool error; carries the RFC 9457 slug for machines."""

    def __init__(self, slug: str, message: str) -> None:
        super().__init__(f"{slug}: {message}")
        self.slug = slug


async def authorize(
    ctx: Context,
    tool_deps: ToolDeps,
    *,
    scope: str | None,
    relations: tuple[str, ...] = ("member",),
) -> Principal:
    """Same checks as the REST endpoint the tool mirrors: valid token, scope, org relation.
    ``scope=None``: the tool checks a scope that depends on what it reads."""
    request = ctx.request_context.request
    if request is None:
        raise ToolError("unauthenticated", "Authentication required")
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise ToolError("unauthenticated", "Authentication required")
    token = auth[7:]
    try:
        principal = principal_from_claims(
            await decode_token(token), token, request.headers.get("x-resana-org")
        )
        if scope is not None and scope not in principal.scopes:
            raise ToolError("insufficient-scope", f"Missing scope {scope}")
        await ensure_relation(tool_deps.platform, principal, *relations)
    except Problem as exc:
        raise ToolError(exc.slug, exc.title) from exc
    return principal


async def hold_for_person(
    session: AsyncSession,
    platform: Platform,
    who: Access,
    *,
    tool: str,
    authority: Authority,
    arguments: dict[str, Any],
    summary: dict[str, Any],
) -> dict[str, Any]:
    """An ``outward`` or ``critical`` call: keep it as an agent action and, for an agent, let
    Resana's policy decide (``allow`` runs it now, ``deny`` refuses it); otherwise a person
    decides in fori-manager. Core unreachable: it waits for a person."""
    principal = who.principal
    action = await agent_actions.request(
        session,
        principal,
        tool=tool,
        authority=authority.value,
        arguments=arguments,
        summary=summary,
    )
    if principal.agent and principal.org_id:
        try:
            policy = await platform.check_policy(
                org_id=principal.org_id,
                agent=principal.agent,
                subject=principal.sub,
                action=tool,
                tool_class=authority.value,
                arguments=arrived.get() or {},
                run_id=principal.run_id,
            )
        except Problem as exc:
            log.warning("policy_check_failed", tool=tool, error=exc.slug)
        else:
            action = await agent_actions.decided_in_resana(
                session,
                platform,
                who,
                action,
                decision=str(policy.get("decision")),
                reason=str(policy.get("reason") or ""),
            )
    view = agent_actions.view(action)
    return {
        "status": "pending_approval" if action.status == "pending" else action.status,
        "action_id": action.id,
        "authority": authority.value,
        "expires_at": view["expires_at"].isoformat(),
        "review_url": view["review_url"],
        "summary": summary,
        "result": view["result"],
        "error": view["error"],
        "decision_note": action.decision_note,
    }


# --- RFC 9728 protected resource metadata and the 401 challenge -----------------------------------


def resource_metadata(settings: Settings) -> dict[str, Any]:
    from fori_api.mcp.tools import CATALOG

    return {
        "resource": str(settings.mcp_resource_url).rstrip("/"),
        "authorization_servers": [str(settings.oidc_issuer).rstrip("/")],
        "scopes_supported": sorted({e.scope for e in CATALOG.values() if e.scope}),
        "bearer_methods_supported": ["header"],
        "resource_name": "Fori",
        "resource_documentation": "https://fori.resana.ai/docs/mcp",
    }


well_known = APIRouter(include_in_schema=False)


@well_known.get(METADATA_PATH)
@well_known.get(f"{METADATA_PATH}/mcp")
async def protected_resource() -> JSONResponse:
    return JSONResponse(
        resource_metadata(get_settings()), headers={"Cache-Control": "public, max-age=3600"}
    )


class McpAddress:
    """Answers at ``/mcp`` and ``/mcp/`` whatever path prefix the service has. A mount redirects
    ``/mcp``, and behind a prefix such as ``/api`` to an address that does not exist."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._app({**scope, "root_path": "", "path": "/"}, receive, send)


class BearerChallenge:
    """In front of the MCP app: a request without a valid Core token gets 401 and the
    ``WWW-Authenticate`` challenge an MCP client follows to discover Core (MCP authorization)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        auth = request.headers.get("authorization", "")
        error = None
        if not auth.lower().startswith("bearer "):
            error = ""
        else:
            try:
                await decode_token(auth[7:])
            except Problem:
                error = 'error="invalid_token", '
        if error is None:
            await self.app(scope, receive, send)
            return
        root = scope.get("root_path", "").removesuffix("/mcp")
        base = f"{request.url.scheme}://{request.url.netloc}{root}"
        challenge = f'Bearer {error}resource_metadata="{base}{METADATA_PATH}/mcp"'
        response = JSONResponse(
            {
                "type": "https://fori.resana.ai/problems/unauthenticated",
                "title": "Authentication required",
                "status": 401,
            },
            status_code=401,
            media_type="application/problem+json",
            headers={"WWW-Authenticate": challenge},
        )
        await response(scope, receive, send)


def build_mcp(settings: Settings, tool_deps: ToolDeps) -> tuple[MCPServer[Any], ASGIApp]:
    from fori_api.mcp import actions, catalog, page_actions  # noqa: F401 — actions: what runs on a yes
    from fori_api.mcp.tools import register

    server = Server(
        "fori",
        version=__version__,
        instructions=(
            "Fori: frontline hiring for branches. read and write tools act at once; outward and "
            "critical tools act only when Resana's policy allows it (a person approved the call "
            "in Resana, or gave you that autonomy); otherwise they return pending_approval and a "
            "person decides in fori-manager. Tools return ids and counts, never an applicant's "
            "name or phone number."
        ),
    )
    server.keep = lambda: tool_deps.calls
    register(server, tool_deps)
    for action in catalog.ACTIONS.values():
        page_actions.register(server, tool_deps, action)
    for tool in server._tool_manager.list_tools():  # call_tool gives it; an assistant is not asked
        tool.parameters.get("properties", {}).pop(KEY, None)
        if KEY in tool.parameters.get("required", []):
            tool.parameters["required"].remove(KEY)
    app = server.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=settings.mcp_allowed_hosts),
    )
    return server, BearerChallenge(McpAddress(app))
