"""The registry behind the tools that mirror an action of the console one to one.

An action names a REST route; its input schema is the route's own model and its handler calls the
same route inside this process with the caller's own token, so every rule, branch scope and plan
limit is the route's. ``outward`` and ``critical`` actions are kept as agent actions, like Fori's
other tools: once Resana's policy or a person allows one, the same route runs with that person's
token, between two short transactions and never inside one.
"""

import hashlib
import inspect
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import Annotated, Any, get_args, get_origin
from urllib.parse import quote

import httpx
import structlog
from fastapi.routing import APIRoute
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, Field, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo

from fori_api.access import Access
from fori_api.db import SessionMaker, tenant_session
from fori_api.errors import Problem
from fori_api.mcp import Authority, ToolDeps, ToolError, arrived
from fori_api.mcp.needed import decides, left_out
from fori_api.mcp.pay import PayToman, offered, to_rials
from fori_api.mcp.rows import Rows, RowsFrom
from fori_api.mcp.tools import CATALOG, HINTS, Entry, Key, PendingApproval, acting
from fori_api.models.agents import AgentAction
from fori_api.schemas.hiring import PayIn
from fori_api.services import action_reviews, agent_actions
from fori_api.services.common import get
from fori_api.settings import get_settings

log = structlog.get_logger()
IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$"
PATH_PART = re.compile(r"{(\w+)}")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
MOBILE = re.compile(r"(?<!\d)(?:\+98|0098|0)9\d{9}(?!\d)")
# An applicant is an id to an agent, as in Fori's other tools.
HIDDEN = frozenset(
    {
        "answers",
        "applicant",
        "applicant_name",
        "file_id",
        "files",
        "first_name",
        "full_name",
        "last_name",
        "phone",
        "phone_last4",
        "phone_masked",
        "qr_token",
        "token",
        "voice_file_id",
    }
)
MOST_ROWS = 20
MOST_ASKED = 100
MOST_TEXT = 4000
HELD = (Authority.OUTWARD, Authority.CRITICAL)
PAGE_TOOLS: set[str] = set()
_app: dict[str, Any] = {}


def bind(app: Any) -> None:
    """The application whose routes the actions call."""
    _app["app"] = app


@dataclass(frozen=True, slots=True)
class Action:
    name: str
    route: str | dict[str, str]
    kind: str
    scope: str
    description: str
    page: str = ""
    undo: str = ""
    choice: str = "part"
    query: tuple[str, ...] = ()
    fixed: Mapping[str, Any] = field(default_factory=dict)

    @property
    def routes(self) -> list[str]:
        return list(self.route.values()) if isinstance(self.route, dict) else [self.route]


@dataclass(frozen=True, slots=True)
class Call:
    method: str
    path: str
    query: dict[str, Any]
    body: Any
    tagged: bool


@cache
def api_routes() -> dict[str, APIRoute]:
    from fori_api.api import v1

    pages = (
        v1.applications,
        v1.branches,
        v1.documents,
        v1.inbox,
        v1.me,
        v1.offers,
        v1.openings,
        v1.replacements,
        v1.reports,
        v1.requisitions,
        v1.settings,
        v1.slots,
    )
    return {
        f"{method} {route.path}": route
        for page in pages
        for route in page.router.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }


def body_type(route: APIRoute) -> Any:
    found = inspect.signature(route.endpoint, eval_str=True).parameters.get("body")
    return found.annotation if found else None


def _optional(annotation: Any) -> Any:
    return annotation if type(None) in get_args(annotation) else annotation | None


def _field_type(info: FieldInfo, needed: bool) -> tuple[Any, Any]:
    kind = Annotated[(info.annotation, *info.metadata)] if info.metadata else info.annotation
    if needed:
        return kind, inspect.Parameter.empty
    default = info.get_default(call_default_factory=True)
    note = None if default in (None, [], {}) else f"default: {default}"
    return Annotated[_optional(kind), Field(description=note)], None


def _id_text(value: Any) -> Any:
    return str(value) if isinstance(value, int) else value


def reached(action: Action, route: APIRoute, known: Mapping[str, Any]) -> dict[str, Any]:
    """How a read tool gets at the rows that did not fit into its first answer."""
    if action.kind != "read":
        return {}
    found: dict[str, Any] = {"rows_from": (RowsFrom | None, None)}
    if "cursor" in inspect.signature(route.endpoint).parameters and "cursor" not in known:
        found["cursor"] = (str | None, None)
    return found


def answered(res: httpx.Response, call: Call, first: int | None, show: Any) -> dict[str, Any]:
    """What the assistant sees of an answer, with a word about every list that was cut."""
    if not res.content:
        return {}
    raw = res.json()
    if call.path == "/inbox" and call.method == "GET" and isinstance(raw, list):
        inbox: dict[str, Any] = {
            "items": show(raw, Rows(None, MOST_ROWS)),
            "total": int(res.headers["X-Total-Count"]),
            "next_cursor": res.headers.get("X-Next-Cursor"),
        }
        if inbox["next_cursor"]:
            inbox["more"] = "There are more rows: call again with cursor set to next_cursor."
        return inbox
    rows = Rows(first, MOST_ROWS, int(call.query.get("limit") or 0))
    data = show(raw, rows)
    out = data if isinstance(data, dict) else {"items": data}
    out |= rows.told()
    if isinstance(raw, dict) and raw.get("next_cursor"):
        out["next_cursor"] = raw["next_cursor"]
        out["more"] = "There are more rows: call again with cursor set to next_cursor."
    return out


def parameters(action: Action) -> dict[str, tuple[Any, Any]]:
    known, empty = api_routes(), inspect.Parameter.empty
    ids = Annotated[str, BeforeValidator(_id_text), Field(pattern=IDENTIFIER)]
    found: dict[str, tuple[Any, Any]] = {}
    if isinstance(action.route, dict):
        note = Field(description="one of: " + ", ".join(action.route), max_length=60)
        found[action.choice] = (Annotated[str, note], empty)
    parts = [PATH_PART.findall(route) for route in action.routes]
    for name in dict.fromkeys(n for part in parts for n in part):
        needed = all(name in part for part in parts)
        found[name] = (ids, empty) if needed else (ids | None, None)
    first = known[action.routes[0]]
    for name in action.query:
        spec = inspect.signature(first.endpoint, eval_str=True).parameters[name]
        kind = spec.annotation
        kind = get_args(kind)[0] if get_origin(kind) is Annotated else kind
        found[name] = (kind, empty) if spec.default is empty else (_optional(kind), None)
    bodies = {repr(body_type(known[r])) for r in action.routes if body_type(known[r]) is not None}
    if isinstance(action.route, dict) and bodies:
        found["values"] = (dict[str, Any] | None, None)
        found |= reached(action, first, found)
        return dict(sorted(found.items(), key=lambda item: item[1][1] is not empty))
    body = body_type(first)
    method = action.routes[0].split(" ", 1)[0]
    if body is not None:
        for name, info in body.model_fields.items():
            if name not in found and name not in action.fixed:
                found[name] = _field_type(info, decides(info, method, action.kind))
                if PayIn in (info.annotation, *get_args(info.annotation)):
                    needed = info.is_required()
                    found[name] = (PayToman, empty) if needed else (PayToman | None, None)
        found |= offered(action.name)
    found |= reached(action, first, found)
    return dict(sorted(found.items(), key=lambda item: item[1][1] is not empty))


def shown(value: Any, rows: Rows, name: str = "") -> Any:
    if isinstance(value, dict):
        return {
            k: shown(v, rows, f"{name}.{k}".strip(".")) for k, v in value.items() if k not in HIDDEN
        }
    if isinstance(value, list):
        return [shown(v, rows, name) for v in rows.cut(name or "items", value)]
    if isinstance(value, str):
        text = MOBILE.sub("[phone]", EMAIL.sub("[email]", value))
        return text if len(text) <= MOST_TEXT else text[:MOST_TEXT] + "…"
    return value


def reviewed(value: Any) -> Any:
    """What the person who decides sees: every value, a phone number by its last four digits."""
    if isinstance(value, dict):
        return {k: reviewed(v) for k, v in value.items()}
    if isinstance(value, list):
        return [reviewed(v) for v in value]
    if isinstance(value, str):
        return MOBILE.sub(lambda m: "•••" + m[0][-4:], value)
    return value


def fill(path: str, values: Mapping[str, Any]) -> str:
    def one(match: re.Match[str]) -> str:
        value = values.get(match[1])
        if not isinstance(value, str) or not re.fullmatch(IDENTIFIER, value):
            raise Problem(422, "validation-error", "Invalid input", f"{match[1]} is needed")
        return quote(value, safe="")

    return PATH_PART.sub(one, path)


def page_of(action: Action, values: Mapping[str, Any]) -> str:
    if not all(values.get(name) for name in PATH_PART.findall(action.page)):
        return ""
    return fill(action.page, values)


def prepare(action: Action, values: dict[str, Any]) -> Call:
    key = action.routes[0]
    if isinstance(action.route, dict):
        chosen = action.route.get(str(values.get(action.choice)))
        if chosen is None:
            choices = ", ".join(action.route)
            raise Problem(
                422, "validation-error", "Invalid input", f"{action.choice} is one of: {choices}"
            )
        key = chosen
    method, path = key.split(" ", 1)
    target = fill(path, values)
    # Optional review and current-record links can use different fields. Refuse
    # malformed references before fetching a version, asking for approval or writing.
    for name in PATH_PART.findall(action.page):
        if name in values:
            fill("{" + name + "}", values)
    route = api_routes()[key]
    plain = TypeAdapter(Any)
    query = {n: plain.dump_python(values[n], mode="json") for n in action.query if n in values}
    names = inspect.signature(route.endpoint).parameters
    if "limit" in names:
        ceiling = MOST_ROWS if "cursor" in names else MOST_ASKED
        # An explicitly smaller page keeps its keyset boundary. Never let a
        # requested size exceed the number of rows an assistant may receive.
        query["limit"] = min(ceiling, query.get("limit", ceiling))
    if "cursor" in names and values.get("cursor"):
        query["cursor"] = values["cursor"]
    if "rows_from" in names and values.get("rows_from") is not None:
        query["rows_from"] = values["rows_from"]
    if action.name == "set_my_preferences":
        # MCP callers routinely supply a single topic. A full replacement can erase
        # unrelated notification choices or the person's default branch.
        query["merge"] = True
    model: type[BaseModel] | None = body_type(route)
    body: Any = None
    if model is not None:
        given = values.get("values") if isinstance(action.route, dict) else None
        if given is None:
            given = {k: v for k, v in values.items() if k in model.model_fields}
        body = {**plain.dump_python(given, mode="json"), **action.fixed}
        if missing := left_out(model, body, method, action.kind, offered(action.name)):
            raise Problem(422, "validation-error", "Invalid input", missing)
        model.model_validate(body)
    return Call(method, target, query, body, "if_match" in names)


async def request(
    call: Call, headers: Mapping[str, str], *, tag: str | None = None, key: str = ""
) -> httpx.Response:
    """The route itself, inside this process, with the caller's own token."""
    sent = {**headers, "If-Match": tag or "", "Idempotency-Key": key}
    transport = httpx.ASGITransport(app=_app["app"], raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://fori") as client:
        return await client.request(
            call.method,
            f"/v1{call.path}",
            params=call.query,
            json=call.body,
            headers={k: v for k, v in sent.items() if v},
            timeout=60,
        )


async def current_tag(call: Call, headers: Mapping[str, str]) -> str | None:
    """The version the change is made on, so a later edit by someone else is not overwritten."""
    if not call.tagged:
        return None
    res = await request(Call("GET", call.path, {}, None, False), headers)
    return res.headers.get("etag") if res.is_success else None


def refused(res: httpx.Response) -> Problem:
    try:
        data = res.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    slug = str(data.get("type") or "error").rsplit("/", 1)[-1]
    title = str(data.get("title") or "Fori could not do this; nothing changed")
    detail = str(data["detail"]) if data.get("detail") else None
    if errors := data.get("errors"):
        detail = f"{detail or title}: {str(errors)[:600]}"
    return Problem(res.status_code, slug, title, detail)


def _headers(who: Access) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {who.principal.token}",
        "X-Resana-Org": who.tenant_id,
        "Accept-Language": "en",
    }


async def run_action(
    action: Action, deps: ToolDeps, ctx: Context, values: dict[str, Any]
) -> dict[str, Any]:
    key = str(values.pop("idempotency_key", "") or "")
    given = {k: v for k, v in values.items() if v is not None}
    said = dict(given)  # what the person sees: the pay in words
    try:
        pay = to_rials(action.name, given)
        call = prepare(action, given)
    except ValidationError as exc:
        wrong = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ToolError("validation-error", wrong[:800]) from exc
    except Problem as exc:
        raise ToolError(exc.slug, exc.detail or exc.title) from exc
    if Authority(action.kind) in HELD:
        if pay:
            said["pay"] = pay["fa"]
        return await _hold(action, deps, ctx, call, said, key)
    async with acting(ctx, deps, action.name, key=key, arguments=given) as opened:
        headers = _headers(opened.who)
    once = hashlib.sha256(f"{action.name}|{key}".encode()).hexdigest() if key else ""
    res = await request(call, headers, tag=await current_tag(call, headers), key=once)
    if not res.is_success:
        problem = refused(res)
        raise ToolError(problem.slug, problem.detail or problem.title)
    out = answered(res, call, given.get("rows_from"), shown)
    if action.kind != "read":
        out = {"status": "done", "action": action.name, "result": out}
        if action.undo:
            out["undo"] = action.undo
    if pay:
        out["pay_in_words"] = pay
    if page := page_of(action, given):
        out["page"] = f"{str(get_settings().manager_url).rstrip('/')}{page}"
    return out


async def _hold(
    action: Action, deps: ToolDeps, ctx: Context, call: Call, given: dict[str, Any], key: str
) -> dict[str, Any]:
    """Keep the request; then Resana's policy decides for an agent, as for Fori's other tools."""
    authority = CATALOG[action.name].authority
    plain = TypeAdapter(Any).dump_python(given, mode="json")
    async with acting(ctx, deps, action.name) as opened:
        who = opened.who
    tag = await current_tag(call, _headers(who))
    async with acting(ctx, deps, action.name, key=key, arguments=plain) as opened:
        if opened.replayed is not None:
            return opened.replayed
        branch = given.get("branch_id")
        held = await agent_actions.request(
            opened.session,
            opened.principal,
            tool=action.name,
            authority=authority.value,
            arguments={
                "call": {
                    "method": call.method,
                    "path": call.path,
                    "query": call.query,
                    "body": call.body,
                    "tag": tag,
                }
            },
            summary={
                "values": reviewed(plain),
                "page": page_of(action, given),
                "branch_ids": [branch] if isinstance(branch, str) else [],
            },
        )
        answer = pending(agent_actions.view(held))
        opened.keep(PendingApproval.model_validate(answer))
        action_id, principal = held.id, opened.principal
    if not (principal.agent and principal.org_id):
        return answer
    try:
        policy = await deps.platform.check_policy(
            org_id=principal.org_id,
            agent=principal.agent,
            subject=principal.sub,
            action=action.name,
            tool_class=authority.value,
            arguments=arrived.get() or {},
            run_id=principal.run_id,
        )
    except Problem as exc:
        log.warning("policy_check_failed", tool=action.name, error=exc.slug)
        return answer
    decision, reason = str(policy.get("decision")), str(policy.get("reason") or "")
    if decision == "deny":
        async with tenant_session(deps.sessionmaker, principal.org_id) as session:
            row = await get(session, AgentAction, action_id, lock=True)
            if row.status == "pending":
                await agent_actions.decided_in_resana(
                    session, deps.platform, who, row, decision="deny", reason=reason
                )
            return pending(agent_actions.view(row))
    if decision == "allow" and not action_reviews.requires_two(action.name, answer["summary"]):
        try:
            note = f"Resana: {reason}" if reason else "Resana"
            return pending(await carry_out(deps.sessionmaker, who, action_id, note=note))
        except Problem:  # it needs a person: it stays pending in Fori
            return answer
    return answer


def pending(view: dict[str, Any]) -> dict[str, Any]:
    status = view["status"]
    return {
        "status": "pending_approval" if status in ("pending", "approved") else status,
        "action_id": view["action_id"],
        "authority": view["authority"],
        "expires_at": view["expires_at"].isoformat(),
        "review_url": view["review_url"],
        "summary": view["summary"],
        "result": view["result"],
        "error": view["error"],
        "decision_note": view["decision_note"],
    }


async def carry_out(
    sessionmaker: SessionMaker, who: Access, action_id: str, *, note: str | None
) -> dict[str, Any]:
    """Claim the request, call its route with ``who``'s token, keep the outcome. A missing right
    puts it back to pending; the action's id makes a repeated call act once."""
    async with tenant_session(sessionmaker, who.tenant_id) as session:
        row = await get(session, AgentAction, action_id, lock=True)
        if row.approvals_required == 2:
            await action_reviews.verify(session, row)
        kept = agent_actions.claim(row, who, note=note)
    call = Call(kept["method"], kept["path"], kept.get("query") or {}, kept.get("body"), False)
    problem: Problem | None = None
    result: dict[str, Any] = {}
    try:
        res = await request(call, _headers(who), tag=kept.get("tag"), key=action_id)
        if res.is_success:
            result = answered(res, call, None, shown)
        else:
            problem = refused(res)
    except httpx.HTTPError:
        problem = Problem(503, "unavailable", "Fori could not finish this; try again")
    async with tenant_session(sessionmaker, who.tenant_id) as session:
        row = await get(session, AgentAction, action_id, lock=True)
        agent_actions.settle(session, who, row, result=result, problem=problem)
        view = agent_actions.view(row)
    if problem is not None and view["status"] == "pending":
        raise problem
    return view


def catalogue(actions: Mapping[str, Action]) -> None:
    """Put the actions in Fori's tool table."""
    for action in actions.values():
        if action.name in CATALOG:
            raise ValueError(f"{action.name} is already a tool")
        CATALOG[action.name] = Entry(Authority(action.kind), action.scope)
        PAGE_TOOLS.add(action.name)


def register(server: MCPServer[Any], deps: ToolDeps, action: Action) -> None:
    async def handler(ctx: Context, **values: Any) -> dict[str, Any]:
        return await run_action(action, deps, ctx, values)

    found = parameters(action)
    if action.kind != "read":
        found = {"idempotency_key": (Key, inspect.Parameter.empty), **found}
    result: Any = PendingApproval if Authority(action.kind) in HELD else dict[str, Any]
    signature = inspect.Signature(
        [
            inspect.Parameter("ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=Context),
            *(
                inspect.Parameter(
                    name, inspect.Parameter.KEYWORD_ONLY, annotation=kind, default=default
                )
                for name, (kind, default) in found.items()
            ),
        ],
        return_annotation=result,
    )
    handler.__name__ = action.name
    handler.__annotations__ = {
        **{p.name: p.annotation for p in signature.parameters.values()},
        "return": result,
    }
    handler.__dict__["__signature__"] = signature
    title = action.name.replace("_", " ").capitalize()
    server.add_tool(
        handler,
        name=action.name,
        title=title,
        description=f"{action.description}\n\nClass: {action.kind}. Scope: {action.scope}.",
        annotations=ToolAnnotations(
            title=title, idempotent_hint=True, **HINTS[Authority(action.kind)]
        ),
        meta={"resana/class": action.kind, "resana/scope": action.scope},
    )
