# Fori · Features

[Introduction](index.md) · **Features** · [AI agents](agents.md) · [Interfaces](interfaces.md) · [Deployment](deployment.md) · [فارسی](../fa/features.md)

Two branches share a weekend shift. Enter the required headcount for each branch, compare booked interviews with open slots and record attendance before making an offer or referring someone to Kadr.

<p align="center"><img src="../figures/features.svg" alt="First task, feature index and AI assistant" width="496"></p>

| Guide | Before you start |
| --- | --- |
| [Find branch bottlenecks](features.md#topic-branch-review) | Open Branches in an organization connected to Resana. You need branch access and at least one active branch to review. |
| [Check interview capacity](features.md#topic-branch-capacity) | In Branches, open a branch you manage or are assigned to. The branch and its interview capacity must already be recorded. |
| [Create a staffing request for several branches](features.md#topic-multi-branch-hiring) | As an HQ recruiter, open Staffing requests and choose New staffing request. Set up the receiving branches first. |
| [Preview a branch ad](features.md#topic-branch-ad-preview) | Open a staffing request with at least one branch opening. HQ users can generate the original copy. An optional edit requires a working AI connection. |
| [Track publication and manual tasks](features.md#topic-posting-tasks) | Open an active staffing request as an HQ recruiter. The available publishing methods depend on company accounts, channel configuration and browser companion support. |
| [Save and reopen an application](features.md#topic-resume-application) | Open the hiring link for the branch you want. Check the role, address and shifts. Choose Apply in two minutes and enter a mobile number you can use again. |
| [Find understaffed branches](features.md#topic-staffing-gaps) | Open Staffing board with access to open jobs. Each column or row represents a branch or job you have access to. |
| [Save a private applicant view](features.md#topic-saved-applicant-views) | Open Applicants as a signed-in team member with access to the relevant branch. Saved views belong to your account. |
| [Plan shift follow-up](features.md#topic-shift-follow-up) | In Applicants, open the work plan for the filtered list. Branch staff see only records they have access to on the current page. |
| [Complete a branch follow-up](features.md#topic-branch-calls) | Open Today as a manager with access to the branch. Choose a branch, shift and interview type. Shift times follow Tehran time. |
| [Book an interview and recover a lost confirmation](features.md#topic-reserve-interview) | Use the applicant portal link for an eligible branch. Check the local start time, address and available seats. Availability can change while the page is open. |
| [Check in for an interview](features.md#topic-interview-attendance) | Open Today, then select the branch’s interview slot. You need attendance access and a booked or confirmed applicant. |
| [Record an interview decision](features.md#topic-applicant-decisions) | Open Applicants and select an interviewed, trial or on-hold application. The branch manager needs decision access for the applicant’s branch. |
| [Refer a consenting applicant to Kadr](features.md#topic-kadr-referral) | In Applicants, an HQ recruiter opens an eligible record. Kadr must be connected and the applicant’s permission for other roles must be current. |
| [Send offers and confirm day one](features.md#topic-offers-and-starts) | Open Offers as an authorized branch manager or HQ sender. Ready to send lists drafts created by offer decisions under your organization’s policy. |
| [Review agent-drafted offers](features.md#topic-offer-review) | Open the pending send request with permission to send offers for every affected branch. The assistant can prepare drafts and request review. Only an authorized person can approve sending. |
| [Review high-impact assistant actions](features.md#topic-action-review) | For local assistant approvals, identify two different owners or administrators with the required permission. The requester and tracked authors or editors of the affected record must stay out of the vote. |

![Fori](../../images/workspace.png)

A branch owns its shifts, openings and interview slots. The API checks capacity when a booking is saved. Reload a full slot before offering another time.

<a id="topic-branch-review"></a>

## Find branch bottlenecks

<p align="center"><img src="../figures/guide-branch-review.svg" alt="Find branch bottlenecks" width="496"></p>

Open Branches in an organization connected to Resana. You need branch access and at least one active branch to review.

### Steps

1. Search by name, code or district.
2. In Hire Copilot, choose the active branch, then Preview in Copilot.
3. Verify the branch before starting the review in Resana.

### Worked example

Two outlets on Azadi Street share a name. Sahar checks the poster at the east outlet and matches branch code AZ12 before previewing its hiring review.

If the preview shows the west outlet, change branches first. For AZ12, compare interview bookings with the available seats for the same period.

### Check the result

The review reads the branch funnel, conversion rates and available hiring times. If the branch is missing, check its status and your access. You can still inspect the branch record directly.

> **Field note**
>
> For two branches on the same street, match the code on the poster to the one in your preview before running a review.

### Related API operations and tools

- [`GET /v1/branches`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fbranches)
- [`GET /v1/reports/funnel`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Freports%2Ffunnel)
- [`GET /v1/slots`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fslots)
- [`fori.get_branch_funnel`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_branch_funnel)
- [`fori.list_slots`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_slots)

[Interactive chapter](../../explore.html?lang=en#guide/branch-review) · [All features](features.md)

<a id="topic-branch-capacity"></a>

## Check interview capacity

<p align="center"><img src="../figures/guide-branch-capacity.svg" alt="Check interview capacity" width="496"></p>

In Branches, open a branch you manage or are assigned to. The branch and its interview capacity must already be recorded.

### Steps

1. Verify the branch code and address before using its fixed poster path.
2. Review the manager and shift lead counts, then check each interview type, start time and seat limit.

### Worked example

The Valiasr branch plans two group interviews with four seats each at 10 am. Only one shift lead is available to interview.

Check who can lead each session before treating all eight seats as usable. Ask the scheduling team to stagger the groups if nobody can cover the second.

### Check the result

This shows planned capacity. Use Today to see which applicants actually booked. If capacity is missing, have the team responsible for branch setup check the schedule.

> **Field note**
>
> Check overlapping start times for the same interviewer. A room with four seats still needs a person available to lead the session.

### Related API operations and tools

- [`GET /v1/branches/{branch_id}/capacity-templates`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fbranches%2F%7Bbranch_id%7D%2Fcapacity-templates)
- [`GET /v1/slots`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fslots)
- [`GET /v1/bookings`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fbookings)
- [`fori.list_slots`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_slots)
- [`fori.list_bookings`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_bookings)

[Interactive chapter](../../explore.html?lang=en#guide/branch-capacity) · [All features](features.md)

<a id="topic-multi-branch-hiring"></a>

## Create a staffing request for several branches

<p align="center"><img src="../figures/guide-multi-branch-hiring.svg" alt="Create a staffing request for several branches" width="496"></p>

As an HQ recruiter, open Staffing requests and choose New staffing request. Set up the receiving branches first.

### Steps

1. Enter a job title, employment type, description and pay range in toman.
2. Choose the pay period, shift times and headcount per branch.
3. Select required documents and available channels, then create the draft.

### Worked example

HQ is hiring cashiers for the holiday rush. Sadaf assigns three evening positions to Saadatabad and two to Vanak on one draft requisition.

Check the allocation totals five and both branches use the same pay period. Keep the draft private while either branch is correcting hours.

### Check the result

The draft stays private. Check each branch’s allocation and resolve blocking wording before Open and publish. For a future hiring round, use Copy for the next peak when available.

> **Field note**
>
> If one branch pays hourly and another monthly, check the pay period beside each figure before reusing the same draft.

### Related API operations and tools

- [`POST /v1/requisitions`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Frequisitions)
- [`GET /v1/requisitions/{requisition_id}/allocations`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Frequisitions%2F%7Brequisition_id%7D%2Fallocations)
- [`fori.list_requisitions`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_requisitions)

[Interactive chapter](../../explore.html?lang=en#guide/multi-branch-hiring) · [All features](features.md)

<a id="topic-branch-ad-preview"></a>

## Preview a branch ad

<p align="center"><img src="../figures/guide-branch-ad-preview.svg" alt="Preview a branch ad" width="496"></p>

Open a staffing request with at least one branch opening. HQ users can generate the original copy. An optional edit requires a working AI connection.

### Steps

1. In Branch ad preview, select the branch and choose Generate preview.
2. For an alternative, enable Send this ad to AI for an optional edit and generate again.
3. Compare the versions before copying the text.

### Worked example

The Vanak opening runs from 2 pm to 10 pm. Kamran requests a shorter version of the branch ad and compares it with the original preview.

Use the original if the alternative omits 10 pm or gives another branch address. Neither preview changes the live posting.

### Check the result

Only an edit that passes the factual checks appears. Otherwise use the original. Generating or copying a preview leaves the staffing request and live channels unchanged.

> **Field note**
>
> Read the proposed address and shift against the selected branch. When the AI edit drops a time, restore it before copying the text.

### Related API operations and tools

- [`POST /v1/requisitions/{requisition_id}/ad-preview`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Frequisitions%2F%7Brequisition_id%7D%2Fad-preview)
- [`fori.preview_ad`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.preview_ad)

[Interactive chapter](../../explore.html?lang=en#guide/branch-ad-preview) · [All features](features.md)

<a id="topic-posting-tasks"></a>

## Track publication and manual tasks

<p align="center"><img src="../figures/guide-posting-tasks.svg" alt="Track publication and manual tasks" width="496"></p>

Open an active staffing request as an HQ recruiter. The available publishing methods depend on company accounts, channel configuration and browser companion support.

### Steps

1. Review Where it’s posted for each branch.
2. For guided posting, open My tasks, follow the instructions on the external board and mark the task Done after posting.
3. Use Tomorrow to defer an unfinished task.

### Worked example

Zahra has a manual posting task for the Tabriz branch. The external board saved the ad as a draft and asks for another sign-in.

If access cannot be restored today, defer the task to tomorrow. Mark it done only after the published ad opens at the intended branch address.

### Check the result

Automatic board work requires a compatible paired browser and may pause for sign-in or review. Closing a staffing request stops new applications and creates removal tasks for manual ads.

> **Field note**
>
> Returning from a job board can leave the external ad in draft. Check its published address before marking your Fori task complete.

### Related API operations and tools

- [`GET /v1/tasks`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Ftasks)
- [`POST /v1/tasks/{task_id}/snooze`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Ftasks%2F%7Btask_id%7D%2Fsnooze)
- [`POST /v1/tasks/{task_id}/complete`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Ftasks%2F%7Btask_id%7D%2Fcomplete)
- [`fori.snooze_task`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=write+fori.snooze_task)
- [`fori.complete_task`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=write+fori.complete_task)

[Interactive chapter](../../explore.html?lang=en#guide/posting-tasks) · [All features](features.md)

<a id="topic-resume-application"></a>

## Save and reopen an application

<p align="center"><img src="../figures/guide-resume-application.svg" alt="Save and reopen an application" width="496"></p>

Open the hiring link for the branch you want. Check the role, address and shifts. Choose Apply in two minutes and enter a mobile number you can use again.

### Steps

1. Request a code and confirm it.
2. To receive a return link by text, select that option before requesting the code.
3. Fill in your name, branches and shifts, choose Save draft, and keep the return link private.
4. The seven days start when you open the application session.

### Worked example

You can work mornings at the east branch but need to check your Friday availability. Save the morning shift, then return on a different device with the same phone number.

Before phone verification, the link reveals no saved answers. After verification, check the selected branch and shift. The API returns private answers only with a matching X-Fori-Verification proof. Keep that proof out of links and logs.

### Check the result

Open the link again and verify the same number if prompted. Review your saved answers, finish the required questions and choose Send application only when ready. If the link has expired or the vacancy closed, check your applicant portal before starting over.

> **Field note**
>
> Saving again leaves the original expiry in place. A saved draft still needs a separate submission.

### Related API operations and tools

- [`POST /v1/public/otp`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fpublic%2Fotp)
- [`POST /v1/public/otp/verify`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fpublic%2Fotp%2Fverify)
- [`POST /v1/public/apply-sessions`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fpublic%2Fapply-sessions)
- [`PATCH /v1/public/apply-sessions/{session_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=patch+%2Fv1%2Fpublic%2Fapply-sessions%2F%7Bsession_id%7D)
- [`GET /v1/public/apply-sessions/{session_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fpublic%2Fapply-sessions%2F%7Bsession_id%7D)

[Interactive chapter](../../explore.html?lang=en#guide/resume-application) · [All features](features.md)

<a id="topic-staffing-gaps"></a>

## Find understaffed branches

<p align="center"><img src="../figures/guide-staffing-gaps.svg" alt="Find understaffed branches" width="496"></p>

Open Staffing board with access to open jobs. Each column or row represents a branch or job you have access to.

### Steps

1. Choose Only short and compare filled seats with each branch’s allocation.
2. Inspect the applicant count, deadline and free interview seats for the role.
3. Check Reports to see where applications drop off across the funnel.

### Worked example

The port branch needs six loaders. Two have started and just three applicants remain in progress. No interview seats are free.

Four vacancies exceed the three people in progress, so the branch is short. Check interviewer availability before spending on another ad.

### Check the result

Thin means there are fewer people in progress than vacant seats. On track means there are enough people in progress, even though positions are still open. These views show counts without applicant identities.

> **Field note**
>
> Many applicants and no free interview slots point to a scheduling problem. Check available interviewers before opening another ad.

### Related API operations and tools

- [`GET /v1/staffing`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fstaffing)
- [`GET /v1/reports/funnel`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Freports%2Ffunnel)
- [`GET /v1/slots`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fslots)
- [`fori.get_staffing_board`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_staffing_board)
- [`fori.get_branch_funnel`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_branch_funnel)

[Interactive chapter](../../explore.html?lang=en#guide/staffing-gaps) · [All features](features.md)

<a id="topic-saved-applicant-views"></a>

## Save a private applicant view

<p align="center"><img src="../figures/guide-saved-applicant-views.svg" alt="Save a private applicant view" width="496"></p>

Open Applicants as a signed-in team member with access to the relevant branch. Saved views belong to your account.

### Steps

1. Search a first name or select a status such as Interviewed.
2. Choose ad order or newest first.
3. Select Save this view, enter a name and confirm.

### Worked example

Mina clears an old name search, selects Interviewed, sorts newest first and saves “Interviewed · newest” for her own use.

After reload, the bookmark should restore the status and order with a blank name filter. Newly interviewed people may now appear at the top.

### Check the result

Use its bookmark to reapply the stored filters after a reload. New matching records can appear. Deleting the private view removes the bookmark and leaves the applications in place.

> **Field note**
>
> Give the view a name that includes its status and order, such as “Interviewed · newest”. Clear a previous name query before saving a wider view.

### Related API operations and tools

- [`GET /v1/applications`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fapplications)
- [`POST /v1/saved-views`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fsaved-views)
- [`GET /v1/saved-views`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fsaved-views)
- [`fori.save_view`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=write+fori.save_view)
- [`fori.list_saved_views`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_saved_views)

[Interactive chapter](../../explore.html?lang=en#guide/saved-applicant-views) · [All features](features.md)

<a id="topic-shift-follow-up"></a>

## Plan shift follow-up

<p align="center"><img src="../figures/guide-shift-follow-up.svg" alt="Plan shift follow-up" width="496"></p>

In Applicants, open the work plan for the filtered list. Branch staff see only records they have access to on the current page.

### Steps

1. Choose priority items to find interviews in the next 24 hours, past appointments and pending decisions.
2. Use the branch and last phone digits to distinguish similar names.
3. Open the record or copy counts for the next shift.

### Worked example

The day lead sees three upcoming interviews and one pending decision on the current page. She prepares a handover for the night lead.

The copied counts should include the two action totals and omit names and phone numbers. The night lead checks the decision in the actual application.

### Check the result

Review marks clear on reload or Restore. Copy counts only omits names and phone numbers. To change a booking or record a decision, open the underlying record.

> **Field note**
>
> An appointment just before a shift change may already have happened. Check attendance in the record before calling the applicant.

### Related API operations and tools

- [`GET /v1/applications`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fapplications)
- [`GET /v1/applications/{application_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fapplications%2F%7Bapplication_id%7D)
- [`fori.list_applications`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_applications)
- [`fori.get_application`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_application)

[Interactive chapter](../../explore.html?lang=en#guide/shift-follow-up) · [All features](features.md)

<a id="topic-branch-calls"></a>

## Complete a branch follow-up

<p align="center"><img src="../figures/guide-branch-calls.svg" alt="Complete a branch follow-up" width="496"></p>

Open Today as a manager with access to the branch. Choose a branch, shift and interview type. Shift times follow Tehran time.

### Steps

1. Filter for calls due and open a slot.
2. Select Prepare call to get a dial link for one minute.
3. Mark the follow-up complete only after reaching the person.
4. Escape cancels the confirmation and returns focus to the action.

### Worked example

The store manager opens a call for a 3 pm interview in Tehran. An interruption lasts two minutes before she can dial.

The one-minute dial link has expired. Check whether another manager already reached the person before preparing a new call. Leave attendance unchanged.

### Check the result

Completing the task clears the call flag without changing attendance or the booking. Back to today’s queue restores the filters and focuses your last position in this tab.

> **Field note**
>
> An expired dial link needs a fresh preparation. Return to the same appointment and make sure another teammate has yet to reach the applicant.

### Related API operations and tools

- [`GET /v1/slots/{slot_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fslots%2F%7Bslot_id%7D)
- [`POST /v1/applications/{application_id}/call`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fapplications%2F%7Bapplication_id%7D%2Fcall)
- [`fori.list_slots`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_slots)

[Interactive chapter](../../explore.html?lang=en#guide/branch-calls) · [All features](features.md)

<a id="topic-reserve-interview"></a>

## Book an interview and recover a lost confirmation

<p align="center"><img src="../figures/guide-reserve-interview.svg" alt="Book an interview and recover a lost confirmation" width="496"></p>

Use the applicant portal link for an eligible branch. Check the local start time, address and available seats. Availability can change while the page is open.

### Steps

1. Choose Book once.
2. Fori holds a seat for up to ten minutes and requests confirmation.
3. If the page loses its connection, choose Refresh booking status.
4. If the portal still shows the hold, choose Finish this booking to continue that same attempt.

### Worked example

Two applicants choose the last seat for Thursday morning. One receives a hold. The other can choose a different time without submitting another application.

Refresh once and match the reference to the original time. API clients send the slot ID first and the returned hold token second. Give each step its own Idempotency-Key and reuse that key only to replay the identical step.

### Check the result

Look for the booking reference and the correct branch and time. Keep your check-in code private until you arrive. If the seat is gone, review the offered alternatives or join the branch waitlist. A place on the waitlist does not reserve a seat.

> **Field note**
>
> The hold expires. Check the existing booking before choosing another time or opening the same form on another device.

### Related API operations and tools

- [`GET /v1/public/applications/{token}/slots`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fpublic%2Fapplications%2F%7Btoken%7D%2Fslots)
- [`POST /v1/public/applications/{token}/bookings`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fpublic%2Fapplications%2F%7Btoken%7D%2Fbookings)
- [`GET /v1/public/bookings/{token}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fpublic%2Fbookings%2F%7Btoken%7D)
- [`POST /v1/public/applications/{token}/waitlist`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fpublic%2Fapplications%2F%7Btoken%7D%2Fwaitlist)

[Interactive chapter](../../explore.html?lang=en#guide/reserve-interview) · [All features](features.md)

<a id="topic-interview-attendance"></a>

## Check in for an interview

<p align="center"><img src="../figures/guide-interview-attendance.svg" alt="Check in for an interview" width="496"></p>

Open Today, then select the branch’s interview slot. You need attendance access and a booked or confirmed applicant.

### Steps

1. Enter the four-digit code from the applicant’s text or scan the QR on their phone.
2. If the camera is unavailable, verify the person in the list and choose Arrived.
3. Check the updated status.

### Worked example

Two people named Ali have bookings at Tajrish, one at 9 am and one at 11 am. The earlier visitor shows the code in his message.

Use the four-digit code in the 9 am slot. Verify that only that booking changes to Arrived and that the 11 am appointment remains booked.

### Check the result

After the slot starts, mark an absent applicant as a no-show if appropriate. For an incorrect check-in, use Undo when offered. Walk-ins do not have this undo action.

> **Field note**
>
> If a code fails, check today’s branch and time before using the manual arrival control. Two different appointments can share a name.

### Related API operations and tools

- [`GET /v1/slots/{slot_id}/attendance`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fslots%2F%7Bslot_id%7D%2Fattendance)
- [`POST /v1/slots/{slot_id}/check-in`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fslots%2F%7Bslot_id%7D%2Fcheck-in)
- [`fori.get_attendance`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_attendance)

[Interactive chapter](../../explore.html?lang=en#guide/interview-attendance) · [All features](features.md)

<a id="topic-applicant-decisions"></a>

## Record an interview decision

<p align="center"><img src="../figures/guide-applicant-decisions.svg" alt="Record an interview decision" width="496"></p>

Open Applicants and select an interviewed, trial or on-hold application. The branch manager needs decision access for the applicant’s branch.

### Steps

1. Check preferred branches, shifts and booking history.
2. Add a note, then choose Offer, Trial shift, Hold or Reject.
3. For a rejection, record the reason and review the confirmation carefully.

### Worked example

Reza can work evenings only. The manager has a morning opening, and a second branch on Reza’s list may have an evening position.

Record the shift constraint and choose Hold while checking the second branch. The application should show the reason without a rejection or offer being issued.

### Check the result

An offer creates a draft in Offers. A rejection message requires confirmation and follows the configured delay. For an eligible recent decision, use the ten-minute Undo action.

> **Field note**
>
> When a shift conflicts with a preference, check the other available branches first. Record the actual reason so the next reviewer can follow the decision.

### Related API operations and tools

- [`GET /v1/applications/{application_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fapplications%2F%7Bapplication_id%7D)
- [`POST /v1/applications/{application_id}/notes`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fapplications%2F%7Bapplication_id%7D%2Fnotes)
- [`POST /v1/applications/{application_id}/decisions`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fapplications%2F%7Bapplication_id%7D%2Fdecisions)
- [`fori.add_application_note`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=write+fori.add_application_note)
- [`fori.decide_application`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=critical+fori.decide_application)

[Interactive chapter](../../explore.html?lang=en#guide/applicant-decisions) · [All features](features.md)

<a id="topic-kadr-referral"></a>

## Refer a consenting applicant to Kadr

<p align="center"><img src="../figures/guide-kadr-referral.svg" alt="Refer a consenting applicant to Kadr" width="496"></p>

In Applicants, an HQ recruiter opens an eligible record. Kadr must be connected and the applicant’s permission for other roles must be current.

### Steps

1. Find Refer to Kadr.
2. Review the consent notice, choose an open or paused job in the same organization and check who receives it.
3. Choose Send to Kadr once.

### Worked example

With current permission for other roles, the HQ recruiter searches Kadr for a Warehouse Lead opening for Ava. Two similar titles appear.

Match the receiving team and job before sharing Ava’s name and phone. Reload the application and check the saved confirmation before considering a second transfer.

### Check the result

The referral shares the applicant’s name and phone for that role. Check the saved confirmation after reload. If the control is missing, check consent, application status, previous transfer and your permissions.

> **Field note**
>
> A role can be paused while it still accepts referrals from your team. Verify the receiving recruiter expects the handoff before submitting.

### Related API operations and tools

- [`GET /v1/applications/{application_id}/kadr-job-search`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fapplications%2F%7Bapplication_id%7D%2Fkadr-job-search)
- [`POST /v1/applications/{application_id}/kadr-transfer`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fapplications%2F%7Bapplication_id%7D%2Fkadr-transfer)
- [`GET /v1/applications/{application_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fapplications%2F%7Bapplication_id%7D)
- [`fori.search_kadr_jobs`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.search_kadr_jobs)
- [`fori.propose_kadr_transfer`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=outward+fori.propose_kadr_transfer)

[Interactive chapter](../../explore.html?lang=en#guide/kadr-referral) · [All features](features.md)

<a id="topic-offers-and-starts"></a>

## Send offers and confirm day one

<p align="center"><img src="../figures/guide-offers-and-starts.svg" alt="Send offers and confirm day one" width="496"></p>

Open Offers as an authorized branch manager or HQ sender. Ready to send lists drafts created by offer decisions under your organization’s policy.

### Steps

1. Verify the branch, role, shift, pay and start date for each person.
2. Tick only the intended recipients and check the count before sending.
3. For accepted offers, record Started or Did not start when the start date arrives.

### Worked example

Two applicants accepted offers at the mall branch for Wednesday. Only Samira appears on the branch roster that morning.

Confirm Samira’s start. Verify the second person’s absence before recording Did not start, then check the resulting vacancy review task.

### Check the result

Confirmation queues the selected messages for delivery. More than 20 offers require additional one-time verification. A missed start creates a task to review reopening the vacancy.

> **Field note**
>
> Acceptance and attendance are separate events. On the agreed date check the branch roster before recording whether the person started.

### Related API operations and tools

- [`GET /v1/offers`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Foffers)
- [`POST /v1/offers/{offer_id}/confirm-start`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Foffers%2F%7Boffer_id%7D%2Fconfirm-start)
- [`POST /v1/offers/{offer_id}/no-start`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Foffers%2F%7Boffer_id%7D%2Fno-start)
- [`fori.list_offers`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_offers)
- [`fori.list_tasks`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.list_tasks)

[Interactive chapter](../../explore.html?lang=en#guide/offers-and-starts) · [All features](features.md)

<a id="topic-offer-review"></a>

## Review agent-drafted offers

<p align="center"><img src="../figures/guide-offer-review.svg" alt="Review agent-drafted offers" width="496"></p>

Open the pending send request with permission to send offers for every affected branch. The assistant can prepare drafts and request review. Only an authorized person can approve sending.

### Steps

1. Read each applicant's message, terms, consent notice and available delivery channels.
2. A placeholder marks where the private link will appear.
3. Use Tab to reach each recipient and Space to mark each reviewed message.

### Worked example

A two-person batch lists Nika’s pay per hour and Ladan’s per month. The reviewer spots a monthly figure beside the hourly label.

Stop the send and correct the affected terms. Each authorized reviewer must read both revised messages before confirming. A queued message still needs delivery confirmation.

### Check the result

All recipients must be reviewed before confirmation. If terms or permissions change, reload and review again. Confirmation queues eligible deliveries. A queued delivery does not confirm that someone received it.

> **Field note**
>
> Check each recipient’s pay period alongside the amount. If a reviewer edited the terms, send the corrected version through review again.

### Related API operations and tools

- [`GET /v1/offer-batches/{batch_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Foffer-batches%2F%7Bbatch_id%7D)
- [`GET /v1/offers/{offer_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Foffers%2F%7Boffer_id%7D)
- [`fori.get_offer_batch`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_offer_batch)
- [`fori.get_offer`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_offer)

[Interactive chapter](../../explore.html?lang=en#guide/offer-review) · [All features](features.md)

<a id="topic-action-review"></a>

## Review high-impact assistant actions

<p align="center"><img src="../figures/guide-action-review.svg" alt="Review high-impact assistant actions" width="496"></p>

For local assistant approvals, identify two different owners or administrators with the required permission. The requester and tracked authors or editors of the affected record must stay out of the vote.

### Steps

1. Check the branch, role, recipients and proposed change.
2. Publishing, changes to openings and allocations, offer actions, recording starts, transfers to Kadr and final applicant decisions need two reviewers.
3. Record one review and verify the action still waits.
4. The second authorized reviewer must independently check the same version.

### Worked example

Kian edited a staffing request and asked the assistant to publish it. Two other eligible administrators, Shadi and Amin, review the exact request.

After Shadi’s approval, the request should remain pending with one vote. Kian cannot supply the second. If the allocation changes before Amin votes, request a fresh review.

### Check the result

A refusal in Core stops the action. A Core approval cannot skip a required pair of local reviews. If the source changes, reload it and submit a new request. Ordinary holds, invitations to book and requests for documents use the normal action policy.

> **Field note**
>
> Two sessions for one manager count as one person. Find a different eligible reviewer who did not edit the request.

### Related API operations and tools

- [`GET /v1/agent-actions/{action_id}`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=get+%2Fv1%2Fagent-actions%2F%7Baction_id%7D)
- [`POST /v1/agent-actions/{action_id}/approve`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fagent-actions%2F%7Baction_id%7D%2Fapprove)
- [`POST /v1/agent-actions/{action_id}/reject`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=api&item=post+%2Fv1%2Fagent-actions%2F%7Baction_id%7D%2Freject)
- [`fori.get_agent_action`](../../../apps/manager/public/reference/index.html?lang=en&product=fori&section=tools&item=read+fori.get_agent_action)

[Interactive chapter](../../explore.html?lang=en#guide/action-review) · [All features](features.md)

[Introduction](index.md) · **Features** · [AI agents](agents.md) · [Interfaces](interfaces.md) · [Deployment](deployment.md)
