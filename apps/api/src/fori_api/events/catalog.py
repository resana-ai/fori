"""JSON Schema of every event this product publishes (``contracts/events/``, attached to releases).

Each entry maps a CloudEvents ``type`` to the Pydantic model of its ``data``. Payloads carry ids,
statuses and times only — never a name, phone number, pay, answer or document (spec §9 "event
contents", README §7); consumers fetch details through the API with their own permissions.

    python -m fori_api.events.catalog contracts/events
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class EventData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChannelRef(EventData):
    channel: str
    mode: Literal["resana", "own_channel", "api", "companion", "guided_manual", "qr"]


class JobPublished(EventData):
    """A branch's opening went live in its channels (Core ``jobs`` mirrors it, Moaref lists it)."""

    opening_id: str
    requisition_id: str
    tenant_id: str
    branch_id: str
    channels: list[ChannelRef]
    published_at: datetime


class JobClosed(EventData):
    """A branch's opening closed: every channel closes and manual ads get a removal task."""

    opening_id: str
    requisition_id: str
    branch_id: str
    reason: Literal["filled", "paused", "closed", "expired"]
    filled_count: int
    closed_at: datetime


class Source(EventData):
    channel: str
    publication_id: str | None = None


class ApplicationReceived(EventData):
    """An application arrived; ``eligibility`` never says "rejected" (a rule is never a no)."""

    application_id: str
    requisition_id: str
    branch_ids: list[str]
    source: Source
    eligibility: Literal["eligible", "needs_review", "waitlisted"]
    resana_application_id: str | None = None
    referral_ref: str | None = None


class ApplicationStatusChanged(EventData):
    """Public status of an application (Core ``applications`` shows it to Resana applicants)."""

    application_id: str
    status: Literal["booked", "interviewed", "offered", "hired", "rejected", "withdrawn"]
    changed_at: datetime
    resana_application_id: str | None = None


class InterviewBooked(EventData):
    """A group interview or trial shift was booked (``fori-scheduler`` plans its reminders)."""

    booking_id: str
    application_id: str
    slot_id: str
    branch_id: str
    kind: Literal["group_interview", "trial_shift"]
    starts_at: datetime
    rebooked_from: str | None = None


class HireRef(EventData):
    """Where onboarding reads the hire: Core ``GET /products/fori/hires/{ref_id}`` under the
    applicant's grant (purpose ``pazira.onboarding``)."""

    product: Literal["fori"] = "fori"
    ref_id: str


class CandidateHired(EventData):
    """The applicant accepted an offer. Fori records the hire with Core (``PUT /hires/{ref_id}``)
    under the applicant's grant; Pazira opens an onboarding case from ``hire_ref``."""

    application_id: str
    applicant_id: str
    tenant_id: str
    hire_ref: HireRef
    opening_id: str
    branch_id: str
    offer_id: str
    source: str
    resana_user_id: str | None = None
    hired_at: datetime


class CandidateStarted(EventData):
    """Day-one outcome confirmed by the branch manager (North Star; payroll and attendance)."""

    application_id: str
    applicant_id: str
    tenant_id: str
    offer_id: str
    opening_id: str
    branch_id: str
    outcome: Literal["started", "no_start"]
    confirmed_at: datetime


class AgentActionDecided(EventData):
    """A person decided on an agent's ``outward``/``critical`` request, or nobody did in time.
    Core's agent runtime resumes the run named by ``run_id``."""

    action_id: str
    tenant_id: str
    tool: str
    authority: Literal["outward", "critical"]
    status: Literal["executed", "failed", "rejected", "expired"]
    agent: str | None = None
    run_id: str | None = None
    decided_at: datetime


class ScreeningQuestion(EventData):
    """One question of a voice screening: the id is the application answer it fills
    (``shift_coverage``, ``earliest_start``, ``document:<type>``, a custom question's key …)."""

    question_id: str
    text: str
    answer_type: Literal["yes_no", "choice", "number", "text"]
    choices: list[str] = []


class VoiceScreeningRequested(EventData):
    """A person approved a voice screening: Resana's realtime layer calls the applicant, asks the
    listed questions and answers with ``core.realtime.screening.completed`` (ref = screening_id).
    The phone number is not in the event; the realtime layer reads it under ``consent_grant_id``."""

    screening_id: str
    application_id: str
    tenant_id: str
    language: Literal["fa", "en"]
    questions: list[ScreeningQuestion]
    consent_grant_id: str | None = None
    requested_at: datetime


class ScreeningAnswer(EventData):
    question_id: str
    value: str | int | bool | None = None


class VoiceScreeningCompleted(EventData):
    """Consumed, defined by Fori for Resana's realtime layer: the outcome of a voice screening
    Fori asked for with ``fori.voice_screening.requested``. ``ref`` is the ``screening_id``;
    answers are normalised values, never audio; the transcript stays a Core file."""

    ref: str
    tenant_id: str
    status: Literal["completed", "failed", "unanswered"]
    answers: list[ScreeningAnswer] = []
    transcript_file_id: str | None = None
    completed_at: datetime


EVENTS: dict[str, type[EventData]] = {
    "fori.job.published": JobPublished,
    "fori.job.closed": JobClosed,
    "fori.application.received": ApplicationReceived,
    "fori.application.status_changed": ApplicationStatusChanged,
    "fori.interview.booked": InterviewBooked,
    "fori.candidate.hired": CandidateHired,
    "fori.candidate.started": CandidateStarted,
    "fori.agent_action.decided": AgentActionDecided,
    "fori.voice_screening.requested": VoiceScreeningRequested,
}


# Events Fori consumes whose contract Fori defines (the producer has not shipped them yet).
CONSUMED: dict[str, type[EventData]] = {
    "core.realtime.screening.completed": VoiceScreeningCompleted,
}


def schema_for(event_type: str, model: type[EventData]) -> dict[str, Any]:
    data = model.model_json_schema()
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://fori.resana.ai/events/{event_type}.json",
        "title": event_type,
        "description": (model.__doc__ or "").strip(),
        "type": "object",
        "required": ["specversion", "id", "source", "type", "time", "subject", "data"],
        "properties": {
            "specversion": {"const": "1.0"},
            "id": {"type": "string"},
            "source": {"type": "string", "format": "uri"},
            "type": {"const": event_type},
            "time": {"type": "string", "format": "date-time"},
            "subject": {"type": "string"},
            "tenantid": {"type": "string"},
            "datacontenttype": {"const": "application/json"},
            "data": data,
        },
    }


def _write(target: Path, events: dict[str, type[EventData]]) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for stale in target.glob("*.json"):
        if stale.stem not in events:
            stale.unlink()
    for event_type, model in sorted(events.items()):
        schema = json.dumps(schema_for(event_type, model), indent=2, ensure_ascii=False)
        (target / f"{event_type}.json").write_text(schema + "\n")


def main(out_dir: str = "contracts/events") -> None:
    _write(Path(out_dir), EVENTS)
    _write(Path(out_dir) / "consumed", CONSUMED)


if __name__ == "__main__":
    main(*sys.argv[1:])
