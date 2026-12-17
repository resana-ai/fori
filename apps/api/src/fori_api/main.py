from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from starlette.routing import Route

from fori_api import __version__
from fori_api.api.v1 import public_router
from fori_api.api.v1 import router as v1
from fori_api.db import Base, create_sessionmaker
from fori_api.errors import (
    STANDARD_ERRORS,
    install_problem_handlers,
    problem_only_openapi,
    problem_responses,
)
from fori_api.health import router as health
from fori_api.idempotency import PgStore
from fori_api.mcp import ToolDeps, build_mcp, page_actions, well_known
from fori_api.mcp.once import RedisKeep
from fori_api.observability import setup_telemetry
from fori_api.platform import Platform
from fori_api.ratelimit import PgLimiter, RedisLimiter, WithoutRateLimits
from fori_api.services.hold_queue import HoldQueue
from fori_api.settings import Settings, get_settings
from fori_api.spare import Spare
from fori_api.textguard import TextGuard
from fori_common.body_limit import BodyLimit


def build_platform(settings: Settings) -> Platform:
    """Resana Core's Platform API; dev, compose, tests and production all use the real Core."""
    from fori_api.platform.http import HttpPlatform

    return HttpPlatform(settings)


def create_app(platform: Platform | None = None) -> FastAPI:
    settings = get_settings()
    engine, sessionmaker = create_sessionmaker(
        str(settings.database_url),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )
    platform = platform or build_platform(settings)
    tool_deps = ToolDeps(sessionmaker=sessionmaker, platform=platform)
    mcp_server, mcp_app = build_mcp(settings, tool_deps)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Configure ORM fields and relationships before accepting concurrent requests.
        Base.registry.configure()
        redis = (
            Redis.from_url(str(settings.redis_url), socket_connect_timeout=2, socket_timeout=2)
            if settings.redis_url
            else None
        )
        if redis:
            tool_deps.calls = RedisKeep(redis)
        limiter: Any = PgLimiter(sessionmaker)
        if redis:
            limiter = Spare(RedisLimiter(redis), limiter)
        # A fallback between reserve and complete would leave the first store
        # pending and let another worker run the request against the second.
        app.state.idempotency = PgStore(sessionmaker)
        app.state.hold_queue = HoldQueue(sessionmaker, settings.db_pool_size)
        app.state.limiter = limiter if settings.rate_limits else WithoutRateLimits(limiter)
        async with mcp_server.session_manager.run():
            try:
                yield
            finally:
                app.state.shutting_down = True
                if redis is not None:
                    await redis.aclose()
                await platform.aclose()
                await engine.dispose()

    app = FastAPI(
        title="fori API",
        version=__version__,
        description="fori — part of Resana AI. Conventions: README §7 of the Resana docs.",
        lifespan=lifespan,
        openapi_tags=[{"name": "me", "description": "The calling user and their permissions"}],
        generate_unique_id_function=lambda route: route.name,  # operationId = function name
    )
    app.state.sessionmaker = sessionmaker
    app.state.platform = platform
    app.state.settings = settings
    install_problem_handlers(app)
    problem_only_openapi(app)
    app.add_middleware(TextGuard)  # inside CORS, so its 422 carries the CORS headers too
    app.add_middleware(BodyLimit)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "ETag",
            "Location",
            "X-Next-Cursor",
            "X-Total-Count",
            "RateLimit-Limit",
            "RateLimit-Remaining",
            "RateLimit-Reset",
            "Retry-After",
        ],
    )
    app.include_router(public_router, prefix="/v1", responses=problem_responses(*STANDARD_ERRORS))
    app.include_router(health)
    app.include_router(well_known)  # RFC 9728 metadata of /mcp, naming Core
    app.include_router(v1, prefix="/v1")
    page_actions.bind(app)
    for path in ("/mcp", "/mcp/"):
        app.router.routes.append(Route(path, endpoint=mcp_app))
    setup_telemetry(
        app,
        service_name="fori-api",
        endpoint=settings.otel_endpoint,
        log_level=settings.log_level,
    )
    return app


def create_worker() -> FastAPI:
    """Build a dedicated Uvicorn worker before it has handled any requests.

    Route schemas and ORM descriptors live for this process's whole lifetime.
    Keep that startup graph out of later full collections. Application libraries,
    embedded users and test clients use create_app without process-global changes.
    Objects allocated by lifespan and requests remain subject to normal GC.
    """
    import gc

    app = create_app()
    Base.registry.configure()
    if gc.isenabled() and not gc.get_freeze_count():
        gc.collect()
        gc.freeze()
    return app


def __getattr__(name: str) -> FastAPI:
    # `uvicorn fori_api.main:app` builds the app lazily, so importing this module needs no env.
    if name == "app":
        return create_app()
    raise AttributeError(name)
