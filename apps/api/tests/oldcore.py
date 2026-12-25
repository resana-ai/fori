"""What Core answers to Fori's channel calls, for the tests that need a channel or a board.

Everything else in the integration tests talks to a real Core (``realcore.py``). Resana Core v2
has no way to connect a company's Telegram or Bale bot without a bot token Telegram or Bale
checks, no partner boards, and none of the old Core's integrations hub and browser companion. A
test that needs one of them installs this stub on the app's platform client: only the channel
methods are replaced, everything else still reaches the real Core.

- ``connections`` and ``connector_action`` answer as Core v2 does (``GET /connections``,
  ``POST /connectors/{provider}/{action}``: a ``messenger_channel`` connection, ``post`` with an
  "apply" button, ``update`` that edits the post, partner boards that ``publish`` and ``close``).
- ``integration_call``, ``hub_connections`` and the ``companion_*`` methods answer as the old Core
  (``kadr_platform``) did; they are used only with ``FORI_LEGACY_CORE_INTEGRATIONS``.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_common.cloudevents import make_event

COMPANION_OPEN = ("queued", "claimed")
COMPANION_KINDS = frozenset(
    {"publish_job", "remove_job", "sync_applicants", "capture_profile", "send_message", "fill_form"}
)
COMPANION_SITES = frozenset(
    {
        "jobinja",
        "jobvision",
        "quera",
        "irantalent",
        "e-estekhdam",
        "karboom",
        "divar",
        "linkedin",
        "github",
        "telegram",
        "bale",
        "instagram",
    }
)
CHANNEL_METHODS = (
    "connections",
    "connector_action",
    "integration_call",
    "hub_connections",
    "companion_status",
    "companion_task",
    "companion_get",
    "companion_tasks",
    "companion_cancel",
    "delete_file",
)
# what an applicant must never be sent when Fori imports them
SENDING_METHODS = ("notify", "send_message")


class CoreStub:
    def __init__(self, *, channels: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.sent: list[str] = []  # notify / send_message calls that went on to the real Core
        # a company's Telegram, Bale or Eitaa channels, as Core v2 lists them
        self.channel_connections: list[dict[str, Any]] = (
            [
                {
                    "id": "con_demo_bale",
                    "provider": "bale",
                    "kind": "messenger_channel",
                    "status": "active",
                    "display_name": "کانال بله شرکت",
                }
            ]
            if channels
            else []
        )
        self.channel_posts: list[dict[str, Any]] = []
        self.connector_results: dict[str, dict[str, Any]] = {}  # Idempotency-Key → first answer
        self.boards: set[str] = set()  # partner boards with a signed agreement
        # the old Core's hub: provider → {action: result | Problem}; absent: not connected
        self.integrations: dict[str, dict[str, Any]] = {}
        # the old Core's browser companion: queued work, and how many browsers are online
        self.companion: dict[str, dict[str, Any]] = {}
        self.companion_online = 1
        self.companion_refuse: Problem | None = None

    def install(self, platform: Any, patch: Callable[[Any, str, Any], None]) -> CoreStub:
        """Put the channel methods on ``platform``; ``patch`` is ``monkeypatch.setattr``."""
        for name in CHANNEL_METHODS:
            patch(platform, name, getattr(self, name))
        for name in SENDING_METHODS:
            patch(platform, name, self._counted(name, getattr(platform, name)))
        return self

    def _counted(self, name: str, real: Callable[..., Any]) -> Callable[..., Any]:
        async def counted(*args: Any, **kwargs: Any) -> Any:
            self.sent.append(name)
            return await real(*args, **kwargs)

        return counted

    def _record(self, name: str, **kwargs: Any) -> None:
        self.calls.append((name, kwargs))

    async def delete_file(self, file_id: str, *, org_id: str | None = None) -> None:
        """Only recorded: a resume a board applicant carried is a file Core never saw."""
        self._record("delete_file", file_id=file_id)

    # --- Resana Core v2: the company's channels and partner boards -------------------------------

    async def connections(self, org_id: str) -> list[dict[str, Any]]:
        self._record("connections", org_id=org_id)
        return [
            *(dict(c) for c in self.channel_connections),
            *(
                {
                    "id": f"con_{board}",
                    "provider": board,
                    "kind": "board",
                    "status": "active",
                    "display_name": board,
                }
                for board in sorted(self.boards)
            ),
        ]

    async def connector_action(
        self,
        *,
        org_id: str,
        provider: str,
        action: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        self._record(
            "connector_action",
            provider=provider,
            action=action,
            payload=payload,
            idempotency_key=idempotency_key,
        )
        key = f"{org_id}:{provider}:{action}:{idempotency_key}"
        if key not in self.connector_results:
            self.connector_results[key] = self._connector(provider, action, payload)
        return dict(self.connector_results[key])

    def _connector(self, provider: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Core's ``/connectors/{provider}/{action}`` for a messenger channel or a partner board."""
        channels = [
            c
            for c in self.channel_connections
            if c["provider"] == provider and c["status"] == "active"
        ]
        if channels and action == "post":
            wanted = payload.get("connection_id")
            connection = next((c for c in channels if c["id"] == wanted), channels[0])
            post_id = new_id("post")
            self.channel_posts.append(
                {
                    "id": post_id,
                    "connection_id": connection["id"],
                    "text": str(payload.get("text") or ""),
                    "url": payload.get("url"),
                    "status": "published",
                }
            )
            return {
                "external_ref": post_id,
                "url": f"https://ble.ir/demo_jobs/{len(self.channel_posts)}",
                "status": "published",
            }
        if channels and action in ("update", "remove", "status"):
            post = next(
                (p for p in self.channel_posts if p["id"] == payload.get("external_ref")), None
            )
            if post is None:
                raise Problem(404, "not-found", "Not found")
            if action == "update":
                post["text"] = str(payload.get("text") or post["text"])
            elif action == "remove":
                post["status"] = "removed"
            return {"status": post["status"]}
        if provider not in self.boards:
            raise Problem(409, "integration-unavailable", "Integration not enabled")
        return {"id": new_id("ext"), "url": f"https://{provider}.example.test/ad/{new_id('ad')}"}

    # --- the old Core: integrations hub ----------------------------------------------------------

    async def integration_call(
        self,
        *,
        org_id: str,
        provider: str,
        action: str,
        arguments: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any] | None:
        self._record(
            "integration_call",
            org_id=org_id,
            provider=provider,
            action=action,
            arguments=arguments,
            idempotency_key=idempotency_key,
        )
        connected = self.integrations.get(provider)
        if connected is None:
            return None
        result = connected.get(action, {})
        if isinstance(result, Problem):
            raise result
        return dict(result)

    async def hub_connections(self, org_id: str) -> list[dict[str, Any]]:
        self._record("hub_connections", org_id=org_id)
        return [
            {"id": f"conn_{provider}", "provider": provider, "status": "active", "legacy": False}
            for provider in sorted(self.integrations)
        ]

    # --- the old Core: browser companion ---------------------------------------------------------

    async def companion_status(self, org_id: str) -> dict[str, Any] | None:
        self._record("companion_status", org_id=org_id)
        waiting = [
            t
            for t in self.companion.values()
            if t["org_id"] == org_id and t["status"] in COMPANION_OPEN
        ]
        return {
            "devices": self.companion_online,
            "online": self.companion_online,
            "open_tasks": len(waiting),
            "last_seen_at": None,
        }

    async def companion_task(self, *, org_id: str, task: dict[str, Any]) -> dict[str, Any]:
        self._record("companion_task", org_id=org_id, task=task)
        if self.companion_refuse is not None:
            raise self.companion_refuse
        if task.get("kind") not in COMPANION_KINDS or task.get("provider") not in COMPANION_SITES:
            raise Problem(422, "validation-error", "The browser companion did not take the task")
        key = task.get("idempotency_key")
        for existing in self.companion.values():
            if key and existing["org_id"] == org_id and existing["idempotency_key"] == key:
                return self._companion_view(existing)
        row = {
            "id": new_id("ctk"),
            "org_id": org_id,
            "product": "fori",
            "provider": task["provider"],
            "kind": task["kind"],
            "ref": task.get("ref"),
            "title": task.get("title", ""),
            "payload": dict(task.get("payload") or {}),
            "idempotency_key": key,
            "status": "queued",
            "result": {},
            "error": None,
            "error_code": None,
            "attempts": 0,
            "progress": None,
            "attention": None,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self.companion[row["id"]] = row
        return self._companion_view(row)

    def _companion_view(self, row: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
        shown = {k: v for k, v in row.items() if k not in ("payload", "result", "org_id")}
        if full:
            shown["payload"], shown["result"] = row["payload"], row["result"]
        return shown

    async def companion_get(self, *, org_id: str, task_id: str) -> dict[str, Any] | None:
        self._record("companion_get", org_id=org_id, task_id=task_id)
        row = self.companion.get(task_id)
        if row is None or row["org_id"] != org_id:
            return None
        return self._companion_view(row, full=True)

    async def companion_tasks(
        self, *, org_id: str, ref: str | None = None, open_only: bool = False
    ) -> list[dict[str, Any]]:
        self._record("companion_tasks", org_id=org_id, ref=ref, open_only=open_only)
        rows = [
            t
            for t in self.companion.values()
            if t["org_id"] == org_id
            and (ref is None or t["ref"] == ref)
            and (not open_only or t["status"] in COMPANION_OPEN)
        ]
        return [self._companion_view(t) for t in reversed(rows)]

    async def companion_cancel(self, *, org_id: str, task_id: str) -> None:
        self._record("companion_cancel", org_id=org_id, task_id=task_id)
        row = self.companion.get(task_id)
        if row is not None and row["org_id"] == org_id and row["status"] in COMPANION_OPEN:
            row["status"] = "cancelled"

    def companion_finish(
        self,
        task_id: str,
        *,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        error_code: str | None = None,
    ) -> dict[str, Any]:
        """What the paired browser reports for a task; answers the event Core then publishes."""
        row = self.companion[task_id]
        row["status"] = "failed" if error else "done"
        row["result"], row["error"], row["error_code"] = dict(result or {}), error, error_code
        event = make_event(
            type=f"core.companion.task_{'failed' if error else 'done'}",
            source="resana/core",
            subject=row["id"],
            tenant_id=row["org_id"],
            data={
                "task_id": row["id"],
                "product": row["product"],
                "provider": row["provider"],
                "kind": row["kind"],
                "ref": row["ref"],
                "status": row["status"],
                "error_code": error_code,
            },
        )
        return dict(event)
