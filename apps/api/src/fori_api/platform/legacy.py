"""Resana's old Core (``kadr_platform``) integrations hub and browser companion.

Resana Core v2 has neither: a company's own bot is connected as a connection (``GET /connections``)
and Core posts for it, and no browser posts on a job board for the company. This client is used
only with ``FORI_LEGACY_CORE_INTEGRATIONS`` (ADR 0021) and is kept apart from ``http.py``, whose
every call is held to Core v2's route table (``tests/unit/test_core_scopes.py``).

- The hub: one action of a service the company connected in the old Core's integrations hub
  (``integration_call``) and the services connected (``hub_connections``).
- The browser companion: a browser paired with the company does the work on boards without an API
  (posts the ad with the company's own account, reads its applicants, closes it).
"""

from fori_api.platform.paths import seg
from typing import Any, Protocol

import anyio
import httpx
import structlog

from fori_api.errors import Problem

log = structlog.get_logger()

_RETRYABLE = {502, 503, 504}


class _Host(Protocol):
    """What the old Core's calls need of ``HttpPlatform``."""

    _http: httpx.AsyncClient

    async def _service_token(self) -> str: ...

    async def _call(
        self,
        method: str,
        path: str,
        *,
        idempotent: bool | None = None,
        org_id: str | None = None,
        **kwargs: Any,
    ) -> Any: ...

    async def _companion(
        self, method: str, path: str, *, org_id: str, **kwargs: Any
    ) -> httpx.Response: ...


class LegacyCore:
    async def integration_call(
        self: _Host,
        *,
        org_id: str,
        provider: str,
        action: str,
        arguments: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any] | None:
        """One action of a service the company connected in Core's integrations hub. ``None``
        when the company has not connected it or the connection is not usable: there is nothing
        to do and nothing went wrong."""
        headers = {"X-Resana-Org": org_id}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            response = await self._http.post(
                f"/integrations/providers/{seg(provider)}/actions/{seg(action)}",
                json={"arguments": arguments},
                headers={"Authorization": f"Bearer {await self._service_token()}", **headers},
            )
        except httpx.HTTPError as exc:
            log.warning("integration_call_failed", provider=provider, error=type(exc).__name__)
            raise Problem(503, "upstream-unavailable", "Resana Core is unavailable") from exc
        if response.status_code in (404, 409):
            return None
        if response.status_code >= 400:
            log.warning(
                "integration_call_refused",
                provider=provider,
                action=action,
                status=response.status_code,
            )
            raise Problem(
                503, "upstream-unavailable", "Resana Core is unavailable", detail=provider
            )
        return dict(response.json().get("result") or {})

    async def hub_connections(self: _Host, org_id: str) -> list[dict[str, Any]]:
        """The services the company connected in Core's integrations hub; empty when Core
        cannot say, so a page that lists channels still opens."""
        try:
            body = await self._call(
                "GET", "/integrations/connections", headers={"X-Resana-Org": org_id}
            )
        except Problem:
            return []
        return list((body or {}).get("items", []))

    async def _companion(
        self: _Host, method: str, path: str, *, org_id: str, **kwargs: Any
    ) -> httpx.Response:
        """A call to Core's browser companion. A task is always created with an idempotency key,
        so a retried POST queues it once."""
        for attempt in range(3):
            try:
                response = await self._http.request(
                    method,
                    f"/companion{path}",
                    headers={
                        "Authorization": f"Bearer {await self._service_token()}",
                        "X-Resana-Org": org_id,
                    },
                    **kwargs,
                )
            except httpx.TransportError as exc:
                if attempt < 2:
                    await anyio.sleep(0.2 * 2**attempt)
                    continue
                raise Problem(503, "upstream-unavailable", "Resana Core is unavailable") from exc
            if response.status_code in _RETRYABLE and attempt < 2:
                await anyio.sleep(0.2 * 2**attempt)
                continue
            if response.status_code >= 500:
                raise Problem(503, "upstream-unavailable", "Resana Core is unavailable")
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    async def companion_status(self: _Host, org_id: str) -> dict[str, Any] | None:
        """Paired browsers and their open work; ``None`` when Core cannot say."""
        try:
            response = await self._companion("GET", "/status", org_id=org_id)
        except Problem:
            return None
        return dict(response.json()) if response.status_code == 200 else None

    async def companion_task(self: _Host, *, org_id: str, task: dict[str, Any]) -> dict[str, Any]:
        response = await self._companion("POST", "/tasks", org_id=org_id, json=task)
        if response.status_code >= 400:
            try:
                detail = str(response.json().get("detail") or "")
            except ValueError:
                detail = ""
            log.warning(
                "companion_task_refused", status=response.status_code, kind=task.get("kind")
            )
            raise Problem(
                422,
                "validation-error",
                "The browser companion did not take the task",
                detail=detail[:200] or None,
            )
        return dict(response.json())

    async def companion_get(self: _Host, *, org_id: str, task_id: str) -> dict[str, Any] | None:
        response = await self._companion("GET", f"/tasks/{seg(task_id)}", org_id=org_id)
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise Problem(503, "upstream-unavailable", "Resana Core is unavailable")
        return dict(response.json())

    async def companion_tasks(
        self: _Host, *, org_id: str, ref: str | None = None, open_only: bool = False
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {"open_only": str(open_only).lower()}
        if ref:
            params["ref"] = ref
        response = await self._companion("GET", "/tasks", org_id=org_id, params=params)
        if response.status_code >= 400:
            raise Problem(503, "upstream-unavailable", "Resana Core is unavailable")
        return list(response.json().get("items", []))

    async def companion_cancel(self: _Host, *, org_id: str, task_id: str) -> None:
        response = await self._companion("POST", f"/tasks/{seg(task_id)}/cancel", org_id=org_id)
        if response.status_code >= 400 and response.status_code != 404:
            raise Problem(503, "upstream-unavailable", "Resana Core is unavailable")
