"""Organisation settings, message templates, personal preferences and customer webhooks."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from fori_api import clock
from fori_api.access import Access, access
from fori_api.concurrency import set_etag
from fori_api.deps import PlatformDep, TenantDB
from fori_api.domain.text import TEMPLATES, render, template_variables
from fori_api.errors import Problem, problem_responses
from fori_api.events.catalog import EVENTS
from fori_api.idempotency import IdempotentRoute
from fori_api.ids import new_id
from fori_api.models.org import UserPreference
from fori_api.platform.models import Notification, Recipient
from fori_api.schemas.common import LinkHost
from fori_api.services import billing, config, messaging
from fori_api.services.events import audit

router = APIRouter(tags=["settings"], route_class=IdempotentRoute)

Admin = Annotated[Access, Depends(access("fori.settings:write", "admin"))]
AdminRead = Annotated[Access, Depends(access("fori.settings:read", "admin"))]
Templates = Annotated[Access, Depends(access("fori.settings:write", "recruiter"))]
TemplatesRead = Annotated[Access, Depends(access("fori.settings:read", "recruiter"))]
Member = Annotated[Access, Depends(access("fori.profile:read", "viewer"))]
WebhookAdmin = Annotated[Access, Depends(access("fori.webhooks:write", "admin"))]
IfMatch = Annotated[str | None, Header(description="ETag of the copy you edited")]
ETAG_ERRORS = problem_responses(412, 428)


class TemplatesOut(BaseModel):
    bodies: dict[str, str]
    defaults: dict[str, str]
    version: int


type NotifyChannel = Literal["in_app", "push", "email", "sms"]


def _default_notifications() -> dict[str, list[NotifyChannel]]:
    return {
        "morning_digest": ["push", "in_app"],
        "walk_in": ["push", "in_app"],
        "inbox": ["push", "in_app"],
        "call_applicant": ["sms", "in_app"],
    }


class PreferencesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_branch_id: str | None = None
    notifications: dict[str, list[NotifyChannel]] = Field(default_factory=_default_notifications)


class WebhookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Core delivers the webhooks and decides which addresses it posts to (https to public hosts
    # unless CORE_WEBHOOK_ALLOW_PRIVATE); its 422 comes back as ours
    url: Annotated[str, Field(pattern=r"^https?://\S+$", max_length=500), LinkHost]
    events: list[str] = Field(min_length=1, max_length=len(EVENTS))


async def _group(session: Any, group: str, response: Response) -> Any:
    value, version = await config.read(session, group)
    set_etag(response, version)
    return value


async def _put(
    session: Any,
    who: Access,
    group: str,
    payload: BaseModel,
    if_match: str | None,
    response: Response,
) -> Any:
    value = config.validate_group(group, payload.model_dump())
    version = await config.write(
        session,
        tenant_id=who.tenant_id,
        group=group,
        value=value,
        if_match=if_match,
        user_id=who.user_id,
    )
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action=f"settings.{group}_changed",
        target=group,
    )
    set_etag(response, version)
    return value


@router.get("/settings/scheduling", summary="Holds, quiet hours, overbooking, horizon")
async def get_scheduling(
    session: TenantDB, who: AdminRead, response: Response
) -> config.SchedulingSettings:
    return await _group(session, "scheduling", response)  # type: ignore[no-any-return]


@router.put(
    "/settings/scheduling",
    summary="Holds, quiet hours, overbooking, horizon",
    responses=ETAG_ERRORS,
)
async def put_scheduling(
    body: config.SchedulingSettings,
    session: TenantDB,
    who: Admin,
    response: Response,
    if_match: IfMatch = None,
) -> config.SchedulingSettings:
    return await _put(session, who, "scheduling", body, if_match, response)  # type: ignore[no-any-return]


@router.get("/settings/offer-policy", summary="Who may send job offers")
async def get_offer_policy(
    session: TenantDB, who: AdminRead, response: Response
) -> config.OfferPolicy:
    return await _group(session, "offer_policy", response)  # type: ignore[no-any-return]


@router.put("/settings/offer-policy", summary="Who may send job offers", responses=ETAG_ERRORS)
async def put_offer_policy(
    body: config.OfferPolicy,
    session: TenantDB,
    who: Admin,
    response: Response,
    if_match: IfMatch = None,
) -> config.OfferPolicy:
    return await _put(session, who, "offer_policy", body, if_match, response)  # type: ignore[no-any-return]


@router.get("/settings/retention", summary="How long data is kept")
async def get_retention(
    session: TenantDB, who: AdminRead, response: Response
) -> config.RetentionSettings:
    return await _group(session, "retention", response)  # type: ignore[no-any-return]


@router.put("/settings/retention", summary="How long data is kept", responses=ETAG_ERRORS)
async def put_retention(
    body: config.RetentionSettings,
    session: TenantDB,
    who: Admin,
    response: Response,
    if_match: IfMatch = None,
) -> config.RetentionSettings:
    return await _put(session, who, "retention", body, if_match, response)  # type: ignore[no-any-return]


@router.get("/settings/apply", summary="Apply page look, sender name and bot channels")
async def get_apply(session: TenantDB, who: AdminRead, response: Response) -> config.ApplySettings:
    return await _group(session, "apply", response)  # type: ignore[no-any-return]


@router.put(
    "/settings/apply",
    summary="Apply page look, sender name and bot channels",
    responses=ETAG_ERRORS,
)
async def put_apply(
    body: config.ApplySettings,
    session: TenantDB,
    who: Admin,
    response: Response,
    if_match: IfMatch = None,
) -> config.ApplySettings:
    return await _put(session, who, "apply", body, if_match, response)  # type: ignore[no-any-return]


@router.get("/settings/templates", summary="Message templates (custom bodies and defaults)")
async def get_templates(session: TenantDB, who: TemplatesRead, response: Response) -> TemplatesOut:
    value, version = await config.read(session, "templates")
    set_etag(response, version)
    return TemplatesOut(
        bodies=getattr(value, "bodies", {}), defaults=dict(TEMPLATES), version=version
    )


@router.put(
    "/settings/templates",
    summary="Custom bodies: only allowed variables; anti-fraud line and links stay",
    responses=problem_responses(402, 412, 428),
)
async def put_templates(
    body: config.TemplateSettings,
    session: TenantDB,
    who: Templates,
    platform: PlatformDep,
    response: Response,
    if_match: IfMatch = None,
) -> TemplatesOut:
    if body.bodies:
        await billing.require_feature(platform, who.tenant_id, "custom_templates")
    value = await _put(session, who, "templates", body, if_match, response)
    _, version = await config.read(session, "templates")
    return TemplatesOut(bodies=value.bodies, defaults=dict(TEMPLATES), version=version)


@router.post(
    "/settings/templates/{kind}/test",
    summary="Send a test of the template to your own phone",
)
async def test_template(
    kind: str, session: TenantDB, who: Templates, platform: PlatformDep
) -> dict[str, Any]:
    if kind not in TEMPLATES:
        raise Problem(404, "not-found", "Unknown template")
    effective = await config.effective(session)
    body = effective.templates.get(kind) or TEMPLATES[kind]
    sample = {
        name: "۱۲:۰۰" if name in ("when", "due", "deadline", "start") else "نمونه"
        for name in template_variables(body)
    }
    sample["sender"] = await messaging.sender_name(session, platform, who.tenant_id)
    text = render(kind, sample, effective.templates.get(kind))
    await platform.notify(
        Notification(
            recipient=Recipient(user_id=who.user_id),
            template=f"fori.{kind}",
            data={"text": text, "test": True},
            channels=["sms"],
            org_id=who.tenant_id,
            respect_quiet_hours=False,
        )
    )
    return {"sent": True, "text": text}


@router.get(
    "/me/preferences", tags=["me"], summary="My notification preferences and default branch"
)
async def get_preferences(session: TenantDB, who: Member) -> PreferencesIn:
    row = await session.scalar(select(UserPreference).where(UserPreference.user_id == who.user_id))
    if row is None:
        managed = sorted(who.managed_branches | who.lead_branches)
        return PreferencesIn(default_branch_id=managed[0] if managed else None)
    return PreferencesIn(
        default_branch_id=row.default_branch_id,
        notifications=row.notifications or PreferencesIn().notifications,
    )


@router.put(
    "/me/preferences", tags=["me"], summary="My notification preferences and default branch"
)
async def put_preferences(
    body: PreferencesIn, session: TenantDB, who: Member, merge: bool = False
) -> PreferencesIn:
    """Replace preferences, or merge only explicitly supplied topics and branch with merge=true."""
    if merge and (
        not body.model_fields_set
        or ("notifications" in body.model_fields_set and not body.notifications)
    ):
        raise Problem(422, "validation-error", "Choose a branch or a notification topic")
    if (
        body.default_branch_id
        and not who.can("shift_lead", body.default_branch_id)
        and not who.is_hq
    ):
        raise Problem(403, "branch-scope-denied", "Outside your branches")
    if (
        merge
        and "notifications" in body.model_fields_set
        and set(body.notifications) - _default_notifications().keys()
    ):
        raise Problem(422, "validation-error", "Choose a supported notification topic")
    if merge:
        # Serialize the first concurrent changes, even when this person has no preference row.
        # A row-level lock also protects a later edit to a different topic.
        branches = sorted(who.managed_branches | who.lead_branches)
        await session.execute(
            insert(UserPreference)
            .values(
                id=new_id("upf"),
                tenant_id=who.tenant_id,
                user_id=who.user_id,
                default_branch_id=branches[0] if branches else None,
                notifications=_default_notifications(),
            )
            .on_conflict_do_nothing(constraint="uq_user_preferences")
        )
        current = (
            await session.scalars(
                select(UserPreference)
                .where(
                    UserPreference.tenant_id == who.tenant_id, UserPreference.user_id == who.user_id
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).one()
        if "default_branch_id" in body.model_fields_set:
            current.default_branch_id = body.default_branch_id
        if "notifications" in body.model_fields_set:
            current.notifications = {
                **(current.notifications or _default_notifications()),
                **body.notifications,
            }
        await session.flush()
        return PreferencesIn(
            default_branch_id=current.default_branch_id,
            notifications=current.notifications or _default_notifications(),
        )
    # one statement, so a save made while the previous one still commits updates that row
    saved = {"default_branch_id": body.default_branch_id, "notifications": body.notifications}
    await session.execute(
        insert(UserPreference)
        .values(id=new_id("upf"), tenant_id=who.tenant_id, user_id=who.user_id, **saved)
        .on_conflict_do_update(
            constraint="uq_user_preferences", set_={**saved, "updated_at": clock.now()}
        )
    )
    return body


@router.get(
    "/webhooks", tags=["webhooks"], summary="Customer webhook subscriptions (Core integrations)"
)
async def list_webhooks(who: WebhookAdmin, platform: PlatformDep) -> list[dict[str, Any]]:
    return await platform.webhooks(who.tenant_id)


@router.post(
    "/webhooks",
    tags=["webhooks"],
    status_code=201,
    summary="Subscribe to fori.* events",
    responses=problem_responses(402),
)
async def create_webhook(
    body: WebhookIn, session: TenantDB, who: WebhookAdmin, platform: PlatformDep
) -> dict[str, Any]:
    await billing.require_feature(platform, who.tenant_id, "webhooks")
    unknown = sorted(set(body.events) - set(EVENTS))
    if unknown:
        raise Problem(422, "validation-error", "Unknown events", events=unknown)
    hook = await platform.create_webhook(org_id=who.tenant_id, url=body.url, events=body.events)
    audit(
        session,
        who.principal,
        tenant_id=who.tenant_id,
        action="webhook.created",
        target=str(hook["id"]),
    )
    return hook


@router.delete("/webhooks/{webhook_id}", tags=["webhooks"], status_code=204, summary="Unsubscribe")
async def delete_webhook(
    webhook_id: str, session: TenantDB, who: WebhookAdmin, platform: PlatformDep
) -> Response:
    await platform.delete_webhook(org_id=who.tenant_id, webhook_id=webhook_id)
    audit(
        session, who.principal, tenant_id=who.tenant_id, action="webhook.deleted", target=webhook_id
    )
    return Response(status_code=204)


@router.post("/webhooks/{webhook_id}/test", tags=["webhooks"], summary="Send a signed test event")
async def test_webhook(webhook_id: str, who: WebhookAdmin, platform: PlatformDep) -> dict[str, Any]:
    return await platform.test_webhook(org_id=who.tenant_id, webhook_id=webhook_id)
