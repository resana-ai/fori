"""The API over a real PostgreSQL with Row-Level Security, without a Core and without Docker.

Set ``FORI_TEST_PG_ADMIN`` (a superuser URL, ``postgresql://…/postgres``) to use a server that is
already running; otherwise the session's PostgreSQL container is used. Who the caller is and the
roles Core would answer come from the test; everything the product sends to Core is recorded. The
same journeys against a real Core live in ``tests/integration``.
"""

import asyncio
import os
import secrets
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import date
from itertools import count
from types import SimpleNamespace
from typing import Any, cast

import asyncpg
import pytest
from fastapi import FastAPI
from fori_support import ALL, Call
from httpx import ASGITransport, AsyncClient

from fori_api.mcp.once import RedisKeep
from fori_api.platform.models import Entitlements
from fori_api.security import Principal, current_principal
from fori_api.settings import get_settings

ORG = "org_local"
ROLE = "fori_local_app"
SCOPES = frozenset({"fori.offers:write", "fori.requisitions:read", "fori.reports:read"})
# key -> Core role; branch assignments are made by ``shop``
ROLES = {
    "admin": "admin",
    "reviewer1": "admin",
    "reviewer2": "admin",
    "manager": "hiring_manager",
    "manager_b": "hiring_manager",
    "viewer": "viewer",
}


@pytest.fixture(scope="session")
def database_urls(request: pytest.FixtureRequest) -> Iterator[tuple[str, str]]:
    admin = os.environ.get("FORI_TEST_PG_ADMIN")
    if not admin:
        admin = request.getfixturevalue("postgres").get_connection_url().replace("+asyncpg", "")
    name = f"fori_local_{secrets.token_hex(4)}"
    base = admin.rsplit("/", 1)[0]
    owner = f"{base}/{name}".replace("postgresql://", "postgresql+asyncpg://")

    async def run(url: str, *statements: str) -> None:
        connection = await asyncpg.connect(url)
        try:
            for statement in statements:
                await connection.execute(statement)
        finally:
            await connection.close()

    asyncio.run(run(admin, f"CREATE DATABASE {name}"))
    from alembic import command

    from fori_api.migrate import config

    command.upgrade(config(owner), "head")
    asyncio.run(
        run(
            f"{base}/{name}",
            f"DO $$ BEGIN CREATE ROLE {ROLE} LOGIN PASSWORD '{ROLE}' NOSUPERUSER NOBYPASSRLS; "
            "EXCEPTION WHEN duplicate_object THEN NULL; END $$",
            f"GRANT USAGE ON SCHEMA public TO {ROLE}",
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {ROLE}",
            f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {ROLE}",
        )
    )
    host = owner.split("@", 1)[1]
    yield owner, f"postgresql+asyncpg://{ROLE}:{ROLE}@{host}"
    asyncio.run(run(admin, f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))


class RecordingCore:
    """Core as these tests need it: roles by person, and a record of what was sent."""

    def __init__(self) -> None:
        self.notices: list[Any] = []
        self.hires: list[dict[str, Any]] = []

    async def authz_check(
        self, *, subject: str, relation: str, object: str, org_id: str | None = None
    ) -> bool:
        return object == f"org:{ORG}" and ROLES.get(subject.removeprefix("user:")) == relation

    async def notify(self, notification: Any) -> str:
        self.notices.append(notification)
        return f"ntf_{len(self.notices)}"

    async def org_profile(self, org_id: str) -> dict[str, Any]:
        return {"id": org_id, "name": "فروشگاه‌های رفاه", "verified": True}

    async def entitlements(self, org_id: str) -> Entitlements:
        return Entitlements(plan="fori-enterprise", limits={}, features=["sms_wallet", "mcp"])

    async def create_grant(self, **_: Any) -> str:
        return f"grt_{uuid.uuid4().hex[:8]}"

    async def put_hire(self, *, ref_id: str, org_id: str, record: dict[str, Any]) -> None:
        self.hires.append({"ref_id": ref_id, **record})

    async def aclose(self) -> None:
        return None


@pytest.fixture
def core() -> RecordingCore:
    return RecordingCore()


@pytest.fixture
def caller() -> dict[str, Principal]:
    return {}


@pytest.fixture
def as_user(caller: dict[str, Principal]) -> Callable[..., None]:
    def switch(key: str = "manager", *, agent: str | None = None) -> None:
        caller["now"] = Principal(sub=key, scopes=SCOPES, org_id=ORG, token="local", agent=agent)

    switch()
    return switch


@pytest.fixture
async def app(
    database_urls: tuple[str, str],
    core: RecordingCore,
    caller: dict[str, Principal],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[FastAPI]:
    connection = await asyncpg.connect(database_urls[0].replace("+asyncpg", ""))
    rows = await connection.fetch(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
        "AND tablename <> 'alembic_version'"
    )
    names = ", ".join(f'"{row["tablename"]}"' for row in rows)
    await connection.execute(f"TRUNCATE {names} RESTART IDENTITY CASCADE")
    await connection.close()
    monkeypatch.setenv("FORI_DATABASE_URL", database_urls[1])
    monkeypatch.setenv("FORI_RATE_LIMITS", "false")
    # The database is reset for each test. Keep the same retry behavior within
    # a test without replaying a previous database's approvals from Redis.
    monkeypatch.setattr(RedisKeep, "key_prefix", f"test:{uuid.uuid4().hex}:mcp")
    get_settings.cache_clear()
    from fori_api.main import create_app

    application = create_app(cast(Any, core))
    application.dependency_overrides[current_principal] = lambda: caller["now"]
    async with application.router.lifespan_context(application):
        yield application
    get_settings.cache_clear()


@pytest.fixture
async def client(app: FastAPI, as_user: Callable[..., None]) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Accept-Language": "fa"}
    ) as http:
        yield http


@pytest.fixture
async def shop(app: FastAPI) -> Any:
    """Three branches (two near each other), an open requisition with a morning and a night shift,
    and ``person(...)`` to put somebody in its process."""
    from fori_api.db import tenant_session
    from fori_api.ids import new_id
    from fori_api.models import Applicant, Application, Branch, Opening, Requisition
    from fori_api.models import StaffAssignment as Staff
    from fori_api.services.common import cipher, phone_keys

    where = {"near": (35.74, 51.33), "here": (35.75, 51.35), "far": (35.62, 51.46)}
    names = {"near": "ونک", "here": "صادقیه", "far": "افسریه"}
    branches: dict[str, str] = {}
    openings: dict[str, str] = {}
    async with tenant_session(app.state.sessionmaker, ORG) as session:
        for key, (lat, lng) in where.items():
            branch = Branch(
                id=new_id("brn"),
                tenant_id=ORG,
                code=key.upper(),
                public_code=secrets.token_hex(6),
                name=names[key],
                city="تهران",
                geo={"lat": lat, "lng": lng},
                address_text="خیابان اصلی، پلاک ۱",
            )
            session.add(branch)
            branches[key] = branch.id
        requisition = Requisition(
            id=new_id("req"),
            tenant_id=ORG,
            title="صندوقدار",
            employment_type="part_time",
            pay={"min": 150_000_000, "max": None, "period": "monthly", "insurance": True},
            shifts=[
                {
                    "key": "morning",
                    "name": "صبح",
                    "start": "07:00",
                    "end": "15:00",
                    "weekdays": [0, 1, 2, 3, 4, 5],
                    "includes_night_hours": False,
                },
                {
                    "key": "night",
                    "name": "شب",
                    "start": "22:00",
                    "end": "06:00",
                    "weekdays": [0, 1, 2, 3, 4, 5],
                    "includes_night_hours": True,
                },
            ],
            status="open",
            created_by="admin",
        )
        session.add(requisition)
        await session.flush()
        for key, branch_id in branches.items():
            opening = Opening(
                id=new_id("opn"),
                tenant_id=ORG,
                requisition_id=requisition.id,
                branch_id=branch_id,
                headcount=1,
                slug=secrets.token_hex(6),
                status="open",
            )
            session.add(opening)
            openings[key] = opening.id
        for user, key in (("manager", "here"), ("manager_b", "far")):
            session.add(
                Staff(
                    id=new_id("sta"),
                    tenant_id=ORG,
                    user_id=user,
                    scope_kind="branch",
                    scope_id=branches[key],
                    role="manager",
                )
            )

    phone_numbers = count(1)

    async def person(
        name: str,
        *,
        prefs: tuple[str, ...] = ("here",),
        shifts: tuple[str, ...] = ("morning",),
        status: str = "on_hold",
        age: str = "adult",
        free_from: date | None = None,
        **more: Any,
    ) -> str:
        phone = f"+989127{next(phone_numbers):06d}"
        tenant_hash, lookup = phone_keys(ORG, phone)
        async with tenant_session(app.state.sessionmaker, ORG) as session:
            applicant = Applicant(
                id=new_id("apl"),
                tenant_id=ORG,
                phone_hash=tenant_hash,
                phone_lookup=lookup,
                phone_enc=cipher().encrypt(ORG, phone),
                name=name,
                legal_age_band=age,
            )
            session.add(applicant)
            await session.flush()
            more.setdefault("notice_version", "fori-local-notice")
            more.setdefault("consent_ref", f"notice:{more['notice_version']}")
            application = Application(
                id=new_id("app"),
                tenant_id=ORG,
                applicant_id=applicant.id,
                requisition_id=requisition.id,
                branch_prefs=[branches[p] for p in prefs],
                shift_availability=list(shifts),
                answers={"earliest_start": free_from.isoformat()} if free_from else {},
                verdicts=[{"branch_id": branches[p], "result": "eligible"} for p in prefs],
                status=status,
                interviewed_once=status in ("interviewed", "trial", "on_hold"),
                **more,
            )
            session.add(application)
        return application.id

    return SimpleNamespace(
        org=ORG,
        branches=branches,
        openings=openings,
        requisition=requisition.id,
        person=person,
        session=lambda: tenant_session(app.state.sessionmaker, ORG),
    )


@pytest.fixture
def key() -> Callable[[], dict[str, str]]:
    return lambda: {"Idempotency-Key": str(uuid.uuid4())}


@pytest.fixture
def act(caller: dict[str, Principal]) -> Callable[..., None]:
    def switch(who: str, *, agent: bool = False, scopes: frozenset[str] = ALL) -> None:
        caller["now"] = Principal(
            sub=who,
            scopes=scopes,
            org_id="org_local",
            token="local",
            agent="copilot" if agent else None,
            run_id="run_1" if agent else None,
        )

    return switch


@pytest.fixture
def policy() -> dict[str, str]:
    return {"decision": "approval"}


@pytest.fixture
def checks() -> list[dict[str, Any]]:
    return []


@pytest.fixture
def tool(
    client: AsyncClient,
    core: Any,
    caller: dict[str, Principal],
    policy: dict[str, str],
    checks: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> Call:
    """A tool call through /mcp; only the signature check of the token is stood in for."""

    async def decoded(_: str) -> dict[str, Any]:
        return {}

    async def check_policy(**asked: Any) -> dict[str, str]:
        checks.append(asked)
        return policy

    known = core.authz_check

    async def authz_check(**asked: Any) -> bool:
        return asked["relation"] == "member" or bool(await known(**asked))

    monkeypatch.setattr("fori_api.mcp.decode_token", decoded)
    monkeypatch.setattr("fori_api.mcp.principal_from_claims", lambda *_: caller["now"])
    monkeypatch.setattr(core, "check_policy", check_policy, raising=False)
    monkeypatch.setattr(core, "authz_check", authz_check)

    async def call(name: str, /, key: str = "", **arguments: Any) -> dict[str, Any]:
        headers = {"authorization": "Bearer x", "accept": "application/json, text/event-stream"}
        if key:
            headers["idempotency-key"] = key
        answer = await client.post(
            "/mcp/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        )
        assert answer.status_code == 200, answer.text
        result = answer.json()["result"]
        if result.get("isError"):
            return {"error": result["content"][0]["text"]}
        return dict(result["structuredContent"])

    return call
