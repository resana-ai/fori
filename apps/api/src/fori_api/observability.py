"""OpenTelemetry traces, JSON logs with trace ids, and Prometheus RED metrics (handbook §16).

Metric names follow the OpenTelemetry HTTP semantic conventions so the SLO queries in Sloth and the
Argo Rollouts analysis (``http_server_request_duration_seconds_count{service=…}``) work unchanged.
"""

import re
import time
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import FastAPI, Response
from opentelemetry import trace
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fori_api.db import SessionMaker, system_session
from fori_api.models.platform import OutboxEvent
from fori_common.logs import configure_logging

REQUEST_DURATION = Histogram(
    "http_server_request_duration_seconds",
    "Duration of HTTP server requests",
    ["service", "http_request_method", "http_route", "http_response_status_code"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 10),
)
EVENTS_PUBLISHED = Counter(
    "fori_events_published_total", "CloudEvents relayed from the outbox", ["topic"]
)
# an event nobody will ever take: the log has its id under ``event_set_aside``
EVENTS_SET_ASIDE = Counter(
    "fori_events_set_aside_total", "CloudEvents refused for good and set aside", ["topic"]
)
# a Platform API call Core refused for a core scope Fori's manifest lacks, even with a new token
PLATFORM_SCOPE_MISSING = Counter(
    "fori_platform_scope_missing_total",
    "Platform API calls refused with insufficient_scope",
    ["scope"],
)

OUTBOX_REFUSED = Gauge(
    "fori_outbox_refused",
    "Rows set aside, by kind (deletion = about a person's erased or exported data); alert above 0",
    ["kind"],
)
OUTBOX_AGE = Gauge(
    "fori_outbox_oldest_waiting_seconds", "Age of the oldest event or answer still waiting"
)


async def outbox_state(sessionmaker: SessionMaker) -> None:
    """The relay is a process of its own without an address, so the API reads its state here."""
    async with system_session(sessionmaker) as session:
        marks = await session.execute(
            select(OutboxEvent.refused, func.count())
            .where(OutboxEvent.refused.is_not(None))
            .group_by(OutboxEvent.refused)
        )
        found = {str(kind): int(number) for kind, number in marks}
        oldest = await session.scalar(
            select(func.min(OutboxEvent.created_at)).where(
                OutboxEvent.published_at.is_(None), OutboxEvent.refused.is_(None)
            )
        )
    for kind in ("deletion", "entry"):
        OUTBOX_REFUSED.labels(kind).set(found.get(kind, 0))
    OUTBOX_AGE.set((datetime.now(UTC) - oldest).total_seconds() if oldest else 0)


_access_log = structlog.get_logger("access")


def _trace_ids(_: Any, __: str, event: dict[str, Any]) -> dict[str, Any]:
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        event["trace_id"] = format(ctx.trace_id, "032x")
        event["span_id"] = format(ctx.span_id, "016x")
    return event


class RouteTemplates:
    """Maps a request path to its OpenAPI template (``/v1/things/{thing_id}``) for metric labels.

    FastAPI 0.159 resolves included routers lazily, so the matched route only knows its own relative
    path; matching against the published templates keeps label cardinality bounded and stable.
    """

    def __init__(self, app: Any) -> None:
        self._app = app
        # Resolve included routes once at startup, before readiness is announced.
        self._by_depth: dict[int, list[tuple[re.Pattern[str], str]]] = {}
        for pattern, template in self._compile():
            self._by_depth.setdefault(template.rstrip("/").count("/"), []).append(
                (pattern, template)
            )

    def _compile(self) -> list[tuple[re.Pattern[str], str]]:
        from fastapi.routing import APIRoute, iter_route_contexts

        # Resolve router prefixes without serializing every response schema on the
        # first request. Only route templates become labels, never the requested IDs.
        paths = [
            path
            for route in iter_route_contexts(self._app.routes)
            if isinstance(route.route, APIRoute)
            and route.route.include_in_schema
            and (path := route.path_format)
        ]
        # literal segments win over parameters: /things/export before /things/{thing_id}
        paths.sort(key=lambda p: (p.count("{"), -len(p)))
        return [(re.compile("^" + re.sub(r"\{[^/]+\}", "[^/]+", p) + "/?$"), p) for p in paths]

    def match(self, path: str) -> str:
        for pattern, template in self._by_depth.get(path.rstrip("/").count("/"), []):
            if pattern.match(path):
                return template
        return "/mcp" if path.startswith("/mcp") else "unmatched"


class MetricsMiddleware:
    def __init__(self, app: ASGIApp, service: str, templates: RouteTemplates) -> None:
        self.app = app
        self.service = service
        self.templates = templates

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        status_code = 500
        response_start = None

        async def observe(message: Message) -> None:
            nonlocal status_code, response_start
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_start = time.perf_counter()
            await send(message)

        try:
            await self.app(scope, receive, observe)
        finally:
            path = scope["path"]
            root_path = scope.get("root_path", "")
            if root_path and path.startswith(root_path):
                path = path[len(root_path) :]
            if path not in {"/livez", "/readyz", "/metrics"}:
                route = self.templates.match(path)
                elapsed = (response_start or time.perf_counter()) - start
                REQUEST_DURATION.labels(
                    self.service, scope["method"], route, str(status_code)
                ).observe(elapsed)
                _access_log.info(
                    "http_request",
                    method=scope["method"],
                    route=route,
                    status=status_code,
                    duration_ms=round(elapsed * 1000, 1),
                )


def setup_telemetry(
    app: FastAPI, service_name: str, endpoint: str | None, log_level: str = "INFO"
) -> None:
    configure_logging(log_level, extra_processors=[_trace_ids])
    app.add_middleware(MetricsMiddleware, service=service_name, templates=RouteTemplates(app))

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        try:
            if (factory := getattr(app.state, "sessionmaker", None)) is not None:
                await outbox_state(factory)
        except SQLAlchemyError, OSError:  # the other numbers still answer without the database
            structlog.get_logger().warning("outbox_state_unknown")
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    if not endpoint:
        return
    _instrument(app, service_name, endpoint)


def _instrument(
    app: FastAPI, service_name: str, endpoint: str
) -> None:  # pragma: no cover - OTLP glue
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name, "service.namespace": "resana"})
    )
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="livez,readyz,metrics")
    SQLAlchemyInstrumentor().instrument()
    HTTPXClientInstrumentor().instrument()
