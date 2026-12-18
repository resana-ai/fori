"""Which of Core's notice topics each template belongs to.

A person chooses once in Core, by topic, what also reaches their e-mail, chats and phone
(``topic`` on ``POST /notifications``). A template without a topic stays in the bell and in the
channels it names.
"""

TOPICS = {
    "review_requested": "approval_requested",
    "review_escalated": "approval_requested",
    "inbox_message": "message",
    "inbox_escalated": "message",
    "abuse_reported": "deadline",
    "fairness_alert": "deadline",
    "morning_digest": "deadline",
    "weekly_report": "agent_run",
    "start_day": "candidate_step",
    "offer_accepted": "offer_decision",
    "offer_declined": "offer_decision",
    "offer_expired": "offer_decision",
    "replacement_taken": "candidate_step",
    "opening_suspended": "deadline",
    "opening_unsuspended": "deadline",
    "publication_failed": "deadline",
    "booking_cancelled_late": "interview_assigned",
    "post_guided_overdue": "deadline",
    "remove_guided_overdue": "deadline",
}


def topic_of(template: str | None) -> str | None:
    return TOPICS.get((template or "").rpartition(".")[2])
