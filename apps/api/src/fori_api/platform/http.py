"""HTTP client for the Core Platform API: client-credentials auth, timeouts, bounded retries."""

from fori_api.platform.paths import seg
import time
import uuid
from typing import Any

import anyio
import httpx
import structlog

from fori_api.errors import Problem
from fori_api.observability import PLATFORM_SCOPE_MISSING
from fori_api.platform.legacy import LegacyCore
from fori_api.platform.topics import topic_of
from fori_api.platform.models import (
    Entitlements,
    Notification,
    OrgMember,
    OtpChallenge,
    PlatformUser,
    Upload,
)
from fori_api.platform.prompts import AD_POLISH, AD_POLISH_ID
from fori_api.settings import Settings

log = structlog.get_logger()

_RETRYABLE = {502, 503, 504}


def _core_detail(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    detail = body.get("detail") if isinstance(body, dict) else None
    return str(detail)[:300] if detail else None


# Core answers a person can act on, as Fori's own problems; anything else is Core being unavailable
_PASSED_ON = {
    "rate_limited": (429, "rate-limited", "Too many requests"),
    "quota_exceeded": (402, "plan-limit-reached", "Plan limit reached"),
    "undeliverable": (422, "undeliverable", "No verified phone or e-mail to send to"),
    "consent_required": (403, "consent-required", "The person has not given consent"),
    "company_not_verified": (
        403,
        "company-not-verified",
        "Resana publishes jobs of verified companies only",
    ),
    # the organisation was closed in Core (core.org.closed): final, never retried
    "org_closed": (409, "org-closed", "The organisation was closed"),
    # Fori is not installed for the organisation in Resana (an owner or admin installs it there):
    # final until then, never retried
    "org_not_installed": (409, "not-installed", "Fori is not installed for this organisation"),
}


def _problem_of(exc: Exception, upstream: dict[str, Any]) -> Problem:
    code = str(upstream.get("upstream_code") or "").lower().removeprefix("core_")
    if code in _PASSED_ON:
        status, slug, title = _PASSED_ON[code]
        extra: dict[str, Any] = {}
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.headers.get("retry-after"):
            extra["retry_after"] = exc.response.headers["retry-after"]
        return Problem(status, slug, title, **extra)
    return Problem(503, "upstream-unavailable", "Resana Core is unavailable")


def _upstream_problem(exc: Exception) -> dict[str, Any]:
    """Status and RFC 9457 type/code/title of Core's answer, for the log (never the detail, which
    may quote input)."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return {}
    answer: dict[str, Any] = {"status": exc.response.status_code}
    try:
        body = exc.response.json()
    except ValueError:
        return answer
    if isinstance(body, dict):
        for field in ("type", "code", "title"):
            if isinstance(body.get(field), str):
                answer[f"upstream_{field}"] = body[field][:120]
        errors = body.get("errors") or body.get("detail")
        if isinstance(errors, list):
            answer["upstream_fields"] = [
                ".".join(str(p) for p in e.get("loc", []))
                for e in errors[:5]
                if isinstance(e, dict)
            ]
    return answer


def _topic(notification: Notification) -> dict[str, str]:
    """The topic a person's own choices in Core go by; only a person with an account has any."""
    topic = topic_of(notification.template) if notification.recipient.user_id else None
    return {"topic": topic} if topic else {}


class HttpPlatform(LegacyCore):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._http = httpx.AsyncClient(
            base_url=str(settings.platform_api_url).rstrip("/"),
            timeout=settings.platform_timeout_seconds,
            headers={"User-Agent": "fori-api"},
        )
        self._token: str | None = None
        self._token_expires = 0.0
        self._lock = anyio.Lock()
        self._prompt_lock = anyio.Lock()
        self._polish_registered = False
        # membership and relation answers change rarely: cache them briefly per pod (handbook §6.5)
        self._authz_cache: dict[tuple[str, str, str], tuple[bool, float]] = {}

    async def _service_token(self) -> str:
        async with self._lock:
            if self._token and time.monotonic() < self._token_expires - 60:
                return self._token
            token_url = self._settings.platform_token_url
            if token_url is None:
                raise Problem(
                    503, "upstream-unavailable", "Resana Core is unavailable", detail="no token url"
                )
            response = await self._http.post(
                str(token_url),
                data={"grant_type": "client_credentials", "scope": "platform"},
                auth=(
                    self._settings.platform_client_id,
                    self._settings.platform_client_secret.get_secret_value(),
                ),
            )
            response.raise_for_status()
            body = response.json()
            self._token = str(body["access_token"])
            self._token_expires = time.monotonic() + float(body.get("expires_in", 300))
            return self._token

    async def _call(
        self,
        method: str,
        path: str,
        *,
        idempotent: bool | None = None,
        org_id: str | None = None,
        **kwargs: Any,
    ) -> Any:
        """One Platform API call. ``org_id`` goes in Core's ``X-Resana-Org`` header; every POST
        carries an ``Idempotency-Key`` (the caller's, or a fresh one reused across retries)."""
        retries = (
            2
            if (idempotent if idempotent is not None else method in {"GET", "PUT", "DELETE"})
            else 0
        )
        extra_headers = dict(kwargs.pop("headers", {}))
        if org_id:
            extra_headers["X-Resana-Org"] = org_id
        if method == "POST":
            extra_headers.setdefault("Idempotency-Key", uuid.uuid4().hex)
        for attempt in range(retries + 1):
            try:
                response = await self._send(method, path, extra_headers, **kwargs)
                if response.status_code in _RETRYABLE and attempt < retries:
                    await anyio.sleep(0.2 * 2**attempt)
                    continue
                if response.status_code == 404:
                    raise Problem(404, "not-found", "Not found")
                response.raise_for_status()
                return response.json() if response.content else None
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                if attempt < retries and isinstance(exc, httpx.TransportError):
                    await anyio.sleep(0.2 * 2**attempt)
                    continue
                upstream = _upstream_problem(exc)
                log.warning(
                    "platform_call_failed",
                    method=method,
                    path=path,
                    error=type(exc).__name__,
                    **upstream,
                )
                raise _problem_of(exc, upstream) from exc
        raise AssertionError("unreachable")  # pragma: no cover

    async def _send(
        self, method: str, path: str, extra_headers: dict[str, str], **kwargs: Any
    ) -> httpx.Response:
        """The request with Fori's service token. Core checks a scope on every route and a token's
        scopes are fixed when it is issued: on ``insufficient_scope`` Fori asks once for a new
        token (Core may have reloaded Fori's manifest since), then reports the missing scope."""
        for fresh in (False, True):
            token = await self._service_token()
            response = await self._http.request(
                method,
                path,
                headers={"Authorization": f"Bearer {token}", **extra_headers},
                **kwargs,
            )
            challenge = response.headers.get("www-authenticate", "")
            if response.status_code != 403 or 'error="insufficient_scope"' not in challenge:
                return response
            if fresh:
                needed = challenge.partition('scope="')[2].partition('"')[0]
                log.error("platform_scope_missing", method=method, path=path, scope=needed)
                PLATFORM_SCOPE_MISSING.labels(scope=needed).inc()
                return response
            async with self._lock:
                if self._token == token:
                    self._token = None
        raise AssertionError("unreachable")  # pragma: no cover

    async def authz_check(
        self, *, subject: str, relation: str, object: str, org_id: str | None = None
    ) -> bool:
        key = (subject, relation, object)
        cached = self._authz_cache.get(key)
        if cached and cached[1] > time.monotonic():
            return cached[0]
        body = await self._call(
            "POST",
            "/authz/check",
            idempotent=True,
            json={"subject": subject, "relation": relation, "object": object},
            org_id=org_id or (object.removeprefix("org:") if object.startswith("org:") else None),
        )
        allowed = bool(body["allowed"])
        self._authz_cache[key] = (allowed, time.monotonic() + self._settings.authz_cache_seconds)
        if len(self._authz_cache) > 10_000:
            self._authz_cache.clear()
        return allowed

    async def authz_write(
        self, *, subject: str, relation: str, object: str, org_id: str | None = None
    ) -> None:
        self._authz_cache.pop((subject, relation, object), None)
        await self._call(
            "POST",
            "/authz/relations",
            idempotent=True,
            json={"subject": subject, "relation": relation, "object": object},
            org_id=org_id,
        )

    async def authz_delete(
        self, *, subject: str, relation: str, object: str, org_id: str | None = None
    ) -> None:
        self._authz_cache.pop((subject, relation, object), None)
        await self._call(
            "DELETE",
            "/authz/relations",
            json={"subject": subject, "relation": relation, "object": object},
            org_id=org_id,
        )

    async def get_user(self, user_id: str, org_id: str | None = None) -> PlatformUser:
        return PlatformUser.model_validate(
            await self._call("GET", f"/users/{seg(user_id.removeprefix('user:'))}", org_id=org_id)
        )

    async def org_profile(self, org_id: str) -> dict[str, Any]:
        body: dict[str, Any] = await self._call("GET", f"/orgs/{seg(org_id)}", org_id=org_id)
        return {"name": body.get("name", ""), "verified": bool(body.get("company_verified"))}

    async def org_members(self, org_id: str) -> list[OrgMember]:
        body = await self._call("GET", f"/orgs/{seg(org_id)}/members", org_id=org_id)
        return [OrgMember.model_validate(m) for m in body["items"]]

    async def send_otp(
        self, *, destination: str, purpose: str, binding: str, org_id: str | None = None
    ) -> OtpChallenge:
        """A code to a phone number, or (``user:<id>``, a staff step-up) to that person's verified
        phone in Resana, else their verified e-mail."""
        locale = "fa"
        if destination.startswith("user:"):
            person = await self.get_user(destination, org_id)
            locale = person.locale
            if person.phone and person.phone_verified:
                destination = person.phone
            elif person.email and person.email_verified:
                destination = person.email
            else:
                raise Problem(422, "undeliverable", "No verified phone or e-mail to send to")
        body = await self._call(
            "POST",
            "/otp",
            json={
                "destination": destination,
                "purpose": purpose,
                "binding": binding,
                "locale": locale,
            },
        )
        return OtpChallenge.model_validate(body)

    async def verify_otp(self, *, otp_id: str, code: str) -> str | None:
        body = await self._call(
            "POST", f"/otp/{seg(otp_id)}/verify", idempotent=True, json={"code": code}
        )
        return body.get("step_up_token") if body and body.get("verified") else None

    async def notify(self, notification: Notification) -> str:
        headers = (
            {"Idempotency-Key": notification.idempotency_key}
            if notification.idempotency_key
            else {}
        )
        body = await self._call(
            "POST",
            "/notifications",
            idempotent=bool(notification.idempotency_key),
            headers=headers,
            json=notification.model_dump(mode="json", exclude={"idempotency_key"})
            | _topic(notification),
            org_id=notification.org_id,
        )
        # Core answers with the first delivery's id (null when every channel was skipped)
        return str(body.get("id") or "")

    async def create_upload(
        self, *, filename: str, content_type: str, size: int, purpose: str, org_id: str | None
    ) -> Upload:
        body = await self._call(
            "POST",
            "/files",
            json={
                "name": filename,
                "content_type": content_type,
                "size": size,
                "purpose": purpose,
                "org_id": org_id,
            },
            org_id=org_id,
        )
        return Upload.model_validate(body)

    async def store_file(
        self, *, filename: str, content_type: str, data: bytes, purpose: str, org_id: str | None
    ) -> str:
        """Upload bytes this service produced (DSR exports, data exports) to Core ``files``."""
        upload = await self.create_upload(
            filename=filename,
            content_type=content_type,
            size=len(data),
            purpose=purpose,
            org_id=org_id,
        )
        try:
            response = await self._http.put(
                upload.upload_url, content=data, headers={"Content-Type": content_type}
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise Problem(503, "upstream-unavailable", "Resana Core is unavailable") from exc
        return upload.file_id

    async def file_url(
        self, file_id: str, *, ttl_seconds: int = 60, org_id: str | None = None
    ) -> str:
        body = await self._call(
            "GET", f"/files/{seg(file_id)}/url", params={"ttl": ttl_seconds}, org_id=org_id
        )
        return str(body["url"])

    async def delete_file(self, file_id: str, *, org_id: str | None = None) -> None:
        await self._call("DELETE", f"/files/{seg(file_id)}", org_id=org_id)

    async def parse_document(
        self, *, file_id: str, kind: str, retain: bool = True, org_id: str | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = await self._call(
            "POST",
            "/documents/parse",
            idempotent=True,
            json={"file_id": file_id, "kind": kind, "retain": retain},
            org_id=org_id,
        )
        return body

    async def render_document(
        self,
        *,
        template: str,
        data: dict[str, Any],
        fmt: str = "pdf",
        org_id: str | None = None,
    ) -> str:
        """``template`` is one of the ``documents`` in ``deploy/resana/product.yaml``."""
        body = await self._call(
            "POST",
            "/documents/render",
            json={"template": template, "data": data, "format": fmt},
            org_id=org_id,
            timeout=self._settings.platform_render_timeout_seconds,
        )
        return str(body["file_id"])

    async def create_grant(
        self,
        *,
        subject: str,
        audience: str,
        purpose: str,
        data: list[str],
        org_id: str | None = None,
        contact: str | None = None,
    ) -> str:
        """A consent record in Core. A Resana user is ``subject="user:<id>"``; for a person
        without an account ``subject`` is Fori's own reference (``hire:fori:<application>``,
        Core's ``subject_ref``) and ``contact`` the verified number (Core keeps only its hash)."""
        grant: dict[str, Any] = {
            "subject": subject,
            "audience": audience,
            "purpose": purpose,
            "data": data,
        }
        if contact:
            grant["contact"] = contact
        body = await self._call("POST", "/grants", json=grant, org_id=org_id)
        return str(body["id"])

    async def revoke_grant(self, grant_id: str) -> None:
        await self._call("DELETE", f"/grants/{seg(grant_id)}")

    async def message(self, *, message_id: str, org_id: str | None = None) -> dict[str, Any]:
        """An inbound reply's words (``text``): Core's reply events carry references only."""
        return dict(await self._call("GET", f"/messages/{seg(message_id)}", org_id=org_id))

    async def put_hire(self, *, ref_id: str, org_id: str, record: dict[str, Any]) -> None:
        """Core's sealed hire record that an onboarding product (Pazira) reads under the
        person's grant: ``PUT /hires/{ref_id}``, ``ref_id`` = the Fori application."""
        await self._call("PUT", f"/hires/{seg(ref_id)}", json=record, org_id=org_id)

    async def product_token(self, *, product: str, scope: str) -> str:
        """A short client-credentials token for another product's API: Core issues it with
        ``aud`` = that product and ``azp`` = Fori's client, only for scopes the product's manifest
        accepts from Fori (``accepts_from``), so a call to Kadr never carries Fori's own token."""
        token_url = self._settings.platform_token_url
        if token_url is None:
            raise Problem(503, "upstream-unavailable", "Resana Core is unavailable")
        try:
            response = await self._http.post(
                str(token_url),
                data={"grant_type": "client_credentials", "scope": scope, "audience": product},
                auth=(
                    self._settings.platform_client_id,
                    self._settings.platform_client_secret.get_secret_value(),
                ),
            )
            response.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise _problem_of(exc, _upstream_problem(exc)) from exc
        return str(response.json()["access_token"])

    async def report_dsr_result(
        self,
        *,
        dsr_id: str,
        status: str,
        export_file_id: str | None = None,
        summary: dict[str, Any] | None = None,
    ) -> None:
        """Fori's answer to a data request: an export file, or what it erased as counts (never
        personal data)."""
        await self._call(
            "POST",
            f"/dsr/{seg(dsr_id)}/result",
            idempotent=True,
            json={"status": status, "export_file_id": export_file_id, "summary": summary or {}},
        )

    async def entitlements(self, org_id: str) -> Entitlements:
        return Entitlements.model_validate(
            await self._call("GET", "/entitlements", params={"org_id": org_id}, org_id=org_id)
        )

    async def report_usage(
        self, *, org_id: str, metric: str, quantity: int, idempotency_key: str
    ) -> None:
        await self._call(
            "POST",
            "/usage",
            idempotent=True,
            headers={"Idempotency-Key": idempotency_key},
            json={"unit": metric, "quantity": quantity},
            org_id=org_id,
        )

    async def send_message(
        self,
        *,
        channel: str,
        chat_id: str,
        text: str,
        buttons: list[list[dict[str, str]]] | None = None,
        org_id: str | None = None,
    ) -> str:
        body = await self._call(
            "POST",
            "/messages",
            json={
                "channel": channel,
                "chat_id": chat_id,
                "text": text,
                "buttons": buttons or [],
                "org_id": org_id,
            },
            org_id=org_id,
        )
        return str(body["id"])

    async def transcribe_audio(self, *, file_id: str, language: str = "fa") -> str | None:
        try:
            body = await self._call(
                "POST",
                "/ai/audio/transcriptions",
                json={"file_id": file_id, "language": language, "features": ["text"]},
            )
        except Problem:
            return None  # ai unavailable or budget exceeded: the caller falls back (spec §7)
        return str(body["text"]) if body and body.get("text") else None

    async def _ensure_ad_prompt(self) -> None:
        # Core deduplicates registrations by content across workers and restarts.
        async with self._prompt_lock:
            if not self._polish_registered:
                await self._call("PUT", f"/ai/prompts/{AD_POLISH_ID}", json=AD_POLISH)
                self._polish_registered = True

    async def polish_text(
        self, *, prompt: str, text: str, fields: dict[str, Any], org_id: str | None = None
    ) -> str | None:
        if prompt != AD_POLISH_ID:
            return None
        try:
            await self._ensure_ad_prompt()
            body = await self._call(
                "POST",
                "/ai/completions",
                org_id=org_id,
                json={
                    "prompt": prompt,
                    "input": {"text": text, "fields": fields},
                    "timeout_seconds": self._settings.platform_ai_timeout_seconds - 5,
                },
                timeout=self._settings.platform_ai_timeout_seconds,
            )
        except Problem:
            return None
        output = body.get("output") if isinstance(body, dict) else None
        return output if isinstance(output, str) and output.strip() else None

    async def connections(self, org_id: str) -> list[dict[str, Any]]:
        body = await self._call("GET", "/connections", params={"org_id": org_id}, org_id=org_id)
        return list(body["items"])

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
    ) -> dict[str, Any]:
        """``POST /policies/check``: ``allow`` (also once after a person approved the call in
        Resana, e.g. through Core's MCP gateway), ``approval`` or ``deny``, with the reason.

        ``arguments`` are the tool's arguments as they arrived, before Fori's defaults: a yes
        counts only for the content the person approved, and with ``run_id`` only for that run."""
        return dict(
            await self._call(
                "POST",
                "/policies/check",
                # not retried: the check that sees a person's one-time yes uses it up
                idempotent=False,
                json={
                    "org_id": org_id,
                    "agent": agent,
                    "subject": subject,
                    "action": f"fori.{action}",
                    "tool": action,
                    "tool_class": tool_class,
                    "arguments": arguments,
                    "run_id": run_id,
                },
                org_id=org_id,
            )
        )

    async def upsert_job(self, *, org_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Mirror an opening on Resana's job board (``external_id`` = the opening id); Core
        answers with its job id, status and public URL and announces ``core.job.published``."""
        job: dict[str, Any] = await self._call(
            "POST", "/jobs", idempotent=True, json=body, org_id=org_id
        )
        return job

    async def set_job_status(self, *, org_id: str, job_id: str, status: str) -> None:
        await self._call(
            "PATCH", f"/jobs/{seg(job_id)}", idempotent=True, json={"status": status}, org_id=org_id
        )

    async def job_application(
        self, application_id: str, *, org_id: str, grant_id: str | None
    ) -> dict[str, Any]:
        """Someone applied on Resana's board with their profile; the grant they gave covers it."""
        found: dict[str, Any] = await self._call(
            "GET",
            f"/applications/{seg(application_id)}",
            params={"grant_id": grant_id} if grant_id else None,
            org_id=org_id,
        )
        return found

    async def connector_action(
        self,
        *,
        org_id: str,
        provider: str,
        action: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        """A connector action of Core (``/connectors/{provider}/{action}``): ``post``, ``update``,
        ``remove`` and ``status`` on a company's messenger channel. Core answers a repeated key
        with the first result, so a retry is safe. Core refusing the action (no connection, the bot
        was removed, the chat is gone) keeps Core's reason."""
        try:
            body: dict[str, Any] = await self._call(
                "POST",
                f"/connectors/{seg(provider)}/{seg(action)}",
                idempotent=True,
                json={"org_id": org_id, **payload},
                org_id=org_id,
                headers={"Idempotency-Key": idempotency_key},
            )
        except Problem as exc:
            refused = exc.__cause__
            if (
                exc.slug != "upstream-unavailable"
                or not isinstance(refused, httpx.HTTPStatusError)
                or refused.response.status_code in (503, 504)
            ):
                raise
            raise Problem(
                409,
                "integration-unavailable",
                "Integration not enabled",
                detail=_core_detail(refused.response),
            ) from refused
        return body

    async def webhooks(self, org_id: str) -> list[dict[str, Any]]:
        body = await self._call("GET", "/webhooks", params={"org_id": org_id}, org_id=org_id)
        return list(body["items"])

    async def create_webhook(self, *, org_id: str, url: str, events: list[str]) -> dict[str, Any]:
        body: dict[str, Any] = await self._call(
            "POST",
            "/webhooks",
            json={"org_id": org_id, "url": url, "events": events},
            org_id=org_id,
        )
        return body

    async def delete_webhook(self, *, org_id: str, webhook_id: str) -> None:
        await self._call(
            "DELETE", f"/webhooks/{seg(webhook_id)}", params={"org_id": org_id}, org_id=org_id
        )

    async def test_webhook(self, *, org_id: str, webhook_id: str) -> dict[str, Any]:
        body: dict[str, Any] = await self._call(
            "POST",
            f"/webhooks/{seg(webhook_id)}/test",
            json={"org_id": org_id},
            org_id=org_id,
        )
        return body

    async def aclose(self) -> None:
        await self._http.aclose()
