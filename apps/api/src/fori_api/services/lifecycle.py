"""Application status changes: the state machine, ``status_changed_at`` and public events.

Every status change goes through :func:`set_status`, which refuses illegal transitions (409
``invalid-transition``) and emits ``fori.application.status_changed`` for the public statuses
(spec §5 status mapping): ``interviewed`` only the first time, ``rejected`` only once the outcome
message was confirmed by a person.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain import statuses
from fori_api.models.candidates import Application
from fori_api.problems import invalid_transition
from fori_api.services.events import publish


async def set_status(session: AsyncSession, application: Application, target: str) -> bool:
    """Move the application to ``target``; returns False when it already was there."""
    current = application.status
    if current == target and target != "booked":
        return False
    if not statuses.allowed("application", current, target):
        raise invalid_transition(current, target)
    application.status = target
    application.status_changed_at = clock.now()
    public = statuses.PUBLIC_STATUS.get(target)
    if public == "interviewed":
        if application.interviewed_once:
            return True
        application.interviewed_once = True
    if public is not None and current != target:
        publish(
            session,
            "fori.application.status_changed",
            tenant_id=application.tenant_id,
            application_id=application.id,
            status=public,
            changed_at=application.status_changed_at,
            resana_application_id=application.resana_application_id,
        )
    return True
