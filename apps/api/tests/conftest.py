"""Shared fixtures: a real PostgreSQL 18 and a real Resana Core (Testcontainers), migrations, a
non-superuser app role (so Row-Level Security is actually enforced), people signed up in Core and
HTTP clients that call the API with their real access tokens."""

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("FORI_DATABASE_URL", "postgresql+asyncpg://unused:unused@localhost:1/x")
os.environ.setdefault("FORI_OIDC_ISSUER", "http://localhost:1")
os.environ.setdefault("FORI_OIDC_JWKS_URL", "http://localhost:1/.well-known/jwks.json")
os.environ.setdefault("FORI_SECRET_KEY", "test-secret-key-test-secret-key-0000")
os.environ.setdefault("FORI_ENV", "test")

from fori_api.security import Principal
from fori_api.settings import get_settings


def _load_realcore() -> Any:
    """``--import-mode=importlib`` cannot import test modules by package; load the harness once."""
    import importlib.util
    import sys
    from pathlib import Path

    if "fori_realcore" not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "fori_realcore", Path(__file__).with_name("realcore.py")
        )
        assert spec
        assert spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules["fori_realcore"] = module
        spec.loader.exec_module(module)
    return sys.modules["fori_realcore"]


def _load_oldcore() -> Any:
    """The channel stand-ins of ``oldcore.py`` (Core v2 channels, the old Core's hub and browser
    companion), loaded like ``realcore`` is."""
    import importlib.util
    import sys
    from pathlib import Path

    if "fori_oldcore" not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "fori_oldcore", Path(__file__).with_name("oldcore.py")
        )
        assert spec
        assert spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules["fori_oldcore"] = module
        spec.loader.exec_module(module)
    return sys.modules["fori_oldcore"]


realcore = _load_realcore()
running_core = realcore.running_core
oldcore = _load_oldcore()

POSTGRES_IMAGE = os.environ.get(
    "TEST_POSTGRES_IMAGE", f"{os.environ.get('MIRROR', 'mirror.gcr.io')}/library/postgres:18-alpine"
)
APP_ROLE, APP_PASSWORD = "fori_app", "fori_app"

ALL_SCOPES = frozenset(
    {
        "fori.profile:read",
        "fori.branches:read",
        "fori.branches:write",
        "fori.requisitions:read",
        "fori.requisitions:write",
        "fori.openings:read",
        "fori.publications:write",
        "fori.slots:read",
        "fori.slots:write",
        "fori.applications:read",
        "fori.applications:write",
        "fori.decisions:write",
        "fori.offers:write",
        "fori.hires:read",
        "fori.referrals:write",
        "fori.reports:read",
        "fori.exports:read",
        "fori.settings:read",
        "fori.settings:write",
        "fori.webhooks:write",
    }
)
OPS_SCOPES = frozenset({"fori.ops:write"})
# 2026-11-01 10:00 Tehran, a Sunday: far from quiet hours, slots generated from "today"
FROZEN_AT = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


async def _create_app_role(owner_url: str) -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(owner_url)
    async with engine.begin() as conn:
        await conn.execute(
            text(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}' NOSUPERUSER NOBYPASSRLS")
        )
        await conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}"))
        await conn.execute(
            text(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}"
            )
        )
        await conn.execute(
            text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
        )
    await engine.dispose()


@pytest.fixture(scope="session")
def network() -> Iterator[Any]:
    from testcontainers.core.network import Network

    with Network() as net:
        yield net


@pytest.fixture(scope="session")
def postgres(network: Any) -> Iterator[Any]:
    from testcontainers.community.postgres import PostgresContainer

    with (
        PostgresContainer(POSTGRES_IMAGE, driver="asyncpg")
        .with_network(network)
        .with_network_aliases("postgres") as pg
    ):
        yield pg


@pytest.fixture(scope="session")
def database_urls(postgres: Any) -> tuple[str, str]:
    """(owner url, app-role url). Owner runs migrations; the app role is subject to RLS."""
    from alembic import command

    from fori_api.migrate import config

    owner_url = postgres.get_connection_url()
    command.upgrade(config(owner_url), "head")
    asyncio.run(_create_app_role(owner_url))
    user_part, host_part = owner_url.split("@", 1)
    scheme = user_part.split("://", 1)[0]
    return owner_url, f"{scheme}://{APP_ROLE}:{APP_PASSWORD}@{host_part}"


async def _create_core_database(owner_url: str) -> None:
    import asyncpg

    connection = await asyncpg.connect(owner_url.replace("+asyncpg", ""))
    try:
        await connection.execute("CREATE DATABASE core")
    finally:
        await connection.close()


@pytest.fixture(scope="session")
def core(postgres: Any, network: Any) -> Iterator[Any]:
    """Resana Core from ``platform/core`` with its own database in the same PostgreSQL."""
    asyncio.run(_create_core_database(postgres.get_connection_url()))
    user, password = postgres.username, postgres.password
    with running_core(
        network,
        f"postgresql+asyncpg://{user}:{password}@postgres:5432/core",
        business_time=FROZEN_AT,
    ) as running:
        yield running


# The test organisation and the people in it: key -> (name, organisation, Core role). They are
# created through Core's sign-up, organisation and invitation flows once per session.
PEOPLE: dict[str, tuple[str, str, str]] = {
    "usr_admin": ("نگار احمدی", "org_test", "owner"),
    "usr_review1": ("نیلوفر رستگار", "org_test", "admin"),
    "usr_review2": ("نگین شهیدی", "org_test", "admin"),
    "usr_hq": ("مریم ستاد", "org_test", "recruiter"),
    "usr_region": ("حمید منطقه", "org_test", "hiring_manager"),
    "usr_manager": ("علی مدیر", "org_test", "hiring_manager"),
    "usr_manager_b": ("زهرا مدیر", "org_test", "hiring_manager"),
    "usr_lead": ("سینا سرپرست", "org_test", "interviewer"),
    "usr_viewer": ("پریا بیننده", "org_test", "viewer"),
    "usr_member": ("رضا کریمی", "org_test", "viewer"),
    "usr_other": ("سارا محمدی", "org_other", "owner"),
}
ORG_NAMES = {"org_test": "شرکت آزمایشی", "org_other": "شرکت دیگر"}
LEGAL_NAME = "شرکت آزمایشی فروشگاه‌های زنجیره‌ای (سهامی خاص)"


# The plan the test organisations are on unless a test moves them (``plan`` fixture): no counts
# in the way of the scenarios, every feature on. Plans come from deploy/resana/product.yaml.
BASE_PLAN = "fori-enterprise"


@dataclass
class World:
    """Real ids of the session's organisations and people, by their test key."""

    core: Any
    orgs: dict[str, str]
    subs: dict[str, str]

    def uid(self, key: str) -> str:
        return self.subs[key]

    def org(self, key: str) -> str:
        return self.orgs.get(key, key)

    def set_plan(self, org: str, plan_id: str) -> None:
        self.core.set_plan(self.core.people["usr_ops"], self.org(org), plan_id)


@pytest.fixture(scope="session")
def people(core: Any) -> World:
    owners = {org: key for key, (_, org, role) in PEOPLE.items() if role == "owner"}
    core.sign_up("usr_ops", "عملیات رسانا", staff=True)  # Resana operations (Core staff)
    core.sign_up("usr_ops2", "عملیات رسانا ۲", staff=True)  # the second person of two-person rules
    for org, owner_key in owners.items():
        owner = core.sign_up(owner_key, PEOPLE[owner_key][0])
        core.create_org(org, owner, ORG_NAMES[org])
    for key, (name, org, role) in PEOPLE.items():
        if role == "owner":
            continue
        person = core.sign_up(key, name)
        core.add_member(core.orgs[org], core.people[owners[org]], person, role)
    world = World(core, dict(core.orgs), {k: p.sub for k, p in core.people.items()})
    for org in owners:
        world.set_plan(org, BASE_PLAN)
    for org, owner_key in owners.items():
        # created through Fori's own client, so Core installed Fori for it (Core 0013): Fori's
        # service token may act there
        installed = core.installed(core.orgs[org], core.people[owner_key])
        assert installed.get("fori") == "org_created", installed
    # the test chain is a verified company, so Resana's job board takes its openings
    core.verify_company(
        core.people[owners["org_test"]], core.people["usr_ops"], core.orgs["org_test"], LEGAL_NAME
    )
    return world


@pytest.fixture
def plan(people: World) -> Iterator[Callable[[str], None]]:
    """``plan("fori-trial")`` moves the test organisation to that plan for this test."""
    moved: list[str] = []

    def move(plan_id: str, org: str = "org_test") -> None:
        people.set_plan(org, plan_id)
        moved.append(org)

    yield move
    for org in dict.fromkeys(moved):
        people.set_plan(org, BASE_PLAN)


@pytest.fixture(autouse=True)
def frozen_clock() -> Iterator[datetime]:
    from fori_api import clock

    clock.freeze(FROZEN_AT)
    yield FROZEN_AT
    clock.reset()


@pytest.fixture
async def app(
    database_urls: tuple[str, str], core: Any, people: World, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FastAPI]:
    """The API wired to the real Core: its OIDC issuer and keys, its Platform API and the
    ``fori-api`` service account from ``deploy/resana/product.yaml``."""
    for name, value in {
        "FORI_DATABASE_URL": database_urls[1],
        "FORI_OIDC_ISSUER": core.url,
        "FORI_OIDC_JWKS_URL": f"{core.url}/.well-known/jwks.json",
        "FORI_PLATFORM_API_URL": core.platform_url,
        "FORI_PLATFORM_TOKEN_URL": f"{core.url}/oauth/token",
        "FORI_PLATFORM_CLIENT_ID": "fori-api",
        "FORI_PLATFORM_CLIENT_SECRET": "fori-api-dev-secret",
        "FORI_ACCEPT_UNSCANNED_FILES": "true",  # the test Core runs without a virus scanner
        # the ``mcp.url`` Core read from deploy/resana/product.yaml, and its host as Core sends it
        "FORI_MCP_RESOURCE_URL": core.fori_mcp_url,
        "FORI_MCP_ALLOWED_HOSTS": json.dumps(["test", f"host.docker.internal:{core.fori_port}"]),
    }.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    from fori_api.main import create_app

    application = create_app()
    async with application.router.lifespan_context(application):
        yield application
    get_settings.cache_clear()


type AsUser = Callable[..., Principal]


@dataclass
class Caller:
    """Who the test client is right now: the token and organisation it sends."""

    token: str = ""
    org: str | None = None


@pytest.fixture
def caller() -> Caller:
    return Caller()


@pytest.fixture
def as_user(people: World, caller: Caller) -> AsUser:
    """Switch the authenticated caller to a person signed up in Core:
    ``as_user("usr_member", scopes={...})``; ``agent=`` makes the call through a dynamically
    registered agent client the person consented to (the token carries ``act``)."""

    def switch(
        sub: str = "usr_admin",
        org: str | None = "org_test",
        scopes: frozenset[str] = ALL_SCOPES,
        agent: str | None = None,
        kind: str = "user",
    ) -> Principal:
        person = people.core.people[sub]
        scope = " ".join(["openid", "profile", *sorted(scopes)])
        token = people.core.token(person, scope, agent=agent is not None)
        caller.token, caller.org = token, people.org(org) if org else None
        return Principal(
            sub=person.sub,
            scopes=frozenset(scopes),
            org_id=caller.org,
            token=token,
            agent=agent,
            kind="agent" if agent else kind,
        )

    return switch


@pytest.fixture
async def client(
    app: FastAPI, as_user: AsUser, caller: Caller, people: World
) -> AsyncIterator[AsyncClient]:
    """The API in-process with the current caller's real token; ``X-Resana-Org: org_test`` (or
    another test organisation key) is sent as that organisation's real id. Public pages are
    called as an applicant's browser calls them: no token, no organisation."""

    async def authenticate(request: httpx.Request) -> None:
        if request.url.path.startswith("/v1/public/"):
            return  # applicants' browsers carry no staff token or organisation
        if "authorization" not in request.headers and caller.token:
            request.headers["Authorization"] = f"Bearer {caller.token}"
        org = request.headers.get("x-resana-org")
        if org:
            request.headers["X-Resana-Org"] = people.org(org)
        elif caller.org:
            request.headers["X-Resana-Org"] = caller.org

    as_user()
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Accept-Language": "fa"},
        event_hooks={"request": [authenticate]},
    ) as http:
        yield http


@pytest.fixture
def channels(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Core v2 with the company's Bale channel connected (a ``messenger_channel`` connection):
    Core's ``post`` and ``update`` connector actions are answered; the rest is the real Core. Put
    it before ``world`` in a test's arguments, which publishes the chain's ads."""
    return oldcore.CoreStub(channels=True).install(app.state.platform, monkeypatch.setattr)


@pytest.fixture
def legacy(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The old Core's integrations hub and browser companion, on: ``FORI_LEGACY_CORE_INTEGRATIONS``
    and the stub that answers as the old Core did. Put it before ``world`` in a test's arguments."""
    monkeypatch.setattr(get_settings(), "legacy_core_integrations", True)
    return oldcore.CoreStub().install(app.state.platform, monkeypatch.setattr)
