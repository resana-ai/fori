"""Public API for fori-apply and fori-bot (spec §6 "public"): no staff token, rate limited, OTP
through Core, candidate tokens for everything after the application.

The bot calls the same endpoints with its service token (scope ``fori.public:bot``); verdicts,
capacity and holds are therefore identical on the web and in Bale/Telegram.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials

from fori_api.deps import PlatformDep, PublicDB, get_sessionmaker
from fori_api.domain.tokens import hash_token
from fori_api.errors import Problem, problem_response, problem_responses, render_problem
from fori_api.i18n import request_language
from fori_api.idempotency import IdempotentRoute
from fori_api.models.decisions import DocumentRequest
from fori_api.ratelimit import check, ip_hash
from fori_api.schemas.public import (
    ApplicationResult,
    ApplicationSubmit,
    BeaconIn,
    BookingIn,
    BookingOut,
    ChatIn,
    ChatSessionOut,
    ConfirmIn,
    ContactIn,
    DataRequestIn,
    DeviceIn,
    DeviceOut,
    FixAnswersIn,
    HumanReviewIn,
    MessageIn,
    MoveAnswerIn,
    OfferAnswerIn,
    OtpIn,
    OtpOut,
    OtpVerifyIn,
    OtpVerifyOut,
    PoolIn,
    PortalLinkIn,
    ReplacementAnswerIn,
    ReplacementOut,
    ReportIn,
    RescheduleIn,
    SelfIdIn,
    SessionIn,
    SessionOut,
    SessionPatch,
    SlotOut,
    TransferAnswerIn,
    UploadIn,
    UploadOut,
    WaitlistJoinIn,
    WithdrawIn,
)
from fori_api.security import Principal, bearer, decode_token, principal_from_claims
from fori_api.services import (
    apply,
    documents,
    offers,
    portal,
    privacy,
    replacements,
    scheduling,
    tokens,
)
from fori_api.services.common import global_phone_key

router = APIRouter(prefix="/public", tags=["public"], route_class=IdempotentRoute)

BOT_SCOPE = "fori.public:bot"
# answered where a link or seat hold can run out, or an opening close, before the person acts
GONE = problem_responses(410)


async def bot_principal(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal | None:
    """The fori-bot service may call public endpoints with its service token."""
    if creds is None:
        return None
    principal = principal_from_claims(
        await decode_token(creds.credentials), creds.credentials, None
    )
    if principal.kind != "service" or BOT_SCOPE not in principal.scopes:
        raise Problem(403, "insufficient-scope", "Missing scope", required_scope=BOT_SCOPE)
    return principal


Bot = Annotated[Principal | None, Depends(bot_principal)]
Device = Annotated[str | None, Header(alias="X-Fori-Device", description="Device proof token")]


def _subject(request: Request, bot: Principal | None, token: str | None = None) -> str:
    """Rate-limit key: the candidate token, else the bot's chat (one IP serves every chat of
    the bot), else the client address."""
    if token:
        # A rate counter must never contain a reusable candidate link.
        return f"token:{hash_token(token)}"
    if bot is not None:
        return f"bot:{request.headers.get('x-fori-chat', '-')[:80]}"
    return ip_hash(request)


async def _read_limit(request: Request, response: Response, bot: Bot) -> None:
    await check(request, response, "public_read", _subject(request, bot))


PublicRead = Depends(_read_limit)


async def _write_limit(
    request: Request, response: Response, token: str | None = None, bot: Principal | None = None
) -> None:
    await check(request, response, "public_write", _subject(request, bot, token))


async def _resolve(
    session: PublicDB, token: str, purposes: tuple[str, ...], *, lock: bool = False
) -> tokens.Resolved:
    return await tokens.resolve(session, token, purposes, lock=lock)


async def _require_device(
    session: PublicDB, resolved: tokens.Resolved, device: str | None, bot: Principal | None
) -> None:
    if bot is not None:
        return
    if not await tokens.device_verified(session, resolved.application, device):
        raise Problem(
            403,
            "device-verification-required",
            "Verify this device with an SMS code",
            phone_masked=portal._mask(resolved.applicant),
        )


# Match high-volume booking requests before the remaining public routes.


@router.post(
    "/applications/{token}/bookings",
    summary="slot_id → hold (10 min, hold_token); hold_token → booked",
    responses=GONE,
    response_model=dict[str, Any],
)
async def book(
    token: str,
    body: BookingIn,
    request: Request,
    response: Response,
) -> dict[str, Any] | Response:
    await _write_limit(request, response, token)
    if body.slot_id and not body.hold_token:
        result = await request.app.state.hold_queue.attempt(
            body.slot_id, token, request.scope.get("fori.booking_claim")
        )
        if isinstance(result, Problem):
            return render_problem(
                request, result.status, result.slug, result.title, result.detail, result.extra
            )
        if isinstance(result, Response):
            result.headers.update(response.headers)
            return result
    async with get_sessionmaker(request)() as session, session.begin():
        resolved = await _resolve(session, token, ("portal",), lock=True)
        return await portal.book(
            session,
            request.app.state.platform,
            resolved,
            slot_id=body.slot_id,
            hold_token=body.hold_token,
        )


# --- ads, landings, tracking --------------------------------------------------------------------


@router.get(
    "/openings/{slug}",
    summary="Public ad page of a branch (JobPosting, pay, rules)",
    dependencies=[PublicRead],
)
async def public_opening(
    slug: str, session: PublicDB, platform: PlatformDep, request: Request, response: Response
) -> dict[str, Any]:
    opening = await apply.opening_by_slug(session, slug)
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    response.headers["Vary"] = "Accept-Language"
    return await apply.public_opening(
        session, platform, opening, language=request_language(request)
    )


@router.get(
    "/branches/{public_code}/openings",
    summary="QR landing of a branch: its open ads, else nearby branches",
    dependencies=[PublicRead],
)
async def branch_openings(
    public_code: str, session: PublicDB, response: Response
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=60"
    return await apply.branch_landing(session, public_code)


@router.get(
    "/tracking/{code}",
    summary="Resolve a tracking code (poster, channel, referral) to its ad",
    dependencies=[PublicRead],
    responses=GONE,
)
async def tracking(code: str, session: PublicDB) -> dict[str, Any]:
    return await apply.resolve_tracking(session, code)


@router.post(
    "/events",
    status_code=202,
    response_class=Response,  # a beacon: nothing to read back, so a 202 without a body
    summary="Anonymous funnel beacon (no PII, no cookie)",
)
async def funnel_event(body: BeaconIn, request: Request, session: PublicDB) -> Response:
    if await check(request, None, "beacon", ip_hash(request), silent=True):
        await apply.beacon(
            session,
            kind=body.kind,
            slug=body.slug,
            tracking_code=body.tracking_code,
            step=body.step,
        )
    return Response(status_code=202)


# --- apply sessions -----------------------------------------------------------------------------


def _session_out(row: Any, *, draft: dict[str, Any] | None = None) -> SessionOut:
    return SessionOut(
        id=row.id,
        opening_id=row.opening_id,
        requisition_id=row.requisition_id,
        step=row.step,
        answers_partial=draft or {},
        phone_verified=draft is not None,
        expires_at=row.expires_at,
    )


@router.post("/apply-sessions", status_code=201, summary="Start an apply session")
async def start_session(
    body: SessionIn, request: Request, response: Response, session: PublicDB, bot: Bot
) -> SessionOut:
    await _write_limit(request, response, bot=bot)
    if body.slug:
        opening = await apply.opening_by_slug(session, body.slug)
    elif body.opening_id:
        opening = await apply.opening_by_id(session, body.opening_id)
    else:
        raise Problem(422, "validation-error", "Invalid input", "slug or opening_id is required")
    return _session_out(
        await apply.start_session(
            session, opening=opening, tracking_code=body.tracking_code, channel=body.channel
        )
    )


@router.get(
    "/apply-sessions/{session_id}", summary="Resume an apply session", dependencies=[PublicRead]
)
async def get_session(
    session_id: str,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
    x_fori_verification: Annotated[str | None, Header()] = None,
) -> SessionOut:
    """Return link metadata only unless a current phone verification matches the applicant."""
    response.headers["Cache-Control"] = "private, no-store"
    if not x_fori_verification:
        return _session_out(await apply.apply_session(session, session_id))
    row, _ = await apply.verified_session(session, platform, session_id, x_fori_verification)
    return _session_out(row, draft=await apply.draft_answers(session, row))


@router.patch(
    "/apply-sessions/{session_id}",
    response_model=SessionOut,
    summary="Save a step; answers are kept on the server only after the phone is verified",
)
async def save_session(
    session_id: str,
    body: SessionPatch,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> SessionOut | JSONResponse:
    await _write_limit(request, response)
    response.headers["Cache-Control"] = "private, no-store"
    if not body.otp_verification:
        raise Problem(409, "conflict", "Verify the phone number first")
    row, e164 = await apply.verified_session(
        session, platform, session_id, body.otp_verification, bind=True
    )
    answers = (body.answers_partial or {}).get("answers")
    if isinstance(answers, dict) and answers.get("legal_age_band") == "under_15":
        problem = await apply.discard_under_age(
            session, tenant_id=row.tenant_id, proof_id=body.otp_verification, row=row
        )
        return problem_response(request, problem.status, problem.slug, problem.title)
    if body.step:
        row.step = body.step
    if body.answers_partial is not None:
        await apply.save_answers(session, row, body.answers_partial)
    if body.request_continue_sms:
        await apply.continue_sms(session, platform, row, e164)
    return _session_out(row, draft=await apply.draft_answers(session, row))


# --- OTP ----------------------------------------------------------------------------------------


@router.post("/otp", status_code=201, summary="Send a 5-digit code (rate limited, Iranian mobiles)")
async def send_otp(
    body: OtpIn, request: Request, response: Response, session: PublicDB, platform: PlatformDep
) -> OtpOut:
    e164 = apply.parse_phone(body.phone)
    ip = ip_hash(request)
    if await apply.blocked(session, e164, ip):
        raise Problem(429, "otp-rate-limited", "Too many code requests", retry_after=3600)
    await check(request, response, "otp_ip", ip, slug="otp-rate-limited")
    await check(request, response, "otp_prefix", e164[:6], slug="otp-rate-limited")
    await check(request, response, "otp_phone", global_phone_key(e164), slug="otp-rate-limited")
    return OtpOut(**await apply.send_otp(session, platform, e164=e164, purpose=body.purpose, ip=ip))


@router.post("/otp/verify", summary="Verify the code; returns a single-use proof (otv_…)")
async def verify_otp(
    body: OtpVerifyIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> OtpVerifyOut:
    await _write_limit(request, response)
    return OtpVerifyOut(
        **await apply.verify_otp(session, platform, otp_id=body.otp_id, code=body.code)
    )


@router.post(
    "/otp/contact",
    summary="fori-bot: the messenger confirmed the shared contact is the user's own number",
)
async def contact_verification(body: ContactIn, session: PublicDB, bot: Bot) -> OtpVerifyOut:
    if bot is None:
        raise Problem(401, "unauthenticated", "Authentication required")
    e164 = apply.parse_phone(body.phone)
    return OtpVerifyOut(
        **await apply.channel_verification(
            session, channel=body.channel, chat_id=body.chat_id, e164=e164
        )
    )


@router.post(
    "/channels/session",
    summary="fori-bot: the portal token of the latest application started from this chat",
)
async def chat_session(body: ChatIn, session: PublicDB, bot: Bot) -> ChatSessionOut:
    if bot is None:
        raise Problem(401, "unauthenticated", "Authentication required")
    found = await portal.chat_application(session, body.channel, body.chat_id)
    if found is None:
        raise Problem(404, "not-found", "No application from this chat")
    application, token = found
    return ChatSessionOut(
        candidate_token=token, application_id=application.id, status=application.status
    )


@router.post(
    "/channels/stop",
    summary="fori-bot: /stop — no more messages in this messenger (SMS keeps working)",
)
async def chat_stop(body: ChatIn, session: PublicDB, bot: Bot) -> dict[str, Any]:
    if bot is None:
        raise Problem(401, "unauthenticated", "Authentication required")
    stopped = await portal.stop_chat(session, body.channel, body.chat_id)
    return {"stopped": stopped}


# --- applications -------------------------------------------------------------------------------


@router.post(
    "/applications",
    status_code=201,
    summary="Submit: instant verdict per branch and free slots (Idempotency-Key required)",
    response_model=ApplicationResult,
    responses=GONE,
)
async def submit_application(
    body: ApplicationSubmit,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
    bot: Bot,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> ApplicationResult | JSONResponse:
    if not idempotency_key:
        raise Problem(400, "bad-request", "Idempotency-Key header required")
    await _write_limit(request, response, bot=bot)
    try:
        return ApplicationResult(**await apply.submit(session, platform, body))
    except Problem as problem:
        if problem.slug not in ("already-applied", "under-legal-age"):
            raise
        # Commit the existing portal link or the minimum-age cleanup and anonymous count.
        return problem_response(
            request, problem.status, problem.slug, problem.title, problem.detail, **problem.extra
        )


@router.patch(
    "/applications/{token}",
    summary="Fix my answers (once) and run the rules again",
)
async def fix_answers(
    token: str, body: FixAnswersIn, request: Request, response: Response, session: PublicDB
) -> ApplicationResult:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",), lock=True)
    requisition = await apply.fix_answers(
        session,
        resolved.application,
        resolved.applicant,
        branch_prefs=body.branch_prefs,
        shift_availability=body.shift_availability,
        answers=body.answers,
    )
    return ApplicationResult(
        **await apply.result_view(
            session, resolved.application, resolved.applicant, requisition, token
        )
    )


@router.get(
    "/applications/{token}/slots",
    summary="Free slots in the branches where the application is eligible",
    dependencies=[PublicRead],
)
async def free_slots(
    token: str,
    session: PublicDB,
    kind: Annotated[str, Query(pattern="^(group_interview|trial_shift)$")] = "group_interview",
    branch_id: str | None = None,
) -> list[SlotOut]:
    resolved = await _resolve(session, token, ("portal", "confirm"))
    application = resolved.application
    branches = (
        list(application.branch_prefs)
        if kind == "trial_shift"
        else scheduling.eligible_branch_ids(application)
    )
    if branch_id:
        branches = [b for b in branches if b == branch_id]
    if kind == "group_interview":
        branches = await scheduling.interview_branches(session, application, branches)
    return [
        SlotOut(**s)
        for s in await scheduling.free_slots(
            session,
            branch_ids=branches,
            young_worker=resolved.applicant.legal_age_band == "young_worker",
            kind=kind,
            limit=20,
        )
    ]


@router.post("/applications/{token}/waitlist", status_code=201, summary="Join a branch's waitlist")
async def join_waitlist(
    token: str, body: WaitlistJoinIn, request: Request, response: Response, session: PublicDB
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",), lock=True)
    return await portal.join_waitlist(session, resolved, body.branch_id, body.kind)


@router.put("/applications/{token}/pool", summary="«Tell me about the next opening» (12 months)")
async def pool(
    token: str, body: PoolIn, request: Request, response: Response, session: PublicDB
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",))
    return await portal.set_pool(session, resolved, body.opt_in)


@router.post(
    "/applications/{token}/self-id",
    status_code=201,
    summary="Voluntary self-identification, separate from the application (fairness only)",
)
async def self_id(
    token: str, body: SelfIdIn, request: Request, response: Response, session: PublicDB
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",))
    return await portal.self_id(session, resolved, body.model_dump())


@router.post(
    "/applications/{token}/human-review", status_code=201, summary="Ask for a human review"
)
async def human_review(
    token: str,
    body: HumanReviewIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",), lock=True)
    return await portal.human_review(session, platform, resolved, body.reason)


@router.post("/applications/{token}/withdraw", summary="Withdraw (any time; bookings are freed)")
async def withdraw(
    token: str,
    body: WithdrawIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",), lock=True)
    await portal.withdraw(session, platform, resolved.application, body.reason)
    return {"application_id": resolved.application.id, "status": resolved.application.status}


@router.post(
    "/applications/{token}/data-request",
    summary="Export or erase my data (the same phone must confirm with a code)",
)
async def data_request(
    token: str,
    body: DataRequestIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",), lock=True)
    await portal.same_phone(session, resolved, body.otp_verification)
    if body.kind == "export":
        return {
            "kind": "export",
            "data": await privacy.export_applicant(session, resolved.applicant),
        }
    await privacy.erase_applicant(session, platform, resolved.applicant, reason="data_request")
    return {"kind": "erase", "status": "completed"}


@router.post(
    "/applications/{token}/messages",
    status_code=201,
    summary="«Talk to a person»: a thread in the branch inbox",
)
async def message(
    token: str,
    body: MessageIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",))
    return await portal.message(
        session, platform, resolved.application, body.text, body.channel, body.from_voice
    )


@router.post(
    "/applications/{token}/transfer",
    summary="Accept or decline a proposed transfer",
    responses=GONE,
)
async def answer_transfer(
    token: str,
    body: TransferAnswerIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal",), lock=True)
    return await portal.answer_transfer(session, platform, resolved, body.accept)


# --- bookings by token --------------------------------------------------------------------------


@router.get("/bookings/{token}", summary="My booking", dependencies=[PublicRead])
async def get_booking(token: str, session: PublicDB) -> BookingOut:
    resolved = await _resolve(session, token, ("confirm", "portal", "move"))
    booking = await portal.booking_for(session, resolved, lock=False)
    return BookingOut(**await scheduling.booking_view(session, booking, resolved.application))


@router.post(
    "/bookings/{token}/confirm",
    summary="The 24-hour check: coming, not coming (seat freed) or show reschedule options",
)
async def confirm_booking(
    token: str,
    body: ConfirmIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("confirm", "portal"), lock=True)
    return await portal.answer_confirmation(session, platform, resolved, body.answer)


@router.post(
    "/bookings/{token}/reschedule", summary="Move my booking (at most 2 times)", responses=GONE
)
async def reschedule(
    token: str,
    body: RescheduleIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> BookingOut:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("confirm", "portal"), lock=True)
    return BookingOut(**await portal.reschedule(session, platform, resolved, body.slot_id))


@router.post("/bookings/{token}/cancel", summary="Cancel my booking (any time)")
async def cancel_my_booking(
    token: str, request: Request, response: Response, session: PublicDB, platform: PlatformDep
) -> BookingOut:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("confirm", "portal"), lock=True)
    return BookingOut(**await portal.cancel(session, platform, resolved))


@router.post(
    "/bookings/{token}/move",
    summary="Accept or decline the branch's proposed new time",
    responses=GONE,
)
async def answer_move(
    token: str,
    body: MoveAnswerIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> BookingOut:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("move", "portal"), lock=True)
    return BookingOut(**await portal.answer_move(session, platform, resolved, body.accept))


@router.get(
    "/bookings/{token}/qr", summary="Signed one-day QR for check-in", dependencies=[PublicRead]
)
async def checkin_qr(token: str, session: PublicDB) -> dict[str, Any]:
    resolved = await _resolve(session, token, ("confirm", "portal"))
    return await portal.checkin_qr(session, resolved)


# --- waitlist -----------------------------------------------------------------------------------


@router.post(
    "/waitlist/{token}/accept", summary="Take the freed seat held for me (30 min)", responses=GONE
)
async def accept_waitlist(
    token: str, request: Request, response: Response, session: PublicDB, platform: PlatformDep
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("waitlist", "portal"), lock=True)
    return await portal.answer_waitlist(session, platform, resolved, True)


@router.post(
    "/waitlist/{token}/decline", summary="Pass on the freed seat (I stay in line)", responses=GONE
)
async def decline_waitlist(
    token: str, request: Request, response: Response, session: PublicDB, platform: PlatformDep
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("waitlist", "portal"), lock=True)
    return await portal.answer_waitlist(session, platform, resolved, False)


# --- documents and offers (device-verified) -----------------------------------------------------


async def _document_request(session: PublicDB, resolved: tokens.Resolved) -> DocumentRequest:
    from sqlalchemy import select

    if resolved.token.purpose == "documents" and resolved.ref_id:
        row = await session.get(DocumentRequest, resolved.ref_id, with_for_update=True)
    else:
        row = await session.scalar(
            select(DocumentRequest)
            .where(
                DocumentRequest.application_id == resolved.application.id,
                DocumentRequest.status == "open",
            )
            .with_for_update()
        )
    if row is None or row.application_id != resolved.application.id:
        raise Problem(404, "not-found", "No document request")
    return row


@router.get(
    "/document-requests/{token}",
    summary="Documents to send and their status (new device: verify with a code first)",
    dependencies=[PublicRead],
)
async def get_documents(
    token: str, session: PublicDB, device: Device = None, bot: Bot = None
) -> dict[str, Any]:
    resolved = await _resolve(session, token, ("documents", "portal"))
    await _require_device(session, resolved, device, bot)
    row = await _document_request(session, resolved)
    view = documents.view(row, staff=False)
    view["branch_name"] = await documents.branch_name(session, row.branch_id)
    view["title"] = await portal.opening_title(session, resolved.application)
    return view


@router.post(
    "/document-requests/{token}/files",
    status_code=201,
    summary="Upload URL for one file of one document (Core files; scanned before review)",
)
async def upload_document(
    token: str,
    body: UploadIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
    device: Device = None,
    bot: Bot = None,
) -> UploadOut:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("documents", "portal"))
    await _require_device(session, resolved, device, bot)
    row = await _document_request(session, resolved)
    return UploadOut(
        **await documents.create_upload(
            session,
            platform,
            row=row,
            item_id=body.item_id,
            filename=body.filename,
            content_type=body.content_type,
            size=body.size,
        )
    )


@router.get(
    "/offers/{token}",
    summary="My job offer (new device: verify with a code first)",
    dependencies=[PublicRead],
)
async def get_my_offer(
    token: str, session: PublicDB, device: Device = None, bot: Bot = None
) -> dict[str, Any]:
    resolved = await _resolve(session, token, ("offer", "portal"))
    await _require_device(session, resolved, device, bot)
    offer = await offers.resolve_offer(session, resolved)
    return await offers.view(session, offer, staff=False)


@router.post("/offers/{token}/accept", summary="Accept the offer (one tap)", responses=GONE)
async def accept_offer(
    token: str,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
    device: Device = None,
    bot: Bot = None,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("offer", "portal"), lock=True)
    await _require_device(session, resolved, device, bot)
    offer = await offers.resolve_offer(session, resolved)
    result = await offers.accept(session, platform, offer)
    await scheduling.flush_staff_notes(session, platform, resolved.tenant_id)
    return result


@router.post("/offers/{token}/decline", summary="Decline the offer (reason optional)")
async def decline_offer(
    token: str,
    body: OfferAnswerIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
    device: Device = None,
    bot: Bot = None,
) -> dict[str, Any]:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("offer", "portal"), lock=True)
    await _require_device(session, resolved, device, bot)
    offer = await offers.resolve_offer(session, resolved)
    result = await offers.decline(session, offer, body.reason)
    await scheduling.flush_staff_notes(session, platform, resolved.tenant_id)
    return result


@router.get(
    "/replacements/{token}",
    summary="A free seat I was asked to take",
    dependencies=[PublicRead],
)
async def get_my_replacement(token: str, session: PublicDB) -> ReplacementOut:
    resolved = await _resolve(session, token, ("replace",))
    row, invite = await replacements.resolve(session, resolved)
    return ReplacementOut(**await replacements.public_view(session, row, invite))


@router.post(
    "/replacements/{token}/answer",
    summary="Take the free seat, or say no; the first yes takes it",
    responses=GONE,
)
async def answer_replacement(
    token: str,
    body: ReplacementAnswerIn,
    request: Request,
    response: Response,
    session: PublicDB,
    platform: PlatformDep,
) -> ReplacementOut:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("replace",), lock=True)
    row, invite = await replacements.resolve(session, resolved, lock=True)
    await replacements.answer(session, row, invite, resolved.application, yes=body.yes)
    await scheduling.flush_staff_notes(session, platform, resolved.tenant_id)
    return ReplacementOut(**await replacements.public_view(session, row, invite))


# --- portal, devices, reports -------------------------------------------------------------------


@router.get(
    "/me/{token}", summary="Applicant portal data (magic link, 30 days)", dependencies=[PublicRead]
)
async def me(token: str, session: PublicDB, request: Request, response: Response) -> dict[str, Any]:
    resolved = await _resolve(session, token, ("portal",))
    response.headers["Vary"] = "Accept-Language"
    return await portal.portal(session, resolved, language=request_language(request))


@router.post("/me/link", status_code=202, summary="Send a fresh portal link to a verified phone")
async def portal_link(
    body: PortalLinkIn, request: Request, response: Response, session: PublicDB
) -> dict[str, Any]:
    await _write_limit(request, response)
    await portal.portal_links(session, body.otp_verification)
    return {"status": "sent"}


@router.post(
    "/device-verifications",
    status_code=201,
    summary="Prove this device belongs to the applicant (needed for documents and offers)",
)
async def device_verification(
    body: DeviceIn,
    request: Request,
    response: Response,
    session: PublicDB,
    token: Annotated[str, Query(min_length=16, max_length=16)],
) -> DeviceOut:
    await _write_limit(request, response, token)
    resolved = await _resolve(session, token, ("portal", "documents", "offer"))
    return DeviceOut(**await portal.device(session, resolved, body.otp_verification))


@router.post("/reports", status_code=201, summary="Report a suspicious ad (Resana reviews it)")
async def report(
    body: ReportIn, request: Request, response: Response, session: PublicDB, platform: PlatformDep
) -> dict[str, Any]:
    await _write_limit(request, response)
    return await portal.report(
        session,
        platform,
        slug=body.slug,
        opening_id=body.opening_id,
        reason=body.reason,
        details=body.details,
        verification_id=body.otp_verification,
    )
