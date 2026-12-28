# What an assistant can do in Fori

Written by `python scripts/agent_actions.py` from `apps/api/src/fori_api/mcp`. A test compares it with the API's routes, so a new action needs a tool or a reason.

Classes: `read` looks. `write` changes something inside the company. `outward` reaches another person or changes what is public, `critical` decides about a person or cannot be undone; both wait until Resana's policy or a person allows them.

Tools: 108.

## Tools

| Tool | Class | What it does |
| --- | --- | --- |
| `add_application_note` | write | Add a note on an application for the company's own people. |
| `add_closure` | critical | Close a branch for a day or some hours; interviews in that time are cancelled and people are told. |
| `ask_replacements` | critical | Ask the named people whether they want an empty place; expected_count must match. |
| `book_interviews` | outward | Book applicants into interview slots and message them (up to 50). |
| `cancel_booking` | outward | Cancel a person's interview booking with a reason; they are told. |
| `change_branch` | critical | Archive a branch that closed, or bring it back. |
| `change_document_request` | outward | Remind an applicant about missing documents, or cancel the request. |
| `change_opening` | outward | Close or reopen one branch's opening. |
| `change_replacement` | write | Close or reopen a search for a replacement, or draft the offer for the person who said yes, with values.pay as in draft_offer (min_toman, max_toman). |
| `change_requisition` | outward | Pause, resume or close a requisition in every branch. |
| `check_ad_wording` | read | Check a title, description or rules for unlawful or unfair wording, with an alternative. |
| `close_conversation` | write | Close an applicant's conversation that needs no more answers. |
| `complete_task` | write | Mark one of this person's tasks as done, with a note. |
| `confirm_outcomes` | critical | Confirm the results of finished interviews for the named applications; expected_count must match. |
| `create_branch` | critical | Add a branch: code, name, city, region and address. |
| `create_opening` | write | Create a draft multi-branch requisition (never published). |
| `create_slot` | write | Open one interview or trial slot at a branch with a time and number of seats. |
| `decide_application` | critical | Record a person's decision about an applicant, with a reason. |
| `delete_item` | critical | Delete a branch's closed day, a role template or a saved view for good. |
| `discard_offer_batch` | write | Put a reviewed list of draft offers back; nothing was sent. |
| `draft_offer` | write | Draft a job offer for one application from a template: pay in toman, shift, start date and hours to answer. |
| `duplicate_requisition` | write | Copy a requisition into a new draft. |
| `extend_offer` | outward | Give a person more hours to answer a job offer. |
| `find_replacements` | read | Seats in your branches that are free again (an offer was declined or ran out, or the person did not start) and who could take each: application ids with the facts their order is made of (shift, interviewed, chose this branch, distance, applied). |
| `generate_slots` | write | Open interview slots from the branches' weekly hours for the coming days; dry_run only counts them. |
| `get_agent_action` | read | The state of an outward or critical request: pending, executed (with its result), failed (with the problem), rejected or expired, and who decided. |
| `get_application` | read | One application: the answers the rules read, every verdict with its rule and reason, bookings, the offer and decisions. |
| `get_application_timeline` | read | Read what happened with one application, step by step. |
| `get_attendance` | read | Read the attendance of one interview slot: who confirmed, came or did not come; ids only. |
| `get_attendance_report` | read | Who turned up to interviews and trial shifts: attendance and no-show rates by branch, weekday, slot hour and channel over a period. |
| `get_branch_funnel` | read | Funnel of a branch, region or requisition over a period: stage counts, conversion rates, median days to hire, per channel and optionally per day or week. |
| `get_branch_health` | read | Where hiring is in trouble: per branch the shortfall against headcount, empty interview slots, managers who have not been active and overdue tasks. |
| `get_branch_part` | read | Read one part of a branch: its profile and managers, shifts, weekly interview hours, or closed days. |
| `get_channel_report` | read | Which channels bring people: applies, hires and declared cost per hire by channel and tracking code, for a branch or a requisition. |
| `get_conversation` | read | Read one conversation with an applicant, without their name or number. |
| `get_dashboard_summary` | read | What a manager sees on the home page, for every branch in your scope or for one branch: open needs, open ads, offers ready to send, outcome messages waiting for a person, overdue tasks and today's interviews. |
| `get_offer` | read | Read one job offer: pay, shift, start date, state and deadline. |
| `get_offer_batch` | read | Read a reviewed list of draft offers before it is sent. |
| `get_opening_part` | read | Read one part of a branch's opening: its facts, where the ad is published, or what the paired browser is doing. |
| `get_posting_pack` | read | Read the ready text and checklist for posting an ad on a board by hand. |
| `get_report` | read | Read a report: people who did not come, cost per hire, what each screening rule changed, or fairness. |
| `get_requisition_part` | read | Read one part of a hiring requisition: its facts, the screening rules, earlier rules, headcount per branch, or legal reviews. |
| `get_staffing_board` | read | Where seats are still open: for every branch and open requisition the headcount, the filled seats, the gap and how many people are in the pipeline for it (waiting, interviewing, offered), plus each branch's free interview seats in the next 7 days. |
| `get_time_to_hire` | read | How long hiring takes: median days from applying to accepting an offer, for a branch or a requisition over a period. |
| `import_applicant` | write | Bring a person who answered this ad somewhere else (a job board, a messenger) into the ad's queue: applicant is their name and mobile as shown there, source is the site and the address of the page. |
| `invite_to_book` | outward | Invite an applicant to pick an interview time. |
| `list_applications` | read | Applications in your branches in the declared order, each with its status and the rules' verdict per chosen branch (rule and reason). |
| `list_bookings` | read | List a day's interview bookings: who confirmed, came or needs a call; application ids, no names. |
| `list_branch_openings` | read | Openings per branch with headcount, filled count, free interview seats in the next 7 days and channel states. |
| `list_branches` | read | List active branches by default or select archived branches within your scope. |
| `list_company_records` | read | List the company's regions, holidays, role templates, offer templates or ad channels, or read this person's own preferences. |
| `list_conversations` | read | List questions in the caller's branches. |
| `list_document_requests` | read | List requests for documents with what is still missing or waits for a check. |
| `list_kadr_jobs` | read | List the Kadr jobs an application could move to, before propose_kadr_transfer. |
| `list_offers` | read | Drafted and sent offers in your branches, newest first, with status, pay as shown to the applicant, start date and day-one outcome. |
| `list_pending_outcomes` | read | List applications whose interview is over and whose result is not recorded. |
| `list_requisitions` | read | Hiring needs in your scope: id, title, status, employment type, how many branches share it, total headcount and how many are filled, deadline and when it opened. |
| `list_review_requests` | read | List applicants who asked a person to look at a rejection again. |
| `list_saved_views` | read | List this person's saved filters for a page. |
| `list_slots` | read | Interview and trial slots in a window (default the next 7 days, at most 31) with capacity, booked, confirmed and free seats — counts only. |
| `list_tasks` | read | List this person's tasks in Fori with due times. |
| `list_waitlist` | read | List who waits for a free interview seat at a branch; ids only. |
| `mark_publication` | write | Record that a person posted an ad on a board by hand (values.external_url), or took it down. |
| `move_booking` | outward | Move a booked person to another slot; they are told. |
| `pause_opening` | write | Pause one branch's ad: it stops taking new applicants in every channel and can be published again later with publish_opening. |
| `post_opening` | outward | Post one branch's open ad on more channels: the company channel ('own_channel'), a Telegram, Bale or Eitaa channel the company connected in Resana ('board:telegram', 'board:bale', 'board:eitaa'), a job board ('jobinja' or 'board:jobinja': posted by the company's paired browser where the old Core is in use, otherwise a guided post a person finishes by hand; mode 'guided_manual' asks for that by name) or the QR poster ('qr'). |
| `preview_ad` | read | Show the ad text of a requisition for each channel, optionally polished. |
| `preview_rules` | read | Show how many applicants new screening rules would let through. |
| `propose_kadr_transfer` | outward | Hand an applicant who agreed to be kept for other roles over to Kadr for an HQ role. |
| `publish_opening` | outward | Publish a draft or paused requisition in the chosen branches and channels. |
| `read_board_applicants` | write | Ask the paired browser to read a job board ad's new applicants now. |
| `record_attendance` | write | Record that a booked person arrived, or take that back. |
| `record_no_show` | outward | Record that a booked person did not come. |
| `record_start` | critical | Record whether a hire came to work on their first day (fori.candidate.started; onboarding and payroll follow it). |
| `remove_from_waitlist` | outward | Take a person off a branch's waiting list, with a reason. |
| `reply_to_applicant` | outward | Answer an applicant's question in the inbox with a text or a ready template. |
| `request_documents` | outward | Ask an applicant for documents by a date. |
| `request_policy_review` | critical | Ask for a legal review of a condition in an ad, with its legal basis. |
| `request_voice_screening` | outward | Ask a legacy voice dispatcher to collect missing answers after approval. |
| `resolve_review_request` | critical | Answer an applicant who asked a person to look at a rejection again. |
| `review_document` | critical | Accept a document a person has looked at, or ask for it again with a reason. |
| `save_offer_template` | write | Create or change an offer template: name, contract type, response hours and text in values. |
| `save_region` | critical | Create a region, or change its name, managers or status, in values. |
| `save_role_template` | write | Create or change a role template: title, shifts, documents and rules in values. |
| `save_view` | write | Save a page's filters under a name. |
| `screen_applications` | write | Run the requisition's explainable rules on all its open applications (bulk screening). |
| `search_kadr_jobs` | read | Search non-confidential Kadr destinations by title before proposing a transfer. |
| `search_records` | read | Search active branches within the caller's access and open their management pages. |
| `send_apply_link` | outward | Text the apply link of an opening to a mobile number a person gave. |
| `send_offer` | critical | Send drafted offers (a person's hire decision drafts them). |
| `set_allocations` | outward | Change how many people each branch needs for a requisition, with a reason. |
| `set_branch_hours` | critical | Replace a branch's shifts or weekly interview hours. |
| `set_branch_staff` | critical | Set who manages a branch and who leads its shifts, by user id. |
| `set_my_preferences` | write | Update only the named notification topics. |
| `set_opening_headcount` | outward | Change how many people one branch's opening needs, or its status. |
| `set_rules` | outward | Replace a requisition's screening rules; applicants are checked with the new ones. |
| `snooze_task` | write | Put one of this person's tasks off for later. |
| `start_replacement` | write | Start looking for a replacement for an empty place in an opening. |
| `take_down_ad` | outward | Take an opening's ad down from one channel. |
| `transfer_application` | outward | Move an application to another branch or requisition. |
| `undo_decision` | critical | Take back a decision about an applicant while it can still be undone. |
| `update_branch` | critical | Change a branch's profile: code, name, city, region, address or phone. |
| `update_many_applications` | critical | Do one thing for several applications at once: the action, their ids and expected_count must match. |
| `update_offer_draft` | write | Change a draft offer's pay in toman, shift, start date, hours to answer or contract type. |
| `update_publication` | write | Record what an ad cost on a channel, or its address there. |
| `update_requisition` | outward | Change a requisition: title, description, pay in toman, shifts, documents, deadline or channels. |
| `update_slot` | outward | Change a slot's seats or hosts, or close it with a reason; the people booked in it are told. |
| `withdraw_offer` | outward | Withdraw a job offer; the person is told if it was sent. |

## Actions of the pages

| Address | Tool | Class |
| --- | --- | --- |
| `GET /agent-actions` | `get_agent_action` | read |
| `GET /agent-actions/{action_id}` | `get_agent_action` | read |
| `GET /applications` | `list_applications` | read |
| `POST /applications` | `import_applicant` | write |
| `POST /applications/bulk` | `update_many_applications` | critical |
| `POST /applications/send-link` | `send_apply_link` | outward |
| `GET /applications/{application_id}` | `get_application` | read |
| `POST /applications/{application_id}/decisions` | `decide_application` | critical |
| `POST /applications/{application_id}/document-requests` | `request_documents` | outward |
| `POST /applications/{application_id}/invite-to-book` | `invite_to_book` | outward |
| `GET /applications/{application_id}/kadr-job-search` | `search_kadr_jobs` | read |
| `GET /applications/{application_id}/kadr-jobs` | `list_kadr_jobs` | read |
| `POST /applications/{application_id}/kadr-transfer` | `propose_kadr_transfer` | outward |
| `POST /applications/{application_id}/notes` | `add_application_note` | write |
| `POST /applications/{application_id}/offers` | `draft_offer` | write |
| `GET /applications/{application_id}/timeline` | `get_application_timeline` | read |
| `POST /applications/{application_id}/transfer` | `transfer_application` | outward |
| `GET /bookings` | `list_bookings` | read |
| `POST /bookings/{booking_id}/cancel` | `cancel_booking` | outward |
| `POST /bookings/{booking_id}/check-in` | `record_attendance` | write |
| `POST /bookings/{booking_id}/move` | `move_booking` | outward |
| `POST /bookings/{booking_id}/no-show` | `record_no_show` | outward |
| `POST /bookings/{booking_id}/undo-check-in` | `record_attendance` | write |
| `GET /branches` | `list_branches` | read |
| `POST /branches` | `create_branch` | critical |
| `GET /branches/{branch_id}` | `get_branch_part` | read |
| `PATCH /branches/{branch_id}` | `update_branch` | critical |
| `POST /branches/{branch_id}/archive` | `change_branch` | critical |
| `GET /branches/{branch_id}/capacity-templates` | `get_branch_part` | read |
| `PUT /branches/{branch_id}/capacity-templates` | `set_branch_hours` | critical |
| `GET /branches/{branch_id}/closures` | `get_branch_part` | read |
| `POST /branches/{branch_id}/closures` | `add_closure` | critical |
| `DELETE /branches/{branch_id}/closures/{closure_id}` | `delete_item` | critical |
| `POST /branches/{branch_id}/restore` | `change_branch` | critical |
| `GET /branches/{branch_id}/shift-templates` | `get_branch_part` | read |
| `PUT /branches/{branch_id}/shift-templates` | `set_branch_hours` | critical |
| `PUT /branches/{branch_id}/staff` | `set_branch_staff` | critical |
| `GET /calendar/holidays` | `list_company_records` | read |
| `GET /channels` | `list_company_records` | read |
| `GET /dashboard/summary` | `get_dashboard_summary` | read |
| `POST /decisions/{decision_id}/undo` | `undo_decision` | critical |
| `GET /document-requests` | `list_document_requests` | read |
| `POST /document-requests/{request_id}/cancel` | `change_document_request` | outward |
| `PATCH /document-requests/{request_id}/items/{item_id}` | `review_document` | critical |
| `POST /document-requests/{request_id}/remind` | `change_document_request` | outward |
| `GET /inbox` | `list_conversations` | read |
| `GET /inbox/{thread_id}` | `get_conversation` | read |
| `POST /inbox/{thread_id}/close` | `close_conversation` | write |
| `POST /inbox/{thread_id}/replies` | `reply_to_applicant` | outward |
| `GET /me/preferences` | `list_company_records` | read |
| `PUT /me/preferences` | `set_my_preferences` | write |
| `GET /offer-batches/{batch_id}` | `get_offer_batch` | read |
| `POST /offer-batches/{batch_id}/discard` | `discard_offer_batch` | write |
| `GET /offer-templates` | `list_company_records` | read |
| `POST /offer-templates` | `save_offer_template` | write |
| `PATCH /offer-templates/{template_id}` | `save_offer_template` | write |
| `GET /offers` | `list_offers` | read |
| `POST /offers/send` | `send_offer` | critical |
| `GET /offers/{offer_id}` | `get_offer` | read |
| `PATCH /offers/{offer_id}` | `update_offer_draft` | write |
| `POST /offers/{offer_id}/confirm-start` | `record_start` | critical |
| `POST /offers/{offer_id}/extend` | `extend_offer` | outward |
| `POST /offers/{offer_id}/no-start` | `record_start` | critical |
| `POST /offers/{offer_id}/withdraw` | `withdraw_offer` | outward |
| `GET /openings` | `list_branch_openings` | read |
| `GET /openings/{opening_id}` | `get_opening_part` | read |
| `PATCH /openings/{opening_id}` | `set_opening_headcount` | outward |
| `POST /openings/{opening_id}/close` | `change_opening` | outward |
| `GET /openings/{opening_id}/companion` | `get_opening_part` | read |
| `POST /openings/{opening_id}/pause` | `pause_opening` | write |
| `GET /openings/{opening_id}/publications` | `get_opening_part` | read |
| `POST /openings/{opening_id}/publications` | `post_opening` | outward |
| `POST /openings/{opening_id}/reopen` | `change_opening` | outward |
| `POST /outcomes/confirm` | `confirm_outcomes` | critical |
| `GET /outcomes/pending` | `list_pending_outcomes` | read |
| `DELETE /publications/{publication_id}` | `take_down_ad` | outward |
| `PATCH /publications/{publication_id}` | `update_publication` | write |
| `GET /publications/{publication_id}/guided-pack` | `get_posting_pack` | read |
| `POST /publications/{publication_id}/mark-posted` | `mark_publication` | write |
| `POST /publications/{publication_id}/mark-removed` | `mark_publication` | write |
| `POST /publications/{publication_id}/sync` | `read_board_applicants` | write |
| `GET /regions` | `list_company_records` | read |
| `POST /regions` | `save_region` | critical |
| `PATCH /regions/{region_id}` | `save_region` | critical |
| `GET /replacements` | `find_replacements` | read |
| `POST /replacements` | `start_replacement` | write |
| `GET /replacements/{replacement_id}` | `find_replacements` | read |
| `POST /replacements/{replacement_id}/ask` | `ask_replacements` | critical |
| `POST /replacements/{replacement_id}/close` | `change_replacement` | write |
| `POST /replacements/{replacement_id}/offer` | `change_replacement` | write |
| `POST /replacements/{replacement_id}/reopen` | `change_replacement` | write |
| `GET /reports/branch-health` | `get_branch_health` | read |
| `GET /reports/channels` | `get_channel_report` | read |
| `GET /reports/cost-per-hire` | `get_report` | read |
| `GET /reports/fairness` | `get_report` | read |
| `GET /reports/funnel` | `get_branch_funnel` | read |
| `GET /reports/no-show` | `get_report` | read |
| `GET /reports/rules-impact` | `get_report` | read |
| `GET /reports/time-to-hire` | `get_time_to_hire` | read |
| `GET /requisitions` | `list_requisitions` | read |
| `POST /requisitions` | `create_opening` | write |
| `GET /requisitions/{requisition_id}` | `get_requisition_part` | read |
| `PATCH /requisitions/{requisition_id}` | `update_requisition` | outward |
| `POST /requisitions/{requisition_id}/ad-preview` | `preview_ad` | read |
| `GET /requisitions/{requisition_id}/allocations` | `get_requisition_part` | read |
| `PUT /requisitions/{requisition_id}/allocations` | `set_allocations` | outward |
| `POST /requisitions/{requisition_id}/close` | `change_requisition` | outward |
| `POST /requisitions/{requisition_id}/duplicate` | `duplicate_requisition` | write |
| `POST /requisitions/{requisition_id}/lint` | `check_ad_wording` | read |
| `POST /requisitions/{requisition_id}/open` | `publish_opening` | outward |
| `POST /requisitions/{requisition_id}/pause` | `change_requisition` | outward |
| `GET /requisitions/{requisition_id}/policy-reviews` | `get_requisition_part` | read |
| `POST /requisitions/{requisition_id}/policy-reviews` | `request_policy_review` | critical |
| `POST /requisitions/{requisition_id}/resume` | `change_requisition` | outward |
| `GET /requisitions/{requisition_id}/rules` | `get_requisition_part` | read |
| `PUT /requisitions/{requisition_id}/rules` | `set_rules` | outward |
| `POST /requisitions/{requisition_id}/rules/preview` | `preview_rules` | read |
| `POST /requisitions/{requisition_id}/rules/reevaluate` | `screen_applications` | write |
| `GET /requisitions/{requisition_id}/rules/versions` | `get_requisition_part` | read |
| `GET /review-requests` | `list_review_requests` | read |
| `POST /review-requests/{review_id}/resolve` | `resolve_review_request` | critical |
| `GET /role-templates` | `list_company_records` | read |
| `POST /role-templates` | `save_role_template` | write |
| `DELETE /role-templates/{template_id}` | `delete_item` | critical |
| `PATCH /role-templates/{template_id}` | `save_role_template` | write |
| `GET /saved-views` | `list_saved_views` | read |
| `POST /saved-views` | `save_view` | write |
| `DELETE /saved-views/{view_id}` | `delete_item` | critical |
| `GET /slots` | `list_slots` | read |
| `POST /slots` | `create_slot` | write |
| `POST /slots/generate` | `generate_slots` | write |
| `GET /slots/{slot_id}` | `list_slots` | read |
| `PATCH /slots/{slot_id}` | `update_slot` | outward |
| `GET /slots/{slot_id}/attendance` | `get_attendance` | read |
| `GET /staffing` | `get_staffing_board` | read |
| `GET /tasks` | `list_tasks` | read |
| `POST /tasks/{task_id}/complete` | `complete_task` | write |
| `POST /tasks/{task_id}/snooze` | `snooze_task` | write |
| `GET /waitlist` | `list_waitlist` | read |
| `DELETE /waitlist/{entry_id}` | `remove_from_waitlist` | outward |

## Without a tool

| Address | Reason |
| --- | --- |
| `POST /agent-actions/{action_id}/approve` | The person's own yes or no to an agent's request. |
| `POST /agent-actions/{action_id}/reject` | The person's own yes or no to an agent's request. |
| `GET /applicants/{applicant_id}` | It shows an applicant's name or phone number; tools give ids only. |
| `POST /applications/{application_id}/call` | It shows an applicant's name or phone number; tools give ids only. |
| `POST /branches/import` | Raw file bytes: a tool never carries them. |
| `GET /branches/import-template` | Raw file bytes: a tool never carries them. |
| `GET /branches/import/{import_id}` | Raw file bytes: a tool never carries them. |
| `POST /branches/import/{import_id}/commit` | Raw file bytes: a tool never carries them. |
| `GET /branches/{branch_id}/poster` | Raw file bytes: a tool never carries them. |
| `GET /branches/{branch_id}/settings` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `PUT /branches/{branch_id}/settings` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `GET /document-requests/{request_id}/items/{item_id}/view` | Raw file bytes: a tool never carries them. |
| `POST /exports` | Raw file bytes: a tool never carries them. |
| `GET /exports/{export_id}` | Raw file bytes: a tool never carries them. |
| `GET /hires` | For a connected product or company system, not for a page. |
| `GET /hires/{application_id}` | For a connected product or company system, not for a page. |
| `GET /me` | The signed-in person; every call already carries who it is for. |
| `GET /offers/{offer_id}/pdf` | Raw file bytes: a tool never carries them. |
| `POST /offline-sync` | Done at the door with the person's code, or on a phone without a connection. |
| `GET /openings/{opening_id}/poster` | Raw file bytes: a tool never carries them. |
| `POST /referrals` | For a connected product or company system, not for a page. |
| `GET /referrals/{referral_id}` | For a connected product or company system, not for a page. |
| `GET /regions/{region_id}` | One row of the list list_company_records gives. |
| `GET /settings/apply` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `PUT /settings/apply` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `GET /settings/offer-policy` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `PUT /settings/offer-policy` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `GET /settings/retention` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `PUT /settings/retention` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `GET /settings/scheduling` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `PUT /settings/scheduling` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `GET /settings/templates` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `PUT /settings/templates` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `POST /settings/templates/{kind}/test` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `GET /slots/{slot_id}/attendance/print` | It shows an applicant's name or phone number; tools give ids only. |
| `POST /slots/{slot_id}/check-in` | Done at the door with the person's code, or on a phone without a connection. |
| `POST /uploads` | Raw file bytes: a tool never carries them. |
| `GET /usage` | It needs the right to read or change settings, which Resana's agents do not hold; the settings page does it. |
| `GET /webhooks` | Developer settings with a secret. |
| `POST /webhooks` | Developer settings with a secret. |
| `DELETE /webhooks/{webhook_id}` | Developer settings with a secret. |
| `POST /webhooks/{webhook_id}/test` | Developer settings with a secret. |
