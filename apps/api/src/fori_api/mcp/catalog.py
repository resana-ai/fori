"""Every action of the console that has no tool of its own in ``tools``.

Only scopes Resana's agents already hold (``agent: true`` in the manifest). An action whose route
needs another one (branches, decisions) is ``critical``: it runs with the approver's own token.
"""

from fori_api.mcp.page_actions import Action, catalogue

PROFILE = "fori.profile:read"
BRANCHES = "fori.branches:read"
REQ_R, REQ_W = "fori.requisitions:read", "fori.requisitions:write"
OPENINGS, PUBLISH = "fori.openings:read", "fori.publications:write"
SLOTS_R, SLOTS_W = "fori.slots:read", "fori.slots:write"
APPS_R, APPS_W = "fori.applications:read", "fori.applications:write"
OFFERS, REPORTS = "fori.offers:write", "fori.reports:read"

READS = (
    Action(
        "get_requisition_part",
        {
            "requisition": "GET /requisitions/{requisition_id}",
            "rules": "GET /requisitions/{requisition_id}/rules",
            "rule_versions": "GET /requisitions/{requisition_id}/rules/versions",
            "allocations": "GET /requisitions/{requisition_id}/allocations",
            "policy_reviews": "GET /requisitions/{requisition_id}/policy-reviews",
        },
        "read",
        REQ_R,
        "Read one part of a hiring requisition: its facts, the screening rules, "
        "earlier rules, headcount per branch, or legal reviews.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "get_opening_part",
        {
            "opening": "GET /openings/{opening_id}",
            "publications": "GET /openings/{opening_id}/publications",
            "browser_tasks": "GET /openings/{opening_id}/companion",
        },
        "read",
        OPENINGS,
        "Read one part of a branch's opening: its facts, where the ad is published,"
        " or what the paired browser is doing.",
    ),
    Action(
        "get_branch_part",
        {
            "branch": "GET /branches/{branch_id}",
            "shift_templates": "GET /branches/{branch_id}/shift-templates",
            "interview_hours": "GET /branches/{branch_id}/capacity-templates",
            "closures": "GET /branches/{branch_id}/closures",
        },
        "read",
        BRANCHES,
        "Read one part of a branch: its profile and managers, shifts, weekly "
        "interview hours, or closed days.",
        page="/branches/{branch_id}",
    ),
    Action(
        "list_company_records",
        {
            "regions": "GET /regions",
            "holidays": "GET /calendar/holidays",
            "role_templates": "GET /role-templates",
            "offer_templates": "GET /offer-templates",
            "channels": "GET /channels",
            "my_preferences": "GET /me/preferences",
        },
        "read",
        PROFILE,
        "List the company's regions, holidays, role templates, offer templates or "
        "ad channels, or read this person's own preferences.",
        choice="kind",
    ),
    Action(
        "get_report",
        {
            "no_show": "GET /reports/no-show",
            "cost_per_hire": "GET /reports/cost-per-hire",
            "rules_impact": "GET /reports/rules-impact",
            "fairness": "GET /reports/fairness",
        },
        "read",
        REPORTS,
        "Read a report: people who did not come, cost per hire, what each screening"
        " rule changed, or fairness.",
        page="/reports",
        choice="report",
    ),
    Action(
        "get_application_timeline",
        "GET /applications/{application_id}/timeline",
        "read",
        APPS_R,
        "Read what happened with one application, step by step.",
        page="/applications/{application_id}",
    ),
    Action(
        "list_document_requests",
        "GET /document-requests",
        "read",
        APPS_R,
        "List requests for documents with what is still missing or waits for a check.",
        query=("branch_id", "status"),
    ),
    Action(
        "list_conversations",
        "GET /inbox",
        "read",
        APPS_R,
        "List questions in the caller's branches. Status can be open (default), overdue, "
        "answered, escalated, closed or all. Search by branch name, code or location using q. "
        "Keep the filters and pass next_cursor as cursor for older conversations. "
        "Use rows_from instead of cursor only to start at a numbered row.",
        page="/inbox",
        query=("status", "branch_id", "q", "limit"),
    ),
    Action(
        "get_conversation",
        "GET /inbox/{thread_id}",
        "read",
        APPS_R,
        "Read one conversation with an applicant, without their name or number.",
        page="/inbox/{thread_id}",
    ),
    Action(
        "list_tasks",
        "GET /tasks",
        "read",
        APPS_R,
        "List this person's tasks in Fori with due times.",
        page="/tasks",
        query=("status",),
    ),
    Action(
        "list_bookings",
        "GET /bookings",
        "read",
        SLOTS_R,
        "List a day's interview bookings: who confirmed, came or needs a call; "
        "application ids, no names.",
        page="/today",
        query=("branch_id", "day", "status"),
    ),
    Action(
        "get_attendance",
        "GET /slots/{slot_id}/attendance",
        "read",
        SLOTS_R,
        "Read the attendance of one interview slot: who confirmed, came or did not come; ids only.",
        page="/today/{slot_id}",
    ),
    Action(
        "list_waitlist",
        "GET /waitlist",
        "read",
        SLOTS_R,
        "List who waits for a free interview seat at a branch; ids only.",
        query=("branch_id", "kind"),
    ),
    Action(
        "list_pending_outcomes",
        "GET /outcomes/pending",
        "read",
        APPS_R,
        "List applications whose interview is over and whose result is not recorded.",
        page="/applications",
    ),
    Action(
        "list_review_requests",
        "GET /review-requests",
        "read",
        APPS_R,
        "List applicants who asked a person to look at a rejection again.",
        page="/applications",
        query=("status",),
    ),
    Action(
        "get_offer",
        "GET /offers/{offer_id}",
        "read",
        OFFERS,
        "Read one job offer: pay, shift, start date, state and deadline.",
        page="/offers",
    ),
    Action(
        "get_offer_batch",
        "GET /offer-batches/{batch_id}",
        "read",
        OFFERS,
        "Read a reviewed list of draft offers before it is sent.",
        page="/offers",
    ),
    Action(
        "list_saved_views",
        "GET /saved-views",
        "read",
        REPORTS,
        "List this person's saved filters for a page.",
        query=("resource",),
    ),
    Action(
        "preview_ad",
        "POST /requisitions/{requisition_id}/ad-preview",
        "read",
        REQ_R,
        "Show the ad text of a requisition for each channel, optionally polished. "
        "Nothing is published.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "check_ad_wording",
        "POST /requisitions/{requisition_id}/lint",
        "read",
        REQ_W,
        "Check a title, description or rules for unlawful or unfair wording, with an alternative.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "preview_rules",
        "POST /requisitions/{requisition_id}/rules/preview",
        "read",
        REQ_W,
        "Show how many applicants new screening rules would let through. Nothing changes.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "list_kadr_jobs",
        "GET /applications/{application_id}/kadr-jobs",
        "read",
        APPS_R,
        "List the Kadr jobs an application could move to, before propose_kadr_transfer.",
        page="/applications/{application_id}",
    ),
    Action(
        "search_kadr_jobs",
        "GET /applications/{application_id}/kadr-job-search",
        "read",
        APPS_R,
        "Search non-confidential Kadr destinations by title before proposing a transfer. "
        "Keep q and limit unchanged while paging with next_cursor. Nothing is sent.",
        query=("q", "limit", "cursor"),
        page="/applications/{application_id}",
    ),
    Action(
        "get_posting_pack",
        "GET /publications/{publication_id}/guided-pack",
        "read",
        PUBLISH,
        "Read the ready text and checklist for posting an ad on a board by hand.",
    ),
)
WRITES = (
    Action(
        "save_role_template",
        {
            "create": "POST /role-templates",
            "update": "PATCH /role-templates/{template_id}",
        },
        "write",
        REQ_W,
        "Create or change a role template: title, shifts, documents and rules in values.",
        choice="do",
    ),
    Action(
        "save_offer_template",
        {
            "create": "POST /offer-templates",
            "update": "PATCH /offer-templates/{template_id}",
        },
        "write",
        OFFERS,
        "Create or change an offer template: name, contract type, response hours "
        "and text in values.",
        page="/offers",
        choice="do",
    ),
    Action(
        "duplicate_requisition",
        "POST /requisitions/{requisition_id}/duplicate",
        "write",
        REQ_W,
        "Copy a requisition into a new draft.",
        page="/requisitions",
        undo="Close the draft; nothing was published.",
    ),
    Action(
        "add_application_note",
        "POST /applications/{application_id}/notes",
        "write",
        APPS_W,
        "Add a note on an application for the company's own people. The applicant never sees it.",
        page="/applications/{application_id}",
    ),
    Action(
        "complete_task",
        "POST /tasks/{task_id}/complete",
        "write",
        APPS_R,
        "Mark one of this person's tasks as done, with a note.",
        page="/tasks",
    ),
    Action(
        "snooze_task",
        "POST /tasks/{task_id}/snooze",
        "write",
        APPS_R,
        "Put one of this person's tasks off for later.",
        page="/tasks",
    ),
    Action(
        "draft_offer",
        "POST /applications/{application_id}/offers",
        "write",
        OFFERS,
        "Draft a job offer for one application from a template: pay in toman, shift, "
        "start date and hours to answer. Nothing is sent; send_offer sends it.",
        page="/applications/{application_id}",
        undo="Withdraw the draft with withdraw_offer.",
    ),
    Action(
        "update_offer_draft",
        "PATCH /offers/{offer_id}",
        "write",
        OFFERS,
        "Change a draft offer's pay in toman, shift, start date, hours to answer or contract type.",
        page="/offers",
    ),
    Action(
        "discard_offer_batch",
        "POST /offer-batches/{batch_id}/discard",
        "write",
        OFFERS,
        "Put a reviewed list of draft offers back; nothing was sent.",
        page="/offers",
    ),
    Action(
        "start_replacement",
        "POST /replacements",
        "write",
        OFFERS,
        "Start looking for a replacement for an empty place in an opening.",
        page="/replacements",
    ),
    Action(
        "change_replacement",
        {
            "close": "POST /replacements/{replacement_id}/close",
            "reopen": "POST /replacements/{replacement_id}/reopen",
            "draft_offer": "POST /replacements/{replacement_id}/offer",
        },
        "write",
        OFFERS,
        "Close or reopen a search for a replacement, or draft the offer for the "
        "person who said yes, with values.pay as in draft_offer (min_toman, max_toman).",
        page="/replacements/{replacement_id}",
        choice="do",
    ),
    Action(
        "create_slot",
        "POST /slots",
        "write",
        SLOTS_W,
        "Open one interview or trial slot at a branch with a time and number of seats.",
        page="/today",
        undo="Close the slot with update_slot.",
    ),
    Action(
        "generate_slots",
        "POST /slots/generate",
        "write",
        SLOTS_W,
        "Open interview slots from the branches' weekly hours for the coming days; "
        "dry_run only counts them.",
        page="/today",
    ),
    Action(
        "record_attendance",
        {
            "check_in": "POST /bookings/{booking_id}/check-in",
            "undo_check_in": "POST /bookings/{booking_id}/undo-check-in",
        },
        "write",
        SLOTS_W,
        "Record that a booked person arrived, or take that back. values.method says"
        " how the person was checked.",
        page="/today",
        choice="do",
    ),
    Action(
        "close_conversation",
        "POST /inbox/{thread_id}/close",
        "write",
        APPS_W,
        "Close an applicant's conversation that needs no more answers.",
        page="/inbox",
    ),
    Action(
        "update_publication",
        "PATCH /publications/{publication_id}",
        "write",
        PUBLISH,
        "Record what an ad cost on a channel, or its address there.",
    ),
    Action(
        "mark_publication",
        {
            "posted": "POST /publications/{publication_id}/mark-posted",
            "removed": "POST /publications/{publication_id}/mark-removed",
        },
        "write",
        PUBLISH,
        "Record that a person posted an ad on a board by hand "
        "(values.external_url), or took it down.",
        choice="state",
    ),
    Action(
        "read_board_applicants",
        "POST /publications/{publication_id}/sync",
        "write",
        PUBLISH,
        "Ask the paired browser to read a job board ad's new applicants now.",
    ),
    Action(
        "save_view",
        "POST /saved-views",
        "write",
        REPORTS,
        "Save a page's filters under a name.",
    ),
    Action(
        "set_my_preferences",
        "PUT /me/preferences",
        "write",
        PROFILE,
        "Update only the named notification topics. Keep other topics and the default branch "
        "unchanged unless specified. Pass notifications as an object keyed by topic "
        "(inbox, walk_in, morning_digest or call_applicant), each with an array of channels "
        '(in_app, push, email or sms). For example, {"inbox": ["push"]} sets push for inbox.',
    ),
)
OUTWARD = (
    Action(
        "update_requisition",
        "PATCH /requisitions/{requisition_id}",
        "outward",
        REQ_W,
        "Change a requisition: title, description, pay in toman, shifts, documents, "
        "deadline or channels. An open one changes its live ad.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "set_rules",
        "PUT /requisitions/{requisition_id}/rules",
        "outward",
        REQ_W,
        "Replace a requisition's screening rules; applicants are checked with the "
        "new ones. Use preview_rules first.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "set_allocations",
        "PUT /requisitions/{requisition_id}/allocations",
        "outward",
        REQ_W,
        "Change how many people each branch needs for a requisition, with a reason.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "change_requisition",
        {
            "pause": "POST /requisitions/{requisition_id}/pause",
            "resume": "POST /requisitions/{requisition_id}/resume",
            "close": "POST /requisitions/{requisition_id}/close",
        },
        "outward",
        PUBLISH,
        "Pause, resume or close a requisition in every branch.",
        page="/requisitions/{requisition_id}",
        choice="do",
    ),
    Action(
        "change_opening",
        {
            "close": "POST /openings/{opening_id}/close",
            "reopen": "POST /openings/{opening_id}/reopen",
        },
        "outward",
        PUBLISH,
        "Close or reopen one branch's opening.",
        choice="do",
    ),
    Action(
        "set_opening_headcount",
        "PATCH /openings/{opening_id}",
        "outward",
        PUBLISH,
        "Change how many people one branch's opening needs, or its status.",
    ),
    Action(
        "take_down_ad",
        "DELETE /publications/{publication_id}",
        "outward",
        PUBLISH,
        "Take an opening's ad down from one channel.",
    ),
    Action(
        "update_slot",
        "PATCH /slots/{slot_id}",
        "outward",
        SLOTS_W,
        "Change a slot's seats or hosts, or close it with a reason; the people "
        "booked in it are told.",
        page="/today/{slot_id}",
    ),
    Action(
        "move_booking",
        "POST /bookings/{booking_id}/move",
        "outward",
        SLOTS_W,
        "Move a booked person to another slot; they are told.",
        page="/today",
    ),
    Action(
        "cancel_booking",
        "POST /bookings/{booking_id}/cancel",
        "outward",
        SLOTS_W,
        "Cancel a person's interview booking with a reason; they are told.",
        page="/today",
    ),
    Action(
        "record_no_show",
        "POST /bookings/{booking_id}/no-show",
        "outward",
        SLOTS_W,
        "Record that a booked person did not come.",
        page="/today",
    ),
    Action(
        "remove_from_waitlist",
        "DELETE /waitlist/{entry_id}",
        "outward",
        SLOTS_W,
        "Take a person off a branch's waiting list, with a reason.",
        query=("reason",),
    ),
    Action(
        "send_apply_link",
        "POST /applications/send-link",
        "outward",
        APPS_W,
        "Text the apply link of an opening to a mobile number a person gave.",
    ),
    Action(
        "request_documents",
        "POST /applications/{application_id}/document-requests",
        "outward",
        APPS_W,
        "Ask an applicant for documents by a date.",
        page="/applications/{application_id}",
    ),
    Action(
        "change_document_request",
        {
            "remind": "POST /document-requests/{request_id}/remind",
            "cancel": "POST /document-requests/{request_id}/cancel",
        },
        "outward",
        APPS_W,
        "Remind an applicant about missing documents, or cancel the request.",
        choice="do",
    ),
    Action(
        "invite_to_book",
        "POST /applications/{application_id}/invite-to-book",
        "outward",
        APPS_W,
        "Invite an applicant to pick an interview time.",
        page="/applications/{application_id}",
    ),
    Action(
        "transfer_application",
        "POST /applications/{application_id}/transfer",
        "outward",
        APPS_W,
        "Move an application to another branch or requisition.",
        page="/applications/{application_id}",
    ),
    Action(
        "reply_to_applicant",
        "POST /inbox/{thread_id}/replies",
        "outward",
        APPS_W,
        "Answer an applicant's question in the inbox with a text or a ready template.",
        page="/inbox/{thread_id}",
    ),
    Action(
        "withdraw_offer",
        "POST /offers/{offer_id}/withdraw",
        "outward",
        OFFERS,
        "Withdraw a job offer; the person is told if it was sent.",
        page="/offers",
    ),
    Action(
        "extend_offer",
        "POST /offers/{offer_id}/extend",
        "outward",
        OFFERS,
        "Give a person more hours to answer a job offer.",
        page="/offers",
    ),
)
CRITICAL = (
    Action(
        "decide_application",
        "POST /applications/{application_id}/decisions",
        "critical",
        APPS_W,
        "Record a person's decision about an applicant, with a reason. State only "
        "what the person said.",
        page="/applications/{application_id}",
    ),
    Action(
        "undo_decision",
        "POST /decisions/{decision_id}/undo",
        "critical",
        APPS_W,
        "Take back a decision about an applicant while it can still be undone.",
        page="/applications",
    ),
    Action(
        "confirm_outcomes",
        "POST /outcomes/confirm",
        "critical",
        APPS_W,
        "Confirm the results of finished interviews for the named applications; "
        "expected_count must match.",
        page="/applications",
    ),
    Action(
        "update_many_applications",
        "POST /applications/bulk",
        "critical",
        APPS_W,
        "Do one thing for several applications at once: the action, their ids and "
        "expected_count must match.",
        page="/applications",
    ),
    Action(
        "review_document",
        "PATCH /document-requests/{request_id}/items/{item_id}",
        "critical",
        APPS_W,
        "Accept a document a person has looked at, or ask for it again with a reason.",
    ),
    Action(
        "resolve_review_request",
        "POST /review-requests/{review_id}/resolve",
        "critical",
        APPS_W,
        "Answer an applicant who asked a person to look at a rejection again.",
        page="/applications",
    ),
    Action(
        "ask_replacements",
        "POST /replacements/{replacement_id}/ask",
        "critical",
        OFFERS,
        "Ask the named people whether they want an empty place; expected_count must match.",
        page="/replacements/{replacement_id}",
    ),
    Action(
        "create_branch",
        "POST /branches",
        "critical",
        BRANCHES,
        "Add a branch: code, name, city, region and address.",
        page="/branches",
    ),
    Action(
        "update_branch",
        "PATCH /branches/{branch_id}",
        "critical",
        BRANCHES,
        "Change a branch's profile: code, name, city, region, address or phone.",
        page="/branches/{branch_id}",
    ),
    Action(
        "change_branch",
        {
            "archive": "POST /branches/{branch_id}/archive",
            "restore": "POST /branches/{branch_id}/restore",
        },
        "critical",
        BRANCHES,
        "Archive a branch that closed, or bring it back.",
        page="/branches/{branch_id}",
        choice="do",
    ),
    Action(
        "add_closure",
        "POST /branches/{branch_id}/closures",
        "critical",
        BRANCHES,
        "Close a branch for a day or some hours; interviews in that time are "
        "cancelled and people are told.",
        page="/branches/{branch_id}",
    ),
    Action(
        "set_branch_hours",
        {
            "shifts": "PUT /branches/{branch_id}/shift-templates",
            "interviews": "PUT /branches/{branch_id}/capacity-templates",
        },
        "critical",
        BRANCHES,
        "Replace a branch's shifts or weekly interview hours. Read them with "
        "get_branch_part and send the full list in values.items. The pay of a trial shift is "
        "trial_pay_toman there: 800 thousand toman is 800000.",
        page="/branches/{branch_id}",
        choice="kind",
    ),
    Action(
        "set_branch_staff",
        "PUT /branches/{branch_id}/staff",
        "critical",
        BRANCHES,
        "Set who manages a branch and who leads its shifts, by user id. The list "
        "replaces the earlier one.",
        page="/branches/{branch_id}",
    ),
    Action(
        "save_region",
        {
            "create": "POST /regions",
            "update": "PATCH /regions/{region_id}",
        },
        "critical",
        BRANCHES,
        "Create a region, or change its name, managers or status, in values.",
        page="/branches",
        choice="do",
    ),
    Action(
        "request_policy_review",
        "POST /requisitions/{requisition_id}/policy-reviews",
        "critical",
        REQ_W,
        "Ask for a legal review of a condition in an ad, with its legal basis.",
        page="/requisitions/{requisition_id}",
    ),
    Action(
        "delete_item",
        {
            "closure": "DELETE /branches/{branch_id}/closures/{closure_id}",
            "role_template": "DELETE /role-templates/{template_id}",
            "saved_view": "DELETE /saved-views/{view_id}",
        },
        "critical",
        PROFILE,
        "Delete a branch's closed day, a role template or a saved view for good.",
        choice="kind",
    ),
)

ACTIONS = {a.name: a for a in (*READS, *WRITES, *OUTWARD, *CRITICAL)}
catalogue(ACTIONS)
