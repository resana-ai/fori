"""The calls Fori makes to Core for a company's channels (``GET /connections`` and Core v2's
connector actions) and, with ``FORI_LEGACY_CORE_INTEGRATIONS``, to the old Core's integrations hub,
against a Core scripted with the real shapes (``httpx.MockTransport``)."""

import json
from typing import Any

import httpx
import pytest

from fori_api.errors import Problem
from fori_api.platform.http import HttpPlatform
from fori_api.services import imports
from fori_api.settings import Settings

pytestmark = pytest.mark.anyio

BASE = "https://api.resana.test/platform/v1"
SEND = "/platform/v1/integrations/providers/bale/actions/send_message"
Reply = httpx.Response | Exception


class ScriptedCore:
    """Answers each (method, path) from a queue; the last answer repeats. Records the requests."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], list[Reply]] = {}
        self.requests: list[httpx.Request] = []

    def on(self, method: str, path: str, *replies: Reply) -> None:
        self.routes[(method, path)] = list(replies)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "svc", "expires_in": 600})
        replies = self.routes[(request.method, request.url.path)]
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def to(self, method: str, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if (r.method, r.url.path) == (method, path)]


@pytest.fixture
def core() -> ScriptedCore:
    return ScriptedCore()


@pytest.fixture
def platform(core: ScriptedCore) -> HttpPlatform:
    client = HttpPlatform(
        Settings(
            database_url="postgresql+asyncpg://u:p@db/x",
            oidc_issuer="https://id.test",
            oidc_jwks_url="https://id.test/jwks",
            secret_key="s" * 40,
            platform_api_url=BASE,
            platform_token_url="https://id.test/token",
        )
    )
    client._http = httpx.AsyncClient(
        base_url=BASE, transport=httpx.MockTransport(core.handle), timeout=5
    )
    return client


async def test_the_companys_bot_is_called_through_the_old_cores_hub(
    core: ScriptedCore, platform: HttpPlatform
) -> None:
    core.on(
        "POST",
        SEND,
        httpx.Response(
            200, json={"connection_id": "conn_1", "provider": "bale", "result": {"message_id": "9"}}
        ),
    )
    call: dict[str, Any] = {
        "org_id": "org_1",
        "provider": "bale",
        "action": "send_message",
        "arguments": {"text": "صندوقدار"},
    }
    assert await platform.integration_call(**call, idempotency_key="pub:1:posted") == {
        "message_id": "9"
    }
    [sent] = core.to("POST", SEND)
    assert sent.headers["authorization"] == "Bearer svc"
    assert sent.headers["x-resana-org"] == "org_1"
    assert sent.headers["idempotency-key"] == "pub:1:posted"
    assert json.loads(sent.read()) == {"arguments": {"text": "صندوقدار"}}
    for status in (404, 409):
        core.on("POST", SEND, httpx.Response(status, json={"code": "CORE_NO_CONNECTION"}))
        assert await platform.integration_call(**call) is None
    core.on("POST", SEND, httpx.Response(429, json={"code": "CORE_PROVIDER_RATE_LIMITED"}))
    with pytest.raises(Problem):
        await platform.integration_call(**call)
    core.on("POST", SEND, httpx.ConnectError("down"))
    with pytest.raises(Problem):
        await platform.integration_call(**call)
    await platform.aclose()


async def test_connected_services_are_listed_and_a_retry_keeps_the_company(
    core: ScriptedCore, platform: HttpPlatform
) -> None:
    path = "/platform/v1/integrations/connections"
    core.on(
        "GET",
        path,
        httpx.Response(502),
        httpx.Response(200, json={"items": [{"provider": "bale", "status": "active"}]}),
    )
    assert await platform.hub_connections("org_1") == [{"provider": "bale", "status": "active"}]
    assert [r.headers["x-resana-org"] for r in core.to("GET", path)] == ["org_1", "org_1"]
    core.on("GET", path, httpx.Response(500))
    assert await platform.hub_connections("org_1") == []
    await platform.aclose()


async def test_channel_connections_are_called_the_way_core_v2_defines_them(
    core: ScriptedCore, platform: HttpPlatform
) -> None:
    channel = {
        "id": "con_1",
        "provider": "bale",
        "kind": "messenger_channel",
        "status": "active",
        "display_name": "کانال بله",
    }
    core.on("GET", "/platform/v1/connections", httpx.Response(200, json={"items": [channel]}))
    post = "/platform/v1/connectors/bale/post"
    core.on(
        "POST",
        post,
        httpx.Response(502),
        httpx.Response(
            200, json={"external_ref": "post_1", "url": "https://ble.ir/j/1", "status": "x"}
        ),
    )
    assert await platform.connections("org_1") == [channel]
    [asked] = core.to("GET", "/platform/v1/connections")
    assert asked.headers["x-resana-org"] == "org_1"
    posted = await platform.connector_action(
        org_id="org_1",
        provider="bale",
        action="post",
        payload={"connection_id": "con_1", "text": "آگهی"},
        idempotency_key="pub:pub_1:posted",
    )
    assert posted["external_ref"] == "post_1"
    sent = core.to("POST", post)
    assert [r.headers["idempotency-key"] for r in sent] == ["pub:pub_1:posted"] * 2
    assert {r.headers["x-resana-org"] for r in sent} == {"org_1"}
    assert json.loads(sent[0].content) == {
        "org_id": "org_1",
        "connection_id": "con_1",
        "text": "آگهی",
    }

    core.on(
        "POST",
        "/platform/v1/connectors/bale/update",
        httpx.Response(
            422, json={"title": "Unprocessable", "status": 422, "detail": "chat not found"}
        ),
    )
    with pytest.raises(Problem) as refused:
        await platform.connector_action(
            org_id="org_1",
            provider="bale",
            action="update",
            payload={"external_ref": "post_1", "text": "✅"},
            idempotency_key="pub:pub_1:closed",
        )
    assert (refused.value.status, refused.value.detail) == (409, "chat not found")
    core.on("GET", "/platform/v1/connections", httpx.Response(503))
    with pytest.raises(Problem) as down:
        await platform.connections("org_1")
    assert down.value.status == 503
    await platform.aclose()


async def test_a_refusal_core_explains_is_passed_on_not_turned_into_a_missing_integration(
    core: ScriptedCore, platform: HttpPlatform
) -> None:
    path = "/platform/v1/connectors/telegram/post"
    core.on("POST", path, httpx.Response(409, json={"code": "CORE_ORG_CLOSED", "title": "closed"}))
    with pytest.raises(Problem) as closed:
        await platform.connector_action(
            org_id="org_1", provider="telegram", action="post", payload={}, idempotency_key="k-1"
        )
    assert (closed.value.status, closed.value.slug) == (409, "org-closed")
    await platform.aclose()


def test_a_page_is_remembered_by_a_label_not_by_its_address() -> None:
    label = imports.source_label("https://divar.ir/v/abc ")
    assert label == imports.source_label("https://divar.ir/v/abc")
    assert label != imports.source_label("https://divar.ir/v/abd")
    assert label.startswith("src:")
    assert "divar" not in label
    assert len(label) == 28


async def test_ad_prompt_registration_and_org_attribution(
    core: ScriptedCore, platform: HttpPlatform
) -> None:
    prompt = "prompts/fori/ad_polish"
    registration = f"/platform/v1/ai/prompts/{prompt}"
    completion = "/platform/v1/ai/completions"
    core.on("PUT", registration, httpx.Response(200, json={"version": 1}))
    core.on(
        "POST",
        completion,
        httpx.Response(200, json={"output": "کار در شعبه مرکزی"}),
        httpx.Response(200, json={"output": {"unexpected": "text"}}),
        httpx.Response(503, json={"code": "ai_unavailable"}),
    )
    fields = {"title": "صندوقدار", "branch": "مرکزی"}
    text = "کار در فروشگاه"

    async def suggest(org: str) -> str | None:
        return await platform.polish_text(prompt=prompt, text=text, fields=fields, org_id=org)

    assert await suggest("org_1") == "کار در شعبه مرکزی"
    assert await suggest("org_2") is None
    assert await suggest("org_3") is None
    [registered] = core.to("PUT", registration)
    spec = json.loads(registered.read())
    assert spec["user"] == "{{ input.text }}"
    assert spec["output_schema"]["required"] == ["text"]
    calls = core.to("POST", completion)
    assert [call.headers["x-resana-org"] for call in calls] == ["org_1", "org_2", "org_3"]
    assert json.loads(calls[0].read()) == {
        "prompt": prompt,
        "input": {"text": text, "fields": fields},
        "timeout_seconds": 55.0,
    }
    await platform.aclose()


async def test_invalid_or_unregistered_ad_prompt_does_not_send_data(
    core: ScriptedCore, platform: HttpPlatform
) -> None:
    prompt = "prompts/fori/ad_polish"
    registration = f"/platform/v1/ai/prompts/{prompt}"
    core.on("PUT", registration, httpx.Response(403, json={"code": "forbidden"}))
    for key in ("prompts/other/ad_polish", prompt):
        assert await platform.polish_text(prompt=key, text="پیش‌نویس", fields={}) is None
    assert len(core.to("PUT", registration)) == 1
    assert core.to("POST", "/platform/v1/ai/completions") == []
    await platform.aclose()


async def test_a_policy_check_names_the_content_and_the_run(
    core: ScriptedCore, platform: HttpPlatform
) -> None:
    path = "/platform/v1/policies/check"
    core.on("POST", path, httpx.Response(200, json={"decision": "allow", "reason": "yes"}))
    arguments = {"offer_id": "ofr_1", "idempotency_key": "take-0001", "note": None}
    answer = await platform.check_policy(
        org_id="org_1",
        agent="resana.copilot",
        subject="usr_1",
        action="withdraw_offer",
        tool_class="outward",
        arguments=arguments,
        run_id="run_1",
    )
    assert answer["decision"] == "allow"
    [sent] = core.to("POST", path)
    body = json.loads(sent.read())
    assert body["arguments"] == arguments, "as they arrived, nothing added or left out"
    assert body["run_id"] == "run_1"
    assert "payload" not in body
    await platform.aclose()
