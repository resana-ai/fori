"""State machines of applications, bookings and offers (spec §5 "status cycles").

Every transition the API makes goes through :func:`check`, so an illegal one is a 409
``invalid-transition`` instead of a silent bad state. Withdrawal is allowed from every non-final
application state.
"""

from typing import Literal

type ApplicationStatus = Literal[
    "submitted",
    "eligible",
    "not_eligible",
    "needs_review",
    "waitlisted",
    "booked",
    "interviewed",
    "trial",
    "on_hold",
    "offered",
    "hired",
    "rejected",
    "withdrawn",
]
type BookingStatus = Literal["held", "booked", "confirmed", "cancelled", "attended", "no_show"]
type OfferStatus = Literal["draft", "sent", "accepted", "declined", "expired", "withdrawn"]

APPLICATION: dict[str, set[str]] = {
    "submitted": {"eligible", "not_eligible", "needs_review"},
    # → rejected only through a human-confirmed outcome message (e.g. requisition closed)
    "eligible": {"booked", "waitlisted", "not_eligible", "needs_review", "rejected"},
    "not_eligible": {"eligible", "waitlisted", "rejected", "needs_review"},
    "needs_review": {"eligible", "not_eligible", "rejected"},
    "waitlisted": {"booked", "rejected", "eligible"},
    "booked": {"eligible", "interviewed", "booked", "rejected"},
    "interviewed": {"trial", "on_hold", "offered", "rejected", "booked"},
    "trial": {"offered", "rejected", "on_hold"},
    "on_hold": {"offered", "rejected", "trial"},
    "offered": {"hired", "on_hold"},
    "hired": set(),
    "rejected": set(),
    "withdrawn": set(),
}
FINAL_APPLICATION = {"hired", "rejected", "withdrawn"}

BOOKING: dict[str, set[str]] = {
    "held": {"booked", "cancelled"},
    "booked": {"confirmed", "cancelled", "attended", "no_show"},
    "confirmed": {"cancelled", "attended", "no_show"},
    "attended": {"booked"},  # undo a mistaken check-in within 2 h
    "no_show": {"attended"},  # manager fix within 48 h
    "cancelled": set(),
}
ACTIVE_BOOKING = {"held", "booked", "confirmed"}

OFFER: dict[str, set[str]] = {
    "draft": {"sent", "withdrawn"},
    "sent": {"accepted", "declined", "expired", "withdrawn"},
    "accepted": set(),
    "declined": set(),
    "expired": set(),
    "withdrawn": set(),
}
LIVE_OFFER = {"draft", "sent", "accepted"}

MACHINES = {"application": APPLICATION, "booking": BOOKING, "offer": OFFER}

# internal status → public status in fori.application.status_changed (None = no event)
PUBLIC_STATUS: dict[str, str | None] = {
    "booked": "booked",
    "interviewed": "interviewed",
    "trial": "interviewed",
    "on_hold": "interviewed",
    "offered": "offered",
    "hired": "hired",
    "rejected": "rejected",
    "withdrawn": "withdrawn",
}
# internal status → the eligibility reported in fori.application.received
RECEIVED_ELIGIBILITY: dict[str, str] = {
    "eligible": "eligible",
    "not_eligible": "needs_review",
    "needs_review": "needs_review",
    "waitlisted": "waitlisted",
}


class TransitionError(ValueError):
    def __init__(self, machine: str, current: str, target: str) -> None:
        super().__init__(f"{machine}: {current} → {target} is not allowed")
        self.machine, self.current, self.target = machine, current, target


def allowed(machine: str, current: str, target: str) -> bool:
    if machine == "application" and target == "withdrawn":
        return current not in FINAL_APPLICATION
    return target in MACHINES[machine].get(current, set())


def check(machine: str, current: str, target: str) -> None:
    if not allowed(machine, current, target):
        raise TransitionError(machine, current, target)
