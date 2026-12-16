"""Resana Core Platform API (https://api.resana.ai/platform/v1): the only way this product reaches
identity, organisations/authorisation, consent, comms, files, documents, billing and agents.

``get_platform`` returns the app-wide :class:`~fori_api.platform.http.HttpPlatform`. Dev, compose,
tests and production all talk to a real Core (the vendored ``platform/core`` locally).
"""

from typing import Any, Protocol

from fastapi import Request

from fori_api.platform.models import (
    Entitlements,
    Notification,
    OrgMember,
    OtpChallenge,
    PlatformUser,
    Upload,
)


class Platform(Protocol):
    async def authz_check(
        self, *, subject: str, relation: str, object: str, org_id: str | None = None
    ) -> bool: ...
    async def authz_write(
        self, *, subject: str, relation: str, object: str, org_id: str | None = None
    ) -> None: ...
    async def authz_delete(
        self, *, subject: str, relation: str, object: str, org_id: str | None = None
    ) -> None: ...
    async def get_user(self, user_id: str, org_id: str | None = None) -> PlatformUser: ...
    # orgs + companies: display name and whether the employer identity is verified
    async def org_profile(self, org_id: str) -> dict[str, Any]: ...
    async def org_members(self, org_id: str) -> list[OrgMember]: ...
    async def send_otp(
        self, *, destination: str, purpose: str, binding: str, org_id: str | None = None
    ) -> OtpChallenge: ...
    async def verify_otp(self, *, otp_id: str, code: str) -> str | None: ...
    async def notify(self, notification: Notification) -> str: ...
    async def create_upload(
        self, *, filename: str, content_type: str, size: int, purpose: str, org_id: str | None
    ) -> Upload: ...
    async def store_file(
        self, *, filename: str, content_type: str, data: bytes, purpose: str, org_id: str | None
    ) -> str: ...
    async def file_url(
        self, file_id: str, *, ttl_seconds: int = 60, org_id: str | None = None
    ) -> str: ...
    async def delete_file(self, file_id: str, *, org_id: str | None = None) -> None: ...
    async def parse_document(
        self, *, file_id: str, kind: str, retain: bool = True, org_id: str | None = None
    ) -> dict[str, Any]: ...
    async def render_document(
        self,
        *,
        template: str,
        data: dict[str, Any],
        fmt: str = "pdf",
        org_id: str | None = None,
    ) -> str: ...
    async def create_grant(
        self,
        *,
        subject: str,
        audience: str,
        purpose: str,
        data: list[str],
        org_id: str | None = None,
        contact: str | None = None,
    ) -> str: ...
    async def revoke_grant(self, grant_id: str) -> None: ...
    async def message(self, *, message_id: str, org_id: str | None = None) -> dict[str, Any]: ...
    async def put_hire(self, *, ref_id: str, org_id: str, record: dict[str, Any]) -> None: ...
    async def product_token(self, *, product: str, scope: str) -> str: ...
    async def report_dsr_result(
        self,
        *,
        dsr_id: str,
        status: str,
        export_file_id: str | None = None,
        summary: dict[str, Any] | None = None,
    ) -> None: ...
    async def entitlements(self, org_id: str) -> Entitlements: ...
    async def report_usage(
        self, *, org_id: str, metric: str, quantity: int, idempotency_key: str
    ) -> None: ...
    # comms: replies in the Fori bot conversation (Bale / Telegram)
    async def send_message(
        self,
        *,
        channel: str,
        chat_id: str,
        text: str,
        buttons: list[list[dict[str, str]]] | None = None,
        org_id: str | None = None,
    ) -> str: ...
    # ai: speech to text only (no tone, emotion or speaker analysis) and optional ad polishing
    async def transcribe_audio(self, *, file_id: str, language: str = "fa") -> str | None: ...
    async def polish_text(
        self, *, prompt: str, text: str, fields: dict[str, Any], org_id: str | None = None
    ) -> str | None: ...
    # agents: Resana's policy decides whether an agent may act outward now (Core approvals)
    async def check_policy(
        self,
        *,
        org_id: str,
        agent: str,
        subject: str,
        action: str,
        tool_class: str,
        arguments: dict[str, Any],
        run_id: str | None,
    ) -> dict[str, Any]: ...
    # integrations: Resana's job board, the company's own channels, partner boards and webhooks
    async def upsert_job(self, *, org_id: str, body: dict[str, Any]) -> dict[str, Any]: ...
    async def set_job_status(self, *, org_id: str, job_id: str, status: str) -> None: ...
    async def job_application(
        self, application_id: str, *, org_id: str, grant_id: str | None
    ) -> dict[str, Any]: ...
    async def connections(self, org_id: str) -> list[dict[str, Any]]: ...
    async def connector_action(
        self,
        *,
        org_id: str,
        provider: str,
        action: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]: ...
    async def webhooks(self, org_id: str) -> list[dict[str, Any]]: ...
    async def create_webhook(
        self, *, org_id: str, url: str, events: list[str]
    ) -> dict[str, Any]: ...
    async def delete_webhook(self, *, org_id: str, webhook_id: str) -> None: ...
    async def test_webhook(self, *, org_id: str, webhook_id: str) -> dict[str, Any]: ...
    # the old Core's integrations hub (platform/legacy.py, FORI_LEGACY_CORE_INTEGRATIONS only):
    # the company's own bot, connected once there. Resana Core v2 has connections instead.
    async def integration_call(
        self,
        *,
        org_id: str,
        provider: str,
        action: str,
        arguments: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any] | None: ...
    async def hub_connections(self, org_id: str) -> list[dict[str, Any]]: ...
    # the old Core's browser companion (platform/legacy.py, FORI_LEGACY_CORE_INTEGRATIONS only): a
    # browser paired with the company does the work on boards without an API (posts the ad with the
    # company's own account, reads its applicants, closes it). Resana Core v2 has none.
    async def companion_status(self, org_id: str) -> dict[str, Any] | None: ...
    async def companion_task(self, *, org_id: str, task: dict[str, Any]) -> dict[str, Any]: ...
    async def companion_get(self, *, org_id: str, task_id: str) -> dict[str, Any] | None: ...
    async def companion_tasks(
        self, *, org_id: str, ref: str | None = None, open_only: bool = False
    ) -> list[dict[str, Any]]: ...
    async def companion_cancel(self, *, org_id: str, task_id: str) -> None: ...
    async def aclose(self) -> None: ...


async def get_platform(request: Request) -> Platform:
    platform: Platform = request.app.state.platform
    return platform


__all__ = ["Platform", "get_platform"]
