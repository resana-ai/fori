"""What runs when a person approves an agent's ``outward`` or ``critical`` request (ADR 0019).

Each executor repeats the tool's checks with the **approver's** access — the approver must be
allowed to do it themselves — and then does exactly what the REST endpoint does. A problem while
running (the slot filled, the offer was answered meanwhile) fails the action, not the approval.
"""

from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from fori_api.errors import Problem
from fori_api.mcp.tools import BookingRequest, ChannelPick, bookable, post_targets, publish_targets
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import Offer, OfferBatch
from fori_api.models.hiring import Requisition
from fori_api.services import (
    config,
    distribution,
    kadr,
    offers,
    requisitions,
    scheduling,
    voice,
)
from fori_api.services.agent_actions import Execution, executor
from fori_api.services.common import get
from fori_api.services.events import audit


@executor("publish_opening")
async def publish_opening(run: Execution) -> dict[str, Any]:
    args = run.arguments
    requisition = await get(run.session, Requisition, args["requisition_id"], lock=True)
    await publish_targets(run.session, run.who, requisition, args.get("branch_ids"))
    publications = await requisitions.open_requisition(
        run.session,
        run.platform,
        requisition,
        branch_ids=args.get("branch_ids"),
        channels=args.get("channels"),
    )
    return {
        "requisition_id": requisition.id,
        "status": requisition.status,
        "publications": [
            {
                "publication_id": p.id,
                "opening_id": p.opening_id,
                "channel": p.channel,
                "mode": p.mode,
                "status": p.status,
                "short_link": distribution.short_link(p.tracking_code),
            }
            for p in publications
        ],
    }


@executor("post_opening")
async def post_opening(run: Execution) -> dict[str, Any]:
    """The ad on the picked channels; one already live is left as it is."""
    args = run.arguments
    opening, requisition, branch, picked = await post_targets(
        run.session,
        run.who,
        args["opening_id"],
        [ChannelPick.model_validate(c) for c in args["channels"]],
        lock=True,
    )
    publications = await distribution.publish_opening(
        run.session,
        run.platform,
        opening=opening,
        requisition=requisition,
        branch=branch,
        channels=list(picked),
        modes={channel: mode for channel, mode in picked.items() if mode},
    )
    added = [c for c in picked if c not in requisition.channels]
    if added:
        requisition.channels = [*requisition.channels, *added]
    audit(
        run.session,
        run.who.principal,
        tenant_id=run.who.tenant_id,
        action="opening.channels_added",
        target=opening.id,
        details={"channels": list(picked)},
    )
    return {
        "opening_id": opening.id,
        "publications": [
            {
                "publication_id": p.id,
                "opening_id": p.opening_id,
                "channel": p.channel,
                "mode": p.mode,
                "status": p.status,
            }
            for p in publications
        ],
    }


@executor("book_interviews")
async def book_interviews(run: Execution) -> dict[str, Any]:
    """Each pair on its own: one full slot does not undo the others."""
    booked: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for raw in run.arguments["bookings"]:
        item = BookingRequest.model_validate(raw)
        try:
            async with run.session.begin_nested():
                slot = await bookable(run.session, run.who, item)
                application = await get(run.session, Application, item.application_id, lock=True)
                applicant = await get(run.session, Applicant, application.applicant_id)
                view = await scheduling.book_now(
                    run.session,
                    run.platform,
                    application=application,
                    applicant=applicant,
                    slot_id=slot.id,
                    settings=await config.effective(run.session, slot.branch_id),
                )
        except Problem as exc:
            if exc.status in (401, 403):
                raise
            skipped.append({**item.model_dump(), "reason": exc.slug})
        except SQLAlchemyError:
            skipped.append({**item.model_dump(), "reason": "conflict"})
        else:
            booked.append({**item.model_dump(), "booking_id": view["booking_id"]})
    return {"booked": booked, "skipped": skipped}


@executor("request_voice_screening")
async def request_voice_screening(run: Execution) -> dict[str, Any]:
    from fori_api.api.v1.applications import load

    args = run.arguments
    application = await load(run.session, run.who, args["application_id"], lock=True)
    branch_ids = list(application.branch_prefs)
    run.who.require("branch_manager", branch_ids[0] if branch_ids else None)
    requisition = await get(run.session, Requisition, application.requisition_id)
    screening = await voice.start(
        run.session,
        application=application,
        requisition=requisition,
        language=args.get("language", "fa"),
        requested_by=run.action.requested_by,
        action_id=run.action.id,
    )
    return {"screening_id": screening.id, "question_ids": screening.question_ids}


@executor("propose_kadr_transfer")
async def propose_kadr_transfer(run: Execution) -> dict[str, Any]:
    from fori_api.api.v1.applications import load

    run.who.require("recruiter")
    application = await load(run.session, run.who, run.arguments["application_id"], lock=True)
    return await kadr.transfer(
        run.session,
        run.platform,
        application,
        job_id=run.arguments.get("job_id"),
        key=run.action.id,
    )


@executor("send_offer")
async def send_offer(run: Execution) -> dict[str, Any]:
    """The reviewed batch, exactly; more than 20 needs the approver's one-time code
    (``step_up_otp_id`` and ``step_up_code`` in the approval)."""
    args = run.arguments
    batch = await get(run.session, OfferBatch, args["batch_id"], lock=True)
    if batch.status != "draft" or set(batch.offer_ids) != set(args["offer_ids"]):
        raise Problem(409, "list-changed", "The list changed since it was reviewed")
    return await offers.send(
        run.session,
        run.platform,
        run.who,
        offer_ids=list(args["offer_ids"]),
        channels=list(args["channels"]),
        expected_count=len(args["offer_ids"]),
        reviewed=run.extra.get("reviewed"),
        step_up_otp_id=run.extra.get("step_up_otp_id"),
        step_up_code=run.extra.get("step_up_code"),
        batch=batch,
    )


@executor("record_start")
async def record_start(run: Execution) -> dict[str, Any]:
    offer = await get(run.session, Offer, run.arguments["offer_id"], lock=True)
    run.who.require("branch_manager", offer.branch_id)
    await offers.confirm_start(
        run.session, offer, started=bool(run.arguments["started"]), who=run.who
    )
    return {"offer_id": offer.id, "start_status": offer.start_status}
