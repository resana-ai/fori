"""Fori's Kadr picker, read-only MCP tool and eligibility gate with a private partner transport."""

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fori_support import Call
from httpx import AsyncClient

from fori_api.models import Applicant, Application
from fori_api.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def partner(core: Any, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    calls: list[dict[str, str]] = []
    client = httpx.AsyncClient

    def service(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "kadr.invalid"
        assert req.url.path == "/v1/transfers/jobs"
        assert req.method == "GET"
        assert req.headers["x-resana-org"] == "org_local"
        assert req.headers["Authorization"] == "Bearer test-scope"
        assert not req.content
        params = dict(req.url.params)
        calls.append(params)
        if params.get("cursor") == "expired":
            return httpx.Response(400, json={"title": "Expired"})
        if params.get("q") == "offline":
            return httpx.Response(503)
        if params.get("q") == "private":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "hidden",
                            "title": "confidential",
                            "confidential": True,
                            "status": "open",
                        }
                    ]
                },
            )
        if not params:
            return httpx.Response(
                200, json={"items": [{"id": "legacy", "title": "Support", "status": "open"}]}
            )
        assert params["limit"] == "1"
        assert params["q"] == "مهندس"
        if "cursor" not in params:
            return httpx.Response(
                200,
                json={
                    "items": [{"id": "job_1", "title": "مهندس", "status": "open", "city": "تهران"}],
                    "next_cursor": "opaque:+/=2",
                },
            )
        assert params["cursor"] == "opaque:+/=2"
        return httpx.Response(
            200, json={"items": [{"id": "job_2", "title": "مهندس", "status": "paused"}]}
        )

    async def token(*, product: str, scope: str) -> str:
        assert product == "kadr"
        assert scope == "kadr.transfers:write"
        return "test-scope"

    def make(**kwargs: Any) -> httpx.AsyncClient:
        if isinstance(kwargs.get("transport"), httpx.ASGITransport):
            return client(**kwargs)
        return client(transport=httpx.MockTransport(service), **kwargs)

    monkeypatch.setenv("FORI_KADR_API_URL", "https://kadr.invalid")
    get_settings.cache_clear()
    monkeypatch.setattr(core, "product_token", token, raising=False)
    monkeypatch.setattr(httpx, "AsyncClient", make)
    return calls


async def consent(shop: Any, ref: str, allowed: bool = True) -> None:
    async with shop.session() as db:
        application = await db.get(Application, ref)
        person = await db.get(Applicant, application.applicant_id)
        person.pool_opt_in = allowed


async def test_search_keeps_the_same_hq_and_consent_gate_on_every_page(
    client: AsyncClient,
    shop: Any,
    act: Callable[..., None],
    partner: list[dict[str, str]],
    tool: Call,
) -> None:
    ref = await shop.person("Demo", status="eligible")
    base = f"/v1/applications/{ref}"
    path = base + "/kadr-job-search"
    act("admin")
    assert (await client.get(path)).status_code == 403
    await consent(shop, ref)
    act("manager")
    assert (await client.get(path)).status_code == 403
    act("admin", scopes=frozenset({"fori.reports:read"}))
    assert (await client.get(path)).status_code == 403
    act("admin")
    for params in [
        {"q": "x" * 101},
        {"cursor": "x" * 513},
        {"cursor": ""},
        {"limit": "101"},
        {"limit": "0"},
    ]:
        assert (await client.get(path, params=params)).status_code == 422
    assert not partner
    params = {"q": "  مهندس  ", "limit": "1"}
    first = await client.get(path, params=params)
    assert first.status_code == 200
    assert first.json()["items"][0]["id"] == "job_1"
    cursor = first.json()["next_cursor"]
    await consent(shop, ref, False)
    assert (await client.get(path, params={**params, "cursor": cursor})).status_code == 403
    assert len(partner) == 1
    await consent(shop, ref)
    second = await client.get(path, params={**params, "cursor": cursor})
    assert second.json()["items"][0]["status"] == "paused"
    assert second.json()["next_cursor"] is None
    legacy = await client.get(base + "/kadr-jobs")
    assert legacy.json()[0]["id"] == "legacy"
    assert (await client.get(path, params={"cursor": "expired"})).status_code == 400
    assert (await client.get(path, params={"q": "offline"})).status_code == 503
    private = await client.get(path, params={"q": "private"})
    assert private.status_code == 503
    assert "confidential" not in private.text
    act("admin", agent=True)
    viewed = await tool("search_kadr_jobs", application_id=ref, q="مهندس", limit=1)
    assert "items" in viewed, (list(viewed), len(partner))
    assert viewed["items"][0]["id"] == "job_1"
    assert viewed["next_cursor"] == cursor
    assert "Demo" not in str(viewed)
    visited = len(partner)
    await consent(shop, ref, False)
    assert "error" in await tool(
        "search_kadr_jobs", application_id=ref, q="مهندس", cursor=cursor, limit=1
    )
    assert len(partner) == visited
