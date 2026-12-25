"""Public Core client methods validate dynamic route identifiers before issuing credentials."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest

from fori_api.errors import Problem
from fori_api.platform.http import HttpPlatform
from fori_api.settings import Settings

pytestmark = pytest.mark.anyio
ORG = "org_demo"
BASE = "https://core.invalid/platform/v1"


@asynccontextmanager
async def capture() -> AsyncIterator[tuple[HttpPlatform, list[bytes]]]:
    paths: list[bytes] = []

    def respond(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.raw_path.split(b"?")[0])
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "test", "expires_in": 300})
        if request.url.raw_path.endswith(b"/gone"):
            return httpx.Response(404, json={"code": "not_found"})
        return httpx.Response(200, json={"url": "https://files.invalid/a", "version": 1})

    async with httpx.AsyncClient(
        base_url=BASE, transport=httpx.MockTransport(respond)
    ) as transport:
        client = HttpPlatform(
            Settings(
                database_url="postgresql+asyncpg://test:test@localhost/test",
                oidc_issuer="https://core.invalid",
                oidc_jwks_url="https://core.invalid/jwks",
                secret_key="s" * 40,
                platform_api_url=BASE,
                platform_token_url="https://core.invalid/token",
            )
        )
        await client.aclose()
        client._http = transport
        yield client, paths


@pytest.mark.parametrize(
    "bad",
    [
        "",
        ".",
        "..",
        "item/other",
        "item?next",
        "a@b",
        "item#fragment",
        "item\\file",
        "%2F",
        "x y",
        "abc\n",
        "a\0b",
        "a" * 256,
    ],
)
async def test_client_refuses_invalid_route_fields_before_any_request(bad: str) -> None:
    async with capture() as (client, paths):
        v = bad
        for invoke in (
            lambda: client.get_user(v),
            lambda: client.org_profile(v),
            lambda: client.org_members(v),
            lambda: client.verify_otp(otp_id=v, code="000000"),
            lambda: client.file_url(v),
            lambda: client.delete_file(v),
            lambda: client.revoke_grant(v),
            lambda: client.message(message_id=v),
            lambda: client.put_hire(ref_id=v, org_id=ORG, record={}),
            lambda: client.report_dsr_result(dsr_id=v, status="done"),
            lambda: client.set_job_status(org_id=ORG, job_id=v, status="closed"),
            lambda: client.job_application(v, org_id=ORG, grant_id=None),
            lambda: client.connector_action(
                org_id=ORG, provider=v, action="status", payload={}, idempotency_key="test"
            ),
            lambda: client.connector_action(
                org_id=ORG, provider="bale", action=v, payload={}, idempotency_key="test"
            ),
            lambda: client.delete_webhook(org_id=ORG, webhook_id=v),
            lambda: client.test_webhook(org_id=ORG, webhook_id=v),
            lambda: client.integration_call(org_id=ORG, provider=v, action="status", arguments={}),
            lambda: client.integration_call(org_id=ORG, provider="bale", action=v, arguments={}),
            lambda: client.companion_get(org_id=ORG, task_id=v),
            lambda: client.companion_cancel(org_id=ORG, task_id=v),
        ):
            with pytest.raises(Problem) as rejected:
                await invoke()
            assert rejected.value.status == 404
            assert not paths


async def test_valid_id_keeps_one_encoded_segment() -> None:
    async with capture() as (client, paths):
        assert await client.file_url("file:rec.1") == "https://files.invalid/a"
        assert paths == [b"/token", b"/platform/v1/files/file%3Arec.1/url"]
