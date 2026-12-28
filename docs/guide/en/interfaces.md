# Fori · Interfaces

[Introduction](index.md) · [Features](features.md) · [AI agents](agents.md) · **Interfaces** · [Deployment](deployment.md) · [فارسی](../fa/interfaces.md)

Review project capacity alongside Niroo. An applicant with transfer consent can move to a selected Kadr opening. Verify the destination receipt before retrying.

<p align="center"><img src="../figures/connections.svg" alt="Service handoff and event delivery" width="496"></p>

Use the service base URL and audience-bound token for the target environment. Substitute identifiers from an authorized record. Inspect parameters, request fields and response types in the interactive reference before sending a request.

[Interactive reference](../../../apps/manager/public/reference/index.html) · [Connections](../../explore.html?lang=en#connections) · [Filter tools](../../explore.html?lang=en#tools)

## Declared scopes

A dash means the public entry does not assert that flag. Verify effective permissions for the current session.

| Scope | Purpose | Assistant | Staff only |
| --- | --- | --- | --- |
| `fori.profile:read` | See your Fori profile | Yes | — |
| `fori.branches:read` | See branches | Yes | — |
| `fori.branches:write` | Manage branches | — | — |
| `fori.requisitions:read` | See requisitions | Yes | — |
| `fori.requisitions:write` | Create requisitions | Yes | — |
| `fori.openings:read` | See openings | Yes | — |
| `fori.publications:write` | Publish openings | Yes | — |
| `fori.slots:read` | See interview slots | Yes | — |
| `fori.slots:write` | Book interview slots | Yes | — |
| `fori.applications:read` | See applications | Yes | — |
| `fori.applications:write` | Screen and move applications | Yes | — |
| `fori.decisions:write` | Decide on applicants | — | — |
| `fori.offers:write` | Draft and send offers | Yes | — |
| `fori.hires:read` | See hires | — | — |
| `fori.referrals:write` | Refer people | — | — |
| `fori.reports:read` | See reports | Yes | — |
| `fori.exports:read` | Export data | — | — |
| `fori.settings:read` | See settings | — | — |
| `fori.settings:write` | Change settings | — | — |
| `fori.webhooks:write` | Manage webhooks | — | — |
| `fori.ops:write` | Operate Fori (Resana staff only) | — | Yes |
| `fori.public:bot` | Messenger bot access to public flows | — | — |

## MCP tools

<p align="center"><img src="../figures/tools.svg" alt="Workflow, tools and verification" width="496"></p>

Each row names a tool and its declared class. Read the tool policy and approval steps before a change.

| Tool | Class | Activation indicated in the reference |
| --- | --- | --- |
| `fori.add_closure` | `critical` | No |
| `fori.ask_replacements` | `critical` | No |
| `fori.change_branch` | `critical` | No |
| `fori.confirm_outcomes` | `critical` | No |
| `fori.create_branch` | `critical` | No |
| `fori.decide_application` | `critical` | No |
| `fori.delete_item` | `critical` | No |
| `fori.record_start` | `critical` | No |
| `fori.request_policy_review` | `critical` | No |
| `fori.resolve_review_request` | `critical` | No |
| `fori.review_document` | `critical` | No |
| `fori.save_region` | `critical` | No |
| `fori.send_offer` | `critical` | No |
| `fori.set_branch_hours` | `critical` | No |
| `fori.set_branch_staff` | `critical` | No |
| `fori.undo_decision` | `critical` | No |
| `fori.update_branch` | `critical` | No |
| `fori.update_many_applications` | `critical` | No |
| `fori.book_interviews` | `outward` | No |
| `fori.cancel_booking` | `outward` | No |
| `fori.change_document_request` | `outward` | No |
| `fori.change_opening` | `outward` | No |
| `fori.change_requisition` | `outward` | No |
| `fori.extend_offer` | `outward` | No |
| `fori.invite_to_book` | `outward` | No |
| `fori.move_booking` | `outward` | No |
| `fori.post_opening` | `outward` | No |
| `fori.propose_kadr_transfer` | `outward` | No |
| `fori.publish_opening` | `outward` | No |
| `fori.record_no_show` | `outward` | No |
| `fori.remove_from_waitlist` | `outward` | No |
| `fori.reply_to_applicant` | `outward` | No |
| `fori.request_documents` | `outward` | No |
| `fori.request_voice_screening` | `outward` | No |
| `fori.send_apply_link` | `outward` | No |
| `fori.set_allocations` | `outward` | No |
| `fori.set_opening_headcount` | `outward` | No |
| `fori.set_rules` | `outward` | No |
| `fori.take_down_ad` | `outward` | No |
| `fori.transfer_application` | `outward` | No |
| `fori.update_requisition` | `outward` | No |
| `fori.update_slot` | `outward` | No |
| `fori.withdraw_offer` | `outward` | No |
| `fori.check_ad_wording` | `read` | No |
| `fori.find_replacements` | `read` | No |
| `fori.get_agent_action` | `read` | No |
| `fori.get_application` | `read` | No |
| `fori.get_application_timeline` | `read` | No |
| `fori.get_attendance` | `read` | No |
| `fori.get_attendance_report` | `read` | No |
| `fori.get_branch_funnel` | `read` | No |
| `fori.get_branch_health` | `read` | No |
| `fori.get_branch_part` | `read` | No |
| `fori.get_channel_report` | `read` | No |
| `fori.get_conversation` | `read` | No |
| `fori.get_dashboard_summary` | `read` | No |
| `fori.get_offer` | `read` | No |
| `fori.get_offer_batch` | `read` | No |
| `fori.get_opening_part` | `read` | No |
| `fori.get_posting_pack` | `read` | No |
| `fori.get_report` | `read` | No |
| `fori.get_requisition_part` | `read` | No |
| `fori.get_staffing_board` | `read` | No |
| `fori.get_time_to_hire` | `read` | No |
| `fori.list_applications` | `read` | No |
| `fori.list_bookings` | `read` | No |
| `fori.list_branch_openings` | `read` | No |
| `fori.list_branches` | `read` | No |
| `fori.list_company_records` | `read` | No |
| `fori.list_conversations` | `read` | No |
| `fori.list_document_requests` | `read` | No |
| `fori.list_kadr_jobs` | `read` | No |
| `fori.list_offers` | `read` | No |
| `fori.list_pending_outcomes` | `read` | No |
| `fori.list_requisitions` | `read` | No |
| `fori.list_review_requests` | `read` | No |
| `fori.list_saved_views` | `read` | No |
| `fori.list_slots` | `read` | No |
| `fori.list_tasks` | `read` | No |
| `fori.list_waitlist` | `read` | No |
| `fori.preview_ad` | `read` | No |
| `fori.preview_rules` | `read` | No |
| `fori.search_kadr_jobs` | `read` | No |
| `fori.search_records` | `read` | No |
| `fori.add_application_note` | `write` | No |
| `fori.change_replacement` | `write` | No |
| `fori.close_conversation` | `write` | No |
| `fori.complete_task` | `write` | No |
| `fori.create_opening` | `write` | No |
| `fori.create_slot` | `write` | No |
| `fori.discard_offer_batch` | `write` | No |
| `fori.draft_offer` | `write` | No |
| `fori.duplicate_requisition` | `write` | No |
| `fori.generate_slots` | `write` | No |
| `fori.import_applicant` | `write` | No |
| `fori.mark_publication` | `write` | No |
| `fori.pause_opening` | `write` | No |
| `fori.read_board_applicants` | `write` | No |
| `fori.record_attendance` | `write` | No |
| `fori.save_offer_template` | `write` | No |
| `fori.save_role_template` | `write` | No |
| `fori.save_view` | `write` | No |
| `fori.screen_applications` | `write` | No |
| `fori.set_my_preferences` | `write` | No |
| `fori.snooze_task` | `write` | No |
| `fori.start_replacement` | `write` | No |
| `fori.update_offer_draft` | `write` | No |
| `fori.update_publication` | `write` | No |

## Events

| Direction | Published contract names |
| --- | --- |
| Publishes | `fori.job.published`, `fori.job.closed`, `fori.application.received`, `fori.application.status_changed`, `fori.interview.booked`, `fori.candidate.hired`, `fori.candidate.started`, `fori.agent_action.decided`, `fori.voice_screening.requested` |
| Consumes | `core.dsr.requested`, `core.consent.revoked`, `core.user.deleted`, `core.member.removed`, `core.org.closed`, `core.product.installed`, `core.product.uninstalled`, `core.message.failed`, `core.message.delivered`, `core.message.received`, `core.contact.unsubscribed`, `core.file.scanned`, `core.document.parsed`, `core.document.rendered`, `core.job.published`, `core.job.closed`, `core.application.created`, `core.application.status_changed`, `core.application.withdrawn`, `core.entitlement.changed`, `core.connection.failed`, `core.connection.revoked`, `core.ai.budget_exceeded`, `pazira.onboarding.completed` |
| Webhooks | — |

Match the event identifier to the receiving record before replaying a delivery. Confirm the connection separately for this installation.

## HTTP operations

| Method | Path | Operation |
| --- | --- | --- |
| `GET` | `/v1/agent-actions` | Agents' requests waiting for a person, and past ones |
| `GET` | `/v1/agent-actions/{action_id}` | One agent request |
| `POST` | `/v1/agent-actions/{action_id}/approve` | Review a local request. Only the last required approval executes it |
| `POST` | `/v1/agent-actions/{action_id}/reject` | Reject: nothing happens; the agent is told |
| `GET` | `/v1/applicants/{applicant_id}` | One person's history across requisitions |
| `GET` | `/v1/applications` | Applications in your scope, in the declared order |
| `POST` | `/v1/applications` | Walk-in or phone call: an SMS lets the person confirm and apply themselves |
| `POST` | `/v1/applications/bulk` | Bulk hold, documents or invite; reject only after review |
| `POST` | `/v1/applications/send-link` | SMS the apply link to someone who called |
| `GET` | `/v1/applications/{application_id}` | Answers, verdicts, bookings, notes, documents |
| `POST` | `/v1/applications/{application_id}/call` | The real number for dialling (tel:, 60 s); recorded in audit |
| `POST` | `/v1/applications/{application_id}/decisions` | offer / trial / hold / reject — only a person; reject needs fori.decisions:write |
| `POST` | `/v1/applications/{application_id}/document-requests` | Request declared documents (only after an offer or trial decision) |
| `POST` | `/v1/applications/{application_id}/invite-to-book` | SMS a booking link (at most twice) |
| `GET` | `/v1/applications/{application_id}/kadr-job-search` | Search the organization's available Kadr jobs by title, newest first |
| `GET` | `/v1/applications/{application_id}/kadr-jobs` | List Kadr jobs available to the consenting applicant's organization |
| `POST` | `/v1/applications/{application_id}/kadr-transfer` | Hand over to Kadr for an HQ role (with the applicant's consent, if Kadr is enabled) |
| `POST` | `/v1/applications/{application_id}/notes` | Text or voice note |
| `POST` | `/v1/applications/{application_id}/offers` | Draft an offer from a template (lands in «ready to send») |
| `GET` | `/v1/applications/{application_id}/timeline` | Messages, bookings, verdicts, decisions |
| `POST` | `/v1/applications/{application_id}/transfer` | Propose another branch or requisition; runs only if the applicant accepts |
| `GET` | `/v1/bookings` | Bookings by branch, day and status |
| `POST` | `/v1/bookings/{booking_id}/cancel` | Branch cancels a booking with a reason |
| `POST` | `/v1/bookings/{booking_id}/check-in` | Check in (code, QR or by name) |
| `POST` | `/v1/bookings/{booking_id}/move` | Propose another slot; it happens only if the applicant accepts |
| `POST` | `/v1/bookings/{booking_id}/no-show` | Record a no-show (one rebooking offered) |
| `POST` | `/v1/bookings/{booking_id}/undo-check-in` | A mistaken check-in, within 2 hours |
| `GET` | `/v1/branches` | Branches in your scope (HQ sees all) |
| `POST` | `/v1/branches` | Create a branch |
| `POST` | `/v1/branches/import` | Upload CSV/XLSX: preview with an error per row (nothing is saved yet) |
| `GET` | `/v1/branches/import-template` | CSV template for the branch import |
| `GET` | `/v1/branches/import/{import_id}` | Row-by-row preview of an import |
| `POST` | `/v1/branches/import/{import_id}/commit` | Save only the healthy rows (an existing code updates that branch) |
| `GET` | `/v1/branches/{branch_id}` | One branch |
| `PATCH` | `/v1/branches/{branch_id}` | Edit a branch (If-Match) |
| `POST` | `/v1/branches/{branch_id}/archive` | Archive (no open opening or future booking) |
| `GET` | `/v1/branches/{branch_id}/capacity-templates` | Interview and trial capacity |
| `PUT` | `/v1/branches/{branch_id}/capacity-templates` | Replace capacity templates; future slots without bookings are rebuilt |
| `GET` | `/v1/branches/{branch_id}/closures` | Closures and short days of the branch |
| `POST` | `/v1/branches/{branch_id}/closures` | Close the branch or shorten a day; affected slots are cancelled with a message |
| `DELETE` | `/v1/branches/{branch_id}/closures/{closure_id}` | Remove a closure |
| `GET` | `/v1/branches/{branch_id}/poster` | Branch poster with the fixed QR /b/<code> (SVG, or PDF through Core documents) |
| `POST` | `/v1/branches/{branch_id}/restore` | Restore an archived branch |
| `GET` | `/v1/branches/{branch_id}/settings` | Branch-level settings |
| `PUT` | `/v1/branches/{branch_id}/settings` | Branch-level settings |
| `GET` | `/v1/branches/{branch_id}/shift-templates` | Standard shifts of the branch |
| `PUT` | `/v1/branches/{branch_id}/shift-templates` | Replace the standard shifts (If-Match = branch ETag) |
| `PUT` | `/v1/branches/{branch_id}/staff` | Branch managers and shift leads; relations are written in Core orgs |
| `GET` | `/v1/calendar/holidays` | Official holidays of a Jalali year |
| `GET` | `/v1/channels` | Channels available to the organisation |
| `GET` | `/v1/dashboard/summary` | Home of HQ or of a branch |
| `POST` | `/v1/decisions/{decision_id}/undo` | Undo within 10 minutes if nothing was sent |
| `GET` | `/v1/document-requests` | Document review queue by branch and status |
| `POST` | `/v1/document-requests/{request_id}/cancel` | Cancel the request |
| `PATCH` | `/v1/document-requests/{request_id}/items/{item_id}` | Accept a document or ask for it again with a reason |
| `GET` | `/v1/document-requests/{request_id}/items/{item_id}/view` | Signed 5-minute link, watermarked with the viewer and time; recorded in audit |
| `POST` | `/v1/document-requests/{request_id}/remind` | Manual reminder (once per 24 h) |
| `POST` | `/v1/exports` | Build a CSV/XLSX in the background (personal data: admin only, watermarked) |
| `GET` | `/v1/exports/{export_id}` | Status and a 5-minute download link |
| `GET` | `/v1/hires` | Hires by start date and branch |
| `GET` | `/v1/hires/{application_id}` | Hand-over package (name, phone, branch, role, shift, start, pay, document file ids) |
| `GET` | `/v1/inbox` | Threads of your branches, newest activity first |
| `GET` | `/v1/inbox/{thread_id}` | One thread with its messages |
| `POST` | `/v1/inbox/{thread_id}/close` | Close the thread |
| `POST` | `/v1/inbox/{thread_id}/replies` | Reply (short template or text) |
| `GET` | `/v1/me` | The calling user, their organisations and their permissions here |
| `GET` | `/v1/me/preferences` | My notification preferences and default branch |
| `PUT` | `/v1/me/preferences` | My notification preferences and default branch |
| `GET` | `/v1/offer-batches/{batch_id}` | A draft batch (e.g. from the send_offer MCP tool) |
| `POST` | `/v1/offer-batches/{batch_id}/discard` | Discard a draft batch (offers stay drafts) |
| `GET` | `/v1/offer-templates` | Offer templates |
| `POST` | `/v1/offer-templates` | Create an offer template |
| `PATCH` | `/v1/offer-templates/{template_id}` | Edit an offer template (If-Match) |
| `GET` | `/v1/offers` | Ready-to-send drafts and sent offers |
| `POST` | `/v1/offers/send` | Send a reviewed list — only a person; more than 20 needs a one-time code |
| `GET` | `/v1/offers/{offer_id}` | One offer |
| `PATCH` | `/v1/offers/{offer_id}` | Edit a draft (If-Match) |
| `POST` | `/v1/offers/{offer_id}/confirm-start` | They started (fori.candidate.started) |
| `POST` | `/v1/offers/{offer_id}/extend` | Extend the deadline once |
| `POST` | `/v1/offers/{offer_id}/no-start` | They did not start (HQ gets a reopen task) |
| `GET` | `/v1/offers/{offer_id}/pdf` | PDF copy for the applicant to keep (not a contract) |
| `POST` | `/v1/offers/{offer_id}/withdraw` | Withdraw before acceptance (a polite message) |
| `POST` | `/v1/offline-sync` | Queued check-ins, decisions and notes from a phone that was offline |
| `GET` | `/v1/openings` | Openings per branch with share, filled, free seats and channels |
| `GET` | `/v1/openings/{opening_id}` | One branch's opening |
| `PATCH` | `/v1/openings/{opening_id}` | Change one branch's share or status (If-Match) |
| `POST` | `/v1/openings/{opening_id}/close` | Close one branch's ad in every channel |
| `GET` | `/v1/openings/{opening_id}/companion` | What the paired browser is doing for this branch's board ads (old Core only) |
| `POST` | `/v1/openings/{opening_id}/pause` | Pause one branch's ad |
| `GET` | `/v1/openings/{opening_id}/poster` | A4/A5 poster of one branch's ad with its QR (qr channel tracking code) |
| `GET` | `/v1/openings/{opening_id}/publications` | Status and stats per channel |
| `POST` | `/v1/openings/{opening_id}/publications` | Add a channel to one branch's ad |
| `POST` | `/v1/openings/{opening_id}/reopen` | Reopen one branch's ad |
| `GET` | `/v1/ops/abuse-reports` | Reports of suspicious ads |
| `POST` | `/v1/ops/abuse-reports/{report_id}/resolve` | Confirm (optionally suspend) or dismiss |
| `GET` | `/v1/ops/holidays/{year}` | Official holidays override of a Jalali year |
| `PUT` | `/v1/ops/holidays/{year}` | Propose or approve a year's holidays (two people) |
| `GET` | `/v1/ops/legal-config` | Legal configuration in force |
| `PUT` | `/v1/ops/legal-config` | Propose or approve the legal configuration (two people) |
| `GET` | `/v1/ops/lint-dictionary` | Active dictionary version and approved additions |
| `PUT` | `/v1/ops/lint-dictionary` | Propose or approve dictionary additions (two people) |
| `POST` | `/v1/ops/openings/{opening_id}/suspend` | Suspend an ad in every channel at once |
| `POST` | `/v1/ops/openings/{opening_id}/unsuspend` | Lift a suspension |
| `POST` | `/v1/ops/otp-blocks` | Block number prefixes or IPs during an SMS-pumping attack |
| `GET` | `/v1/ops/policy-reviews` | Queue of conditions claimed to be legally required |
| `POST` | `/v1/ops/policy-reviews/{review_id}/decision` | Decide a policy review |
| `POST` | `/v1/outcomes/confirm` | Send the reviewed outcome messages (a person confirms) |
| `GET` | `/v1/outcomes/pending` | Outcome messages ready for a person to confirm |
| `POST` | `/v1/public/applications` | Submit: instant verdict per branch and free slots (Idempotency-Key required) |
| `PATCH` | `/v1/public/applications/{token}` | Fix my answers (once) and run the rules again |
| `POST` | `/v1/public/applications/{token}/bookings` | slot_id → hold (10 min, hold_token); hold_token → booked |
| `POST` | `/v1/public/applications/{token}/data-request` | Export or erase my data (the same phone must confirm with a code) |
| `POST` | `/v1/public/applications/{token}/human-review` | Ask for a human review |
| `POST` | `/v1/public/applications/{token}/messages` | «Talk to a person»: a thread in the branch inbox |
| `PUT` | `/v1/public/applications/{token}/pool` | «Tell me about the next opening» (12 months) |
| `POST` | `/v1/public/applications/{token}/self-id` | Voluntary self-identification, separate from the application (fairness only) |
| `GET` | `/v1/public/applications/{token}/slots` | Free slots in the branches where the application is eligible |
| `POST` | `/v1/public/applications/{token}/transfer` | Accept or decline a proposed transfer |
| `POST` | `/v1/public/applications/{token}/waitlist` | Join a branch's waitlist |
| `POST` | `/v1/public/applications/{token}/withdraw` | Withdraw (any time; bookings are freed) |
| `POST` | `/v1/public/apply-sessions` | Start an apply session |
| `GET` | `/v1/public/apply-sessions/{session_id}` | Resume an apply session |
| `PATCH` | `/v1/public/apply-sessions/{session_id}` | Save a step; answers are kept on the server only after the phone is verified |
| `GET` | `/v1/public/bookings/{token}` | My booking |
| `POST` | `/v1/public/bookings/{token}/cancel` | Cancel my booking (any time) |
| `POST` | `/v1/public/bookings/{token}/confirm` | The 24-hour check: coming, not coming (seat freed) or show reschedule options |
| `POST` | `/v1/public/bookings/{token}/move` | Accept or decline the branch's proposed new time |
| `GET` | `/v1/public/bookings/{token}/qr` | Signed one-day QR for check-in |
| `POST` | `/v1/public/bookings/{token}/reschedule` | Move my booking (at most 2 times) |
| `GET` | `/v1/public/branches/{public_code}/openings` | QR landing of a branch: its open ads, else nearby branches |
| `POST` | `/v1/public/channels/session` | fori-bot: the portal token of the latest application started from this chat |
| `POST` | `/v1/public/channels/stop` | fori-bot: /stop — no more messages in this messenger (SMS keeps working) |
| `POST` | `/v1/public/device-verifications` | Prove this device belongs to the applicant (needed for documents and offers) |
| `GET` | `/v1/public/document-requests/{token}` | Documents to send and their status (new device: verify with a code first) |
| `POST` | `/v1/public/document-requests/{token}/files` | Upload URL for one file of one document (Core files; scanned before review) |
| `POST` | `/v1/public/events` | Anonymous funnel beacon (no PII, no cookie) |
| `POST` | `/v1/public/me/link` | Send a fresh portal link to a verified phone |
| `GET` | `/v1/public/me/{token}` | Applicant portal data (magic link, 30 days) |
| `GET` | `/v1/public/offers/{token}` | My job offer (new device: verify with a code first) |
| `POST` | `/v1/public/offers/{token}/accept` | Accept the offer (one tap) |
| `POST` | `/v1/public/offers/{token}/decline` | Decline the offer (reason optional) |
| `GET` | `/v1/public/openings/{slug}` | Public ad page of a branch (JobPosting, pay, rules) |
| `POST` | `/v1/public/otp` | Send a 5-digit code (rate limited, Iranian mobiles) |
| `POST` | `/v1/public/otp/contact` | fori-bot: the messenger confirmed the shared contact is the user's own number |
| `POST` | `/v1/public/otp/verify` | Verify the code; returns a single-use proof (otv_…) |
| `GET` | `/v1/public/replacements/{token}` | A free seat I was asked to take |
| `POST` | `/v1/public/replacements/{token}/answer` | Take the free seat, or say no; the first yes takes it |
| `POST` | `/v1/public/reports` | Report a suspicious ad (Resana reviews it) |
| `GET` | `/v1/public/tracking/{code}` | Resolve a tracking code (poster, channel, referral) to its ad |
| `POST` | `/v1/public/waitlist/{token}/accept` | Take the freed seat held for me (30 min) |
| `POST` | `/v1/public/waitlist/{token}/decline` | Pass on the freed seat (I stay in line) |
| `DELETE` | `/v1/publications/{publication_id}` | Take the ad off one channel |
| `PATCH` | `/v1/publications/{publication_id}` | Record the declared cost or the external link |
| `GET` | `/v1/publications/{publication_id}/guided-pack` | Text pack for manual posting |
| `POST` | `/v1/publications/{publication_id}/mark-posted` | I posted the guided ad |
| `POST` | `/v1/publications/{publication_id}/mark-removed` | I removed the guided ad |
| `POST` | `/v1/publications/{publication_id}/sync` | Read the board ad's applicants now (the paired browser does it) |
| `POST` | `/v1/referrals` | Invite a referred person to apply |
| `GET` | `/v1/referrals/{referral_id}` | Invitation status: sent, applied or expired |
| `GET` | `/v1/regions` | Regions of the organisation |
| `POST` | `/v1/regions` | Create a region |
| `GET` | `/v1/regions/{region_id}` | One region |
| `PATCH` | `/v1/regions/{region_id}` | Rename, archive or set managers |
| `GET` | `/v1/replacements` | Seats that need another person, soonest start first |
| `POST` | `/v1/replacements` | Look for a person for a missing seat |
| `GET` | `/v1/replacements/{replacement_id}` | Who was asked and who can be asked |
| `POST` | `/v1/replacements/{replacement_id}/ask` | Ask the people picked (people only) |
| `POST` | `/v1/replacements/{replacement_id}/close` | Stop looking |
| `POST` | `/v1/replacements/{replacement_id}/offer` | Draft the offer of the person who said yes |
| `POST` | `/v1/replacements/{replacement_id}/reopen` | Look again |
| `GET` | `/v1/reports/branch-health` | Shortfall, empty slots, inactive managers and overdue tasks per branch |
| `GET` | `/v1/reports/channels` | Applies, hires and cost per hire by channel and code |
| `GET` | `/v1/reports/cost-per-hire` | Declared cost per hire by channel |
| `GET` | `/v1/reports/fairness` | Four-fifths rule on voluntary self-identification (groups under 30 hidden) |
| `GET` | `/v1/reports/funnel` | Funnel per branch, region, requisition or channel |
| `GET` | `/v1/reports/no-show` | Attendance by branch, weekday, slot hour and channel |
| `GET` | `/v1/reports/rules-impact` | How often each rule left people out (counts only) |
| `GET` | `/v1/reports/time-to-hire` | Median days from applying to accepting an offer |
| `GET` | `/v1/requisitions` | Requisitions (branch managers see those with their share) |
| `POST` | `/v1/requisitions` | Create a draft multi-branch requisition (invisible in every channel until opened) |
| `GET` | `/v1/requisitions/{requisition_id}` | One requisition with its branch shares |
| `PATCH` | `/v1/requisitions/{requisition_id}` | Edit fields; pay or shift changes mark posters stale |
| `POST` | `/v1/requisitions/{requisition_id}/ad-preview` | Exact text per branch and channel; optional AI polishing must keep every fact |
| `GET` | `/v1/requisitions/{requisition_id}/allocations` | Shares and their history |
| `PUT` | `/v1/requisitions/{requisition_id}/allocations` | Set each branch's share; never below its filled count; history kept |
| `POST` | `/v1/requisitions/{requisition_id}/close` | Close in every channel (fori.job.closed; manual ads get a removal task) |
| `POST` | `/v1/requisitions/{requisition_id}/duplicate` | Copy for the next peak (rules re-linted, pay to be approved again) |
| `POST` | `/v1/requisitions/{requisition_id}/lint` | Lint title, text and rules (no save) |
| `POST` | `/v1/requisitions/{requisition_id}/open` | Open and publish in every branch × channel (lint must be clean, pay checked) |
| `POST` | `/v1/requisitions/{requisition_id}/pause` | Pause: ad pages say paused, new applications closed, bookings stay |
| `GET` | `/v1/requisitions/{requisition_id}/policy-reviews` | Policy reviews of a requisition |
| `POST` | `/v1/requisitions/{requisition_id}/policy-reviews` | Ask Resana's policy queue about a condition claimed to be legally required |
| `POST` | `/v1/requisitions/{requisition_id}/resume` | Resume after a pause |
| `GET` | `/v1/requisitions/{requisition_id}/rules` | Current rule set (ETag = version) |
| `PUT` | `/v1/requisitions/{requisition_id}/rules` | Save rules and ordering as a new version (only allowed types; linted) |
| `POST` | `/v1/requisitions/{requisition_id}/rules/preview` | Effect of each rule on the last 90 days of applicants (counts only) |
| `POST` | `/v1/requisitions/{requisition_id}/rules/reevaluate` | Re-evaluate open applications with the current rules (dry_run by default) |
| `GET` | `/v1/requisitions/{requisition_id}/rules/versions` | Rule set history |
| `GET` | `/v1/review-requests` | Human review queue (answer within 3 working days) |
| `POST` | `/v1/review-requests/{review_id}/resolve` | Answer the review (the applicant is told) |
| `GET` | `/v1/role-templates` | System and organisation templates |
| `POST` | `/v1/role-templates` | Create an org template |
| `DELETE` | `/v1/role-templates/{template_id}` | Delete |
| `PATCH` | `/v1/role-templates/{template_id}` | Edit an org template (system templates are read-only) |
| `GET` | `/v1/saved-views` | My views and the organisation's |
| `POST` | `/v1/saved-views` | Save a view |
| `DELETE` | `/v1/saved-views/{view_id}` | Delete |
| `GET` | `/v1/settings/apply` | Apply page look, sender name and bot channels |
| `PUT` | `/v1/settings/apply` | Apply page look, sender name and bot channels |
| `GET` | `/v1/settings/offer-policy` | Who may send job offers |
| `PUT` | `/v1/settings/offer-policy` | Who may send job offers |
| `GET` | `/v1/settings/retention` | How long data is kept |
| `PUT` | `/v1/settings/retention` | How long data is kept |
| `GET` | `/v1/settings/scheduling` | Holds, quiet hours, overbooking, horizon |
| `PUT` | `/v1/settings/scheduling` | Holds, quiet hours, overbooking, horizon |
| `GET` | `/v1/settings/templates` | Message templates (custom bodies and defaults) |
| `PUT` | `/v1/settings/templates` | Custom bodies: only allowed variables; anti-fraud line and links stay |
| `POST` | `/v1/settings/templates/{kind}/test` | Send a test of the template to your own phone |
| `GET` | `/v1/slots` | Slots by branch and day range (today by default) |
| `POST` | `/v1/slots` | A one-off slot for a specific day |
| `POST` | `/v1/slots/generate` | Create slots from capacity templates for a period (dry_run previews) |
| `GET` | `/v1/slots/{slot_id}` | One slot with its counts |
| `PATCH` | `/v1/slots/{slot_id}` | Change capacity or hosts, or cancel with a reason (bookers are told) |
| `GET` | `/v1/slots/{slot_id}/attendance` | Attendance list with confirmation states |
| `GET` | `/v1/slots/{slot_id}/attendance/print` | Printable attendance list (PDF through Core documents) |
| `POST` | `/v1/slots/{slot_id}/check-in` | Check in by the 4-digit code or the QR from the applicant's phone |
| `GET` | `/v1/staffing` | Seats, filled seats and people in the pipeline per branch and open requisition (counts only) |
| `GET` | `/v1/tasks` | My tasks: assigned to me, or open in my branches |
| `POST` | `/v1/tasks/{task_id}/complete` | Done |
| `POST` | `/v1/tasks/{task_id}/snooze` | Snooze for one day |
| `POST` | `/v1/uploads` | Upload URL for a voice note (Core files) |
| `GET` | `/v1/usage` | This month: active branches, SMS, quota and wallet |
| `GET` | `/v1/waitlist` | A branch's waitlist in FIFO order (read-only) |
| `DELETE` | `/v1/waitlist/{entry_id}` | Remove from the waitlist only at the applicant's own request (reason recorded) |
| `GET` | `/v1/webhooks` | Customer webhook subscriptions (Core integrations) |
| `POST` | `/v1/webhooks` | Subscribe to fori.* events |
| `DELETE` | `/v1/webhooks/{webhook_id}` | Unsubscribe |
| `POST` | `/v1/webhooks/{webhook_id}/test` | Send a signed test event |

[Introduction](index.md) · [Features](features.md) · [AI agents](agents.md) · **Interfaces** · [Deployment](deployment.md)
