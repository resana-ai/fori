"""The public apply flow (spec §2 s2, §3 "light web apply", §6 public API): ad pages, QR
landings, tracking codes, apply sessions, OTP, submission with instant verdicts and slots.

Every handler here starts with no organisation: it resolves the opening (slug, tracking code,
branch code) or the requisition across tenants, then binds that organisation for the rest of the
transaction. The web app and the bot call the same endpoints, so verdicts, capacity and holds are
identical in both.
"""

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from fori_api import clock
from fori_api.domain import statuses
from fori_api.domain.display import day_month
from fori_api.domain.rules import DOCUMENT_TYPES, EXPERIENCE_BANDS, english_rule_text
from fori_api.domain.text import EMPLOYMENT_FA
from fori_api.errors import Problem
from fori_api.ids import new_id
from fori_api.models.candidates import (
    Applicant,
    Application,
    ApplySession,
    OtpChallenge,
    OtpVerification,
    ReferralInvite,
)
from fori_api.models.hiring import Opening, Publication, Requisition
from fori_api.models.org import Branch, ReferenceConfig
from fori_api.models.scheduling import Booking, Slot
from fori_api.models.work import FunnelEvent
from fori_api.platform import Platform
from fori_api.schemas.public import AnswerIn, ApplicationSubmit, SourceIn
from fori_api.services import (
    config,
    distribution,
    installs,
    messaging,
    requisitions,
    scheduling,
    screening,
    tokens,
    tombstones,
)
from fori_api.services.common import (
    bind_tenant,
    cipher,
    find_across_tenants,
    global_phone_key,
    phone_keys,
)
from fori_api.services.events import publish
from fori_api.services.lifecycle import set_status
from fori_api.settings import get_settings
from fori_common.persian import normalize_text, to_latin_digits
from fori_common.phone import is_iranian_mobile, mask_phone, normalize_phone

OTP_TTL = timedelta(minutes=2)
VERIFICATION_TTL = timedelta(minutes=30)
SESSION_TTL = timedelta(days=7)
NOTICE_VERSION = "fori-notice-1405-11"
EMPLOYMENT_SCHEMA = {
    "full_time": "FULL_TIME",
    "part_time": "PART_TIME",
    "seasonal": "TEMPORARY",
    "temporary": "TEMPORARY",
}
PERIOD_SCHEMA = {"hourly": "HOUR", "daily": "DAY", "monthly": "MONTH"}


def apply_url(path: str) -> str:
    return f"{str(get_settings().apply_url).rstrip('/')}{path}"


# --- resolving public handles -------------------------------------------------------------------


async def opening_by_slug(session: AsyncSession, slug: str) -> Opening:
    opening = await find_across_tenants(session, select(Opening).where(Opening.slug == slug))
    if opening is None:
        raise Problem(404, "not-found", "Not found")
    await bind_tenant(session, opening.tenant_id)
    return opening


async def opening_by_id(session: AsyncSession, opening_id: str) -> Opening:
    opening = await find_across_tenants(session, select(Opening).where(Opening.id == opening_id))
    if opening is None:
        raise Problem(404, "not-found", "Not found")
    await bind_tenant(session, opening.tenant_id)
    return opening


async def resolve_tracking(session: AsyncSession, code: str) -> dict[str, Any]:
    """A tracking code from a channel, a poster or a referral link → its opening."""
    code = code.strip().lower()
    publication = await find_across_tenants(
        session, select(Publication).where(Publication.tracking_code == code)
    )
    if publication is not None:
        await bind_tenant(session, publication.tenant_id)
        opening = await session.get(Opening, publication.opening_id)
        if opening is None:
            raise Problem(404, "not-found", "Not found")
        return {
            "slug": opening.slug,
            "opening_id": opening.id,
            "requisition_id": opening.requisition_id,
            "publication_id": publication.id,
            "channel": publication.channel,
            "mode": publication.mode,
            "tracking_code": code,
        }
    invite = await find_across_tenants(
        session, select(ReferralInvite).where(ReferralInvite.tracking_code == code)
    )
    if invite is None:
        raise Problem(404, "not-found", "Not found")
    await bind_tenant(session, invite.tenant_id)
    opening = await session.scalar(
        select(Opening)
        .where(
            Opening.requisition_id == invite.requisition_id,
            Opening.status == "open",
            *([Opening.branch_id == invite.branch_id] if invite.branch_id else []),
        )
        .order_by(Opening.created_at)
    )
    if opening is None:
        raise Problem(410, "opening-closed", "This opening is closed")
    return {
        "slug": opening.slug,
        "opening_id": opening.id,
        "requisition_id": opening.requisition_id,
        "publication_id": None,
        "channel": "referral",
        "mode": "referral",
        "tracking_code": code,
    }


def public_status(opening: Opening, requisition: Requisition) -> str:
    if opening.suspended:
        return "closed"
    if opening.status == "open" and requisition.status == "open":
        return "open"
    if opening.status == "paused" or requisition.status == "paused":
        return "paused"
    return "closed"


async def questions(session: AsyncSession, requisition: Requisition) -> dict[str, Any]:
    rules, _ = await screening.current_rules(session, requisition)
    openings = [
        o
        for o in await requisitions.openings_of(session, requisition.id)
        if o.status == "open" and not o.suspended
    ]
    branches = {
        b.id: b
        for b in (
            await session.scalars(
                select(Branch).where(Branch.id.in_([o.branch_id for o in openings]))
            )
        ).all()
    }
    max_choices = next(
        (int(r.params.get("max_choices", 3)) for r in rules if r.type == "branch_choice"), 3
    )
    coverage = next((r for r in rules if r.type == "shift_coverage"), None)
    start_by = next((r for r in rules if r.type == "start_by"), None)
    return {
        "max_branch_choices": max_choices,
        "branches": [
            {
                "branch_id": o.branch_id,
                "opening_id": o.id,
                "slug": o.slug,
                "name": branches[o.branch_id].name,
                "district": branches[o.branch_id].district,
                "city": branches[o.branch_id].city,
            }
            for o in openings
            if o.branch_id in branches
        ],
        "shifts": [
            {
                "key": s.key,
                "label": s.label(),
                "includes_night_hours": s.includes_night_hours,
            }
            for s in screening.shifts_of(requisition)
        ],
        "ask_shift_count": coverage is not None,
        "ask_experience": True,
        "experience_bands": list(EXPERIENCE_BANDS),
        "documents_to_declare": [
            {"type": r.params["doc_type"], "label": DOCUMENT_TYPES[r.params["doc_type"]]}
            for r in rules
            if r.type == "document_declared"
        ],
        "custom": [
            {"key": r.params["key"], "question": r.params["question"]}
            for r in rules
            if r.type == "custom_yes_no"
        ],
        "ask_start_date": True,
        "start_by": start_by.params.get("date") if start_by else None,
    }


async def public_opening(
    session: AsyncSession, platform: Platform, opening: Opening, *, language: str = "fa"
) -> dict[str, Any]:
    requisition = await session.get(Requisition, opening.requisition_id)
    branch = await session.get(Branch, opening.branch_id)
    if requisition is None or branch is None:
        raise Problem(404, "not-found", "Not found")
    rules, ordering = await screening.current_rules(session, requisition)
    apply_settings, _ = await config.read(session, "apply")
    status = public_status(opening, requisition)
    if await installs.uninstalled(session, opening.tenant_id):
        # Fori is uninstalled for the organisation in Resana: the opening waits, and Core (which
        # refuses Fori for it) is not asked for the company's profile
        profile: dict[str, Any] = {"name": getattr(apply_settings, "sender_name", None) or ""}
        status = "paused" if status == "open" else status
    else:
        profile = await platform.org_profile(opening.tenant_id)
    pay = requisitions.pay_out(requisition)
    others: list[dict[str, Any]] = []
    if status != "open":
        others = await nearby_openings(session, branch, exclude=[opening.id])
    if language == "en":
        order_text = (
            "Applications are reviewed in the order they arrive."
            if ordering == ["applied_at"]
            else "Applications are reviewed in the order described in this ad."
        )
    else:
        order_text = (
            "درخواست‌ها به ترتیب زمان ارسال بررسی می‌شوند."
            if ordering == ["applied_at"]
            else "ترتیب بررسی فقط همان است که در آگهی نوشته شده."
        )
    view = {
        "opening_id": opening.id,
        "requisition_id": requisition.id,
        "slug": opening.slug,
        "status": status,
        "title": requisition.title,
        "description": requisition.description,
        "company": {"name": profile.get("name", ""), "verified": bool(profile.get("verified"))},
        "branch": {
            "id": branch.id,
            "name": branch.name,
            "city": branch.city,
            "district": branch.district,
            "address_text": branch.address_text,
            "map_url": branch.map_url,
            "public_code": branch.public_code,
        },
        "employment_type": requisition.employment_type,
        "employment_label": EMPLOYMENT_FA.get(requisition.employment_type, ""),
        "pay": pay,
        "shifts": [
            {"key": s.key, "label": s.label(), "includes_night_hours": s.includes_night_hours}
            for s in screening.shifts_of(requisition)
        ],
        "required_documents": [
            {"type": d, "label": DOCUMENT_TYPES.get(d, d)} for d in requisition.required_documents
        ],
        "rules": [
            {
                "type": r.type,
                "candidate_text": english_rule_text(r) if language == "en" else r.candidate_text,
            }
            for r in rules
        ],
        "ordering": ordering,
        "ordering_text": order_text,
        "deadline": requisition.deadline,
        "deadline_display": day_month(requisition.deadline) if requisition.deadline else None,
        "questions": await questions(session, requisition) if status == "open" else None,
        "other_openings": others,
        "branding": {
            "accent": getattr(apply_settings, "accent", None),
            "sender_name": getattr(apply_settings, "sender_name", None),
        },
        "bots": [
            {"channel": channel, "start": f"{opening.slug}"}
            for channel in getattr(apply_settings, "bot_channels", [])
        ],
        "notice_version": NOTICE_VERSION,
        "job_posting": job_posting(requisition, branch, opening, profile.get("name", ""), pay),
    }
    return view


def job_posting(
    requisition: Requisition, branch: Branch, opening: Opening, company: str, pay: dict[str, Any]
) -> dict[str, Any]:
    salary: dict[str, Any] = {
        "@type": "QuantitativeValue",
        "unitText": PERIOD_SCHEMA[pay["period"]],
        "minValue": pay["min"]["amount"],
    }
    if pay["max"]:
        salary["maxValue"] = pay["max"]["amount"]
    posting: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": requisition.title,
        "description": requisition.description or requisition.title,
        "datePosted": (opening.published_at or opening.created_at).date().isoformat(),
        "employmentType": EMPLOYMENT_SCHEMA.get(requisition.employment_type, "OTHER"),
        "hiringOrganization": {"@type": "Organization", "name": company},
        "jobLocation": {
            "@type": "Place",
            "address": {
                "@type": "PostalAddress",
                "streetAddress": branch.address_text,
                "addressLocality": branch.city or "",
                "addressRegion": branch.district or "",
                "addressCountry": "IR",
            },
        },
        "baseSalary": {"@type": "MonetaryAmount", "currency": "IRR", "value": salary},
        "directApply": True,
        "url": distribution.public_url(opening),
    }
    if requisition.deadline:
        posting["validThrough"] = requisition.deadline.isoformat()
    if branch.geo:
        posting["jobLocation"]["geo"] = {
            "@type": "GeoCoordinates",
            "latitude": branch.geo["lat"],
            "longitude": branch.geo["lng"],
        }
    return posting


async def nearby_openings(
    session: AsyncSession, branch: Branch, *, exclude: list[str], limit: int = 6
) -> list[dict[str, Any]]:
    """Open ads of the same branch first, then other branches of the same city."""
    rows = (
        await session.execute(
            select(Opening, Requisition, Branch)
            .join(Requisition, Requisition.id == Opening.requisition_id)
            .join(Branch, Branch.id == Opening.branch_id)
            .where(
                Opening.status == "open",
                Opening.suspended.is_(False),
                Requisition.status == "open",
                Opening.id.not_in(exclude or [""]),
                (Branch.id == branch.id) | (Branch.city == branch.city),
            )
            .order_by((Branch.id != branch.id), Opening.published_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "slug": o.slug,
            "title": r.title,
            "branch_name": b.name,
            "district": b.district,
            "same_branch": b.id == branch.id,
            "pay": requisitions.pay_of(r).display(),
        }
        for o, r, b in rows
    ]


async def branch_landing(session: AsyncSession, public_code: str) -> dict[str, Any]:
    branch = await find_across_tenants(
        session, select(Branch).where(Branch.public_code == public_code.lower())
    )
    if branch is None:
        raise Problem(404, "not-found", "Not found")
    await bind_tenant(session, branch.tenant_id)
    openings = await nearby_openings(session, branch, exclude=[], limit=12)
    own = [o for o in openings if o["same_branch"]] if branch.status == "active" else []
    return {
        "branch": {
            "name": branch.name,
            "city": branch.city,
            "district": branch.district,
            "address_text": branch.address_text,
            "map_url": branch.map_url,
            "status": branch.status,
        },
        "openings": own,
        "nearby": [o for o in openings if not o["same_branch"]] if not own else [],
    }


# --- funnel beacons -----------------------------------------------------------------------------


async def beacon(
    session: AsyncSession,
    *,
    kind: str,
    slug: str | None,
    tracking_code: str | None,
    step: str | None,
) -> None:
    """Anonymous funnel fact (no PII, no cookie); unknown handles are dropped silently."""
    opening: Opening | None = None
    publication: Publication | None = None
    if tracking_code:
        publication = await find_across_tenants(
            session, select(Publication).where(Publication.tracking_code == tracking_code.lower())
        )
        if publication is not None:
            opening = await find_across_tenants(
                session, select(Opening).where(Opening.id == publication.opening_id)
            )
    if opening is None and slug:
        opening = await find_across_tenants(session, select(Opening).where(Opening.slug == slug))
    if opening is None:
        return
    await bind_tenant(session, opening.tenant_id)
    session.add(
        FunnelEvent(
            tenant_id=opening.tenant_id,
            kind=kind,
            requisition_id=opening.requisition_id,
            opening_id=opening.id,
            branch_id=opening.branch_id,
            publication_id=publication.id if publication else None,
            channel=publication.mode if publication else "link",
            step=step,
        )
    )
    if publication is not None and kind in ("view", "apply_start"):
        column = Publication.views if kind == "view" else Publication.starts
        await session.execute(
            update(Publication).where(Publication.id == publication.id).values({column: column + 1})
        )


# --- OTP ----------------------------------------------------------------------------------------


def parse_phone(raw: str) -> str:
    e164 = normalize_phone(raw)
    if e164 is None:
        raise Problem(422, "validation-error", "Invalid input", "شماره‌ی موبایل درست نیست.")
    if not is_iranian_mobile(e164):
        raise Problem(422, "not-iranian-mobile", "Only Iranian mobile numbers are accepted")
    return e164


async def blocked(session: AsyncSession, e164: str, ip: str) -> bool:
    row = await session.get(ReferenceConfig, "otp_blocks")
    if row is None:
        return False
    return any(e164.startswith(p) for p in row.value.get("prefixes", [])) or ip in row.value.get(
        "ip_hashes", []
    )


async def send_otp(
    session: AsyncSession, platform: Platform, *, e164: str, purpose: str, ip: str
) -> dict[str, Any]:
    challenge = await platform.send_otp(
        destination=e164, purpose=f"fori_{purpose}", binding=global_phone_key(e164)[:16]
    )
    now = clock.now()
    session.add(
        OtpChallenge(
            id=challenge.id,
            phone_lookup=global_phone_key(e164),
            phone_enc=cipher().encrypt("global", e164),
            purpose=purpose,
            ip_hash=ip,
            prefix=e164[:6],
            expires_at=now + OTP_TTL,
        )
    )
    return {
        "otp_id": challenge.id,
        "expires_at": now + OTP_TTL,
        "destination_masked": mask_phone(e164),
    }


async def verify_otp(
    session: AsyncSession, platform: Platform, *, otp_id: str, code: str
) -> dict[str, Any]:
    now = clock.now()
    challenge = await session.get(OtpChallenge, otp_id, with_for_update=True)
    if challenge is None or challenge.verified_at is not None or challenge.expires_at <= now:
        raise Problem(422, "otp-invalid", "Invalid or expired code")
    digits = to_latin_digits(code).strip()
    if not digits.isdigit() or await platform.verify_otp(otp_id=otp_id, code=digits) is None:
        raise Problem(422, "otp-invalid", "Invalid or expired code")
    challenge.verified_at = now
    verification = OtpVerification(
        id=new_id("otv"),
        phone_lookup=challenge.phone_lookup,
        phone_enc=challenge.phone_enc,
        channel="web",
        expires_at=now + VERIFICATION_TTL,
    )
    session.add(verification)
    return {"otp_verification": verification.id, "expires_at": verification.expires_at}


async def channel_verification(
    session: AsyncSession, *, channel: str, chat_id: str, e164: str
) -> dict[str, Any]:
    """The bot received a shared contact (the messenger verified it is the user's own number)."""
    now = clock.now()
    verification = OtpVerification(
        id=new_id("otv"),
        phone_lookup=global_phone_key(e164),
        phone_enc=cipher().encrypt("global", e164),
        channel=channel,
        chat_id=chat_id,
        expires_at=now + VERIFICATION_TTL,
    )
    session.add(verification)
    return {"otp_verification": verification.id, "expires_at": verification.expires_at}


async def use_verification(
    session: AsyncSession, verification_id: str, *, consume: bool = True
) -> tuple[str, OtpVerification]:
    """The verified phone (E.164) behind an ``otv_`` proof; single use unless ``consume=False``."""
    row = await session.get(OtpVerification, verification_id, with_for_update=True)
    if row is None or row.expires_at <= clock.now() or (consume and row.used_at is not None):
        raise Problem(422, "otp-invalid", "Invalid or expired code", "کد تأیید را دوباره بگیرید.")
    if consume:
        row.used_at = clock.now()
    return cipher().decrypt("global", row.phone_enc), row


# --- apply sessions -----------------------------------------------------------------------------


async def start_session(
    session: AsyncSession, *, opening: Opening, tracking_code: str | None, channel: str
) -> ApplySession:
    row = ApplySession(
        id=new_id("aps"),
        tenant_id=opening.tenant_id,
        opening_id=opening.id,
        requisition_id=opening.requisition_id,
        tracking_code=tracking_code,
        channel=channel,
        expires_at=clock.now() + SESSION_TTL,
    )
    session.add(row)
    session.add(
        FunnelEvent(
            tenant_id=opening.tenant_id,
            kind="apply_start",
            requisition_id=opening.requisition_id,
            opening_id=opening.id,
            branch_id=opening.branch_id,
            channel=channel,
        )
    )
    await session.flush()
    return row


async def apply_session(
    session: AsyncSession, session_id: str, *, lock: bool = False
) -> ApplySession:
    stmt = select(ApplySession).where(ApplySession.id == session_id)
    row = await find_across_tenants(session, stmt.with_for_update() if lock else stmt)
    if row is None or row.expires_at <= clock.now() or row.submitted_at is not None:
        raise Problem(404, "not-found", "Not found")
    await bind_tenant(session, row.tenant_id)
    opening = await session.get(Opening, row.opening_id)
    requisition = await session.get(Requisition, row.requisition_id)
    if (
        opening is None
        or requisition is None
        or opening.requisition_id != requisition.id
        or public_status(opening, requisition) != "open"
        or await installs.uninstalled(session, row.tenant_id)
    ):
        raise Problem(404, "not-found", "Not found")
    return row


_BOARD_FIELDS = {"grant_id", "resana_application_id", "resana_user_id"}
_DRAFT_FIELDS = {"name", "answers", "branch_prefs", "shifts", "shift"}
_CHOICE_VALUES = {
    **{f"document:{kind}": ("have", "getting", "no") for kind in DOCUMENT_TYPES},
    "custom:1": ("yes", "no"),
    "custom:2": ("yes", "no"),
}


def _available_shifts(job: Requisition, selected: list[str], band: object) -> list[str]:
    choices = list(dict.fromkeys(selected))
    if band != "young_worker":
        return choices
    allowed = {shift.key for shift in screening.shifts_of(job) if shift.young_worker_allowed}
    return [key for key in choices if key in allowed]


async def _filter_draft_shifts(
    session: AsyncSession, row: ApplySession, draft: dict[str, Any]
) -> dict[str, Any]:
    answers = draft.get("answers")
    if not isinstance(answers, dict) or answers.get("legal_age_band") != "young_worker":
        return draft
    # A shift can change between visits. Apply the current schedule even for
    # legacy drafts that stored the selection under the singular "shift".
    job = await session.get(Requisition, row.requisition_id)
    if job is None:
        raise Problem(404, "not-found", "Not found")
    result = dict(draft)
    for key in draft.keys() & {"shift", "shifts"}:
        items = draft[key]
        choices = [s for s in items if isinstance(s, str)] if isinstance(items, list) else []
        result[key] = _available_shifts(job, choices, answers["legal_age_band"])
    return result


async def draft_answers(session: AsyncSession, row: ApplySession) -> dict[str, Any]:
    """Return only applicant-entered fields. Routing, grants and SMS state stay private."""
    draft = {k: v for k, v in row.answers_partial.items() if k in _DRAFT_FIELDS}
    # A new rule set may use "custom:1" for a different question.
    answers = draft.get("answers")
    if isinstance(answers, dict) and any(k.startswith("custom:") for k in answers):
        job = await session.get(Requisition, row.requisition_id)
        if job is None or job.rule_set_version != row.answers_partial.get("_draft_revision"):
            draft["answers"] = {k: v for k, v in answers.items() if not k.startswith("custom:")}
    return await _filter_draft_shifts(session, row, draft)


async def save_answers(session: AsyncSession, row: ApplySession, draft: dict[str, Any]) -> None:
    """Replace the editable snapshot without letting the form change its provenance."""
    fields = draft.keys()
    name = draft.get("name", "")
    answers = draft.get("answers", {})
    if (
        fields - _DRAFT_FIELDS
        or not isinstance(name, str)
        or len(name) > 120
        or not isinstance(answers, dict)
        or answers.keys()
        - {"legal_age_band", "shift_coverage", "earliest_start", "experience_same_role"}
        - _CHOICE_VALUES.keys()
        or any(answers[k] not in _CHOICE_VALUES[k] for k in answers.keys() & _CHOICE_VALUES.keys())
        or any(not isinstance(v, (int, str)) or len(str(v)) > 120 for v in answers.values())
    ):
        raise Problem(422, "validation-error", "Invalid application draft")
    for key in fields & {"branch_prefs", "shifts", "shift"}:
        items = draft[key]
        if (
            not isinstance(items, list)
            or len(items) > 100
            or any(not isinstance(v, str) or len(v) > 80 for v in items)
        ):
            raise Problem(422, "validation-error", "Invalid application draft")
    protected = {k: v for k, v in row.answers_partial.items() if k not in _DRAFT_FIELDS}
    if any(k.startswith("custom:") for k in answers):
        job = await session.get(Requisition, row.requisition_id)
        if job is None:
            raise Problem(404, "not-found", "Not found")
        protected["_draft_revision"] = job.rule_set_version
    row.answers_partial = {**protected, **await _filter_draft_shifts(session, row, draft)}


async def _verify_applicant(
    session: AsyncSession, platform: Platform, row: ApplySession, e164: str, channel: str
) -> None:
    """A continuation link identifies the draft. Only its verified applicant may use it."""
    missing = Problem(404, "not-found", "Not found")
    if row.channel != channel or (
        row.phone_hash is not None and row.phone_hash != phone_keys(row.tenant_id, e164)[0]
    ):
        raise missing
    board = row.answers_partial
    if not _BOARD_FIELDS.intersection(board):
        return
    # A phone proof never replaces the original board grant. Recheck it at each use.
    if not all(isinstance(board.get(k), str) and board[k] for k in _BOARD_FIELDS):
        raise missing
    if await tombstones.erased(session, board["resana_user_id"]):
        raise missing
    try:
        current = await platform.job_application(
            board["resana_application_id"], org_id=row.tenant_id, grant_id=board["grant_id"]
        )
    except Problem as exc:
        if exc.status in (403, 404, 409, 410):
            raise missing from exc
        raise
    applicant = current.get("applicant")
    phones = applicant.get("phones") if isinstance(applicant, dict) else None
    if (
        current.get("id") != board["resana_application_id"]
        or current.get("user_id") != board["resana_user_id"]
        or current.get("grant_id") != board["grant_id"]
        or current.get("org_id") != row.tenant_id
        or current.get("external_job_id") != row.opening_id
        or not isinstance(phones, list)
        or not any(isinstance(phone, str) and normalize_phone(phone) == e164 for phone in phones)
    ):
        raise missing


async def verified_session(
    session: AsyncSession, platform: Platform, session_id: str, proof: str, *, bind: bool = False
) -> tuple[ApplySession, str]:
    # Match submission's lock order and serialize concurrent first bindings.
    e164, verification = await use_verification(session, proof, consume=False)
    if verification.used_at is not None:
        raise Problem(422, "otp-invalid", "Invalid or expired code")
    row = await apply_session(session, session_id, lock=True)
    await _verify_applicant(session, platform, row, e164, verification.channel)
    if row.phone_hash is None:
        if not bind:
            raise Problem(404, "not-found", "Not found")
        row.phone_hash = phone_keys(row.tenant_id, e164)[0]
    return row, e164


async def continue_sms(
    session: AsyncSession, platform: Platform, row: ApplySession, e164: str
) -> None:
    """Only when the person asks for it at the phone step: one SMS with the link to continue."""
    from fori_api.domain.text import render
    from fori_api.platform.models import Notification, Recipient

    if row.answers_partial.get("continue_sms_sent"):
        return
    opening = await session.get(Opening, row.opening_id)
    requisition = await session.get(Requisition, row.requisition_id)
    if opening is None or requisition is None:
        return
    text = render(
        "continue_apply",
        {
            "sender": await messaging.sender_name(session, platform, row.tenant_id),
            "title": requisition.title,
            "apply_url": apply_url(f"/apply/{opening.slug}?session={row.id}"),
        },
    )
    await platform.notify(
        Notification(
            recipient=Recipient(phone=e164),
            template="fori.continue_apply",
            data={"text": text},
            channels=["sms"],
            org_id=row.tenant_id,
            respect_quiet_hours=False,
            idempotency_key=f"{row.id}:continue",
        )
    )
    await messaging.record_sms(session, row.tenant_id)
    row.answers_partial = {**row.answers_partial, "continue_sms_sent": True}


# --- submission ---------------------------------------------------------------------------------


def answer_values(items: list[AnswerIn]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for item in items:
        value: Any = item.value
        if item.question_id == "shift_coverage":
            try:
                value = int(to_latin_digits(str(value)))
            except ValueError as exc:
                raise Problem(422, "validation-error", "Invalid input", "shift_coverage") from exc
        elif item.question_id == "earliest_start":
            try:
                value = date.fromisoformat(to_latin_digits(str(value))).isoformat()
            except ValueError as exc:
                raise Problem(422, "validation-error", "Invalid input", "earliest_start") from exc
        elif isinstance(value, str):
            value = value.strip()
        values[item.question_id] = value
    return values


async def _source(
    session: AsyncSession, requisition: Requisition, body: ApplicationSubmit, channel: str
) -> tuple[str, str | None, str | None, str | None]:
    """(source channel, publication id, tracking code, referral ref)."""
    code = (body.source.tracking_code or "").lower() if body.source else ""
    if code:
        publication = await session.scalar(
            select(Publication).where(Publication.tracking_code == code)
        )
        if publication is not None:
            opening = await session.get(Opening, publication.opening_id)
            if opening is not None and opening.requisition_id == requisition.id:
                mode = publication.mode
                source = {"api": "board", "resana": "resana"}.get(mode, mode)
                return source, publication.id, code, None
        invite = await session.scalar(
            select(ReferralInvite).where(ReferralInvite.tracking_code == code)
        )
        if invite is not None and invite.requisition_id == requisition.id:
            return "referral", None, code, invite.referral_ref
    if channel in ("bale", "telegram"):
        return "bot", None, None, None
    explicit = body.source.channel if body.source and body.source.channel else "link"
    return explicit, None, None, None


async def discard_under_age(
    session: AsyncSession, *, tenant_id: str, proof_id: str, row: ApplySession | None
) -> Problem:
    """Call only after locking and matching the proof and any associated draft."""
    verification = await session.get(OtpVerification, proof_id)
    if verification is None:
        raise Problem(422, "otp-invalid", "Invalid or expired code")
    if row is not None:
        await session.delete(row)
    await session.delete(verification)
    session.add(FunnelEvent(tenant_id=tenant_id, kind="under_age"))
    await session.flush()
    return Problem(422, "under-legal-age", "Below the legal minimum working age")


async def submit(
    session: AsyncSession, platform: Platform, body: ApplicationSubmit
) -> dict[str, Any]:
    e164, verification = await use_verification(session, body.otp_verification)
    requisition = await find_across_tenants(
        session, select(Requisition).where(Requisition.id == body.requisition_id)
    )
    if requisition is None:
        raise Problem(404, "not-found", "Not found")
    tenant_id = requisition.tenant_id
    await bind_tenant(session, tenant_id)
    if requisition.status != "open":
        raise Problem(410, "opening-closed", "This opening is closed")
    if await installs.uninstalled(session, tenant_id):
        raise Problem(409, "opening-paused", "This opening is paused")
    open_branches = {
        o.branch_id: o
        for o in await requisitions.openings_of(session, requisition.id)
        if o.status == "open" and not o.suspended
    }
    session_row: ApplySession | None = None
    if body.apply_session_id:
        session_row = await session.get(ApplySession, body.apply_session_id, with_for_update=True)
        if (
            session_row is None
            or session_row.tenant_id != tenant_id
            or session_row.requisition_id != requisition.id
            or session_row.opening_id not in {o.id for o in open_branches.values()}
            or session_row.expires_at <= clock.now()
            or session_row.submitted_at is not None
        ):
            raise Problem(404, "not-found", "Not found")
        await _verify_applicant(session, platform, session_row, e164, verification.channel)
    if any(a.question_id == "legal_age_band" and a.value == "under_15" for a in body.answers):
        raise await discard_under_age(
            session, tenant_id=tenant_id, proof_id=verification.id, row=session_row
        )
    prefs = list(dict.fromkeys(body.branch_prefs))
    if not set(prefs) & set(open_branches):
        raise Problem(410, "opening-closed", "This opening is closed")
    closed = [b for b in prefs if b not in open_branches]
    if closed:
        raise Problem(
            422, "validation-error", "Branch not open for applications", branch_ids=closed
        )
    rules, ordering = await screening.current_rules(session, requisition)
    max_choices = next(
        (int(r.params.get("max_choices", 3)) for r in rules if r.type == "branch_choice"), 3
    )
    if len(prefs) > max_choices:
        raise Problem(422, "validation-error", "Too many branches", max_choices=max_choices)
    shift_keys = {s.key for s in screening.shifts_of(requisition)}
    unknown_shifts = [s for s in body.shift_availability if s not in shift_keys]
    if unknown_shifts:
        raise Problem(422, "validation-error", "Unknown shifts", shifts=unknown_shifts)
    values = answer_values(body.answers)
    band = values.get("legal_age_band")
    if band not in ("adult", "young_worker", "not_sure", None):
        raise Problem(422, "validation-error", "Invalid input", "legal_age_band")
    board = dict(session_row.answers_partial) if session_row is not None else {}
    resana_user_id = str(board.get("resana_user_id") or "") or None
    phone_hash, phone_lookup = phone_keys(tenant_id, e164)
    applicant = await session.scalar(
        select(Applicant).where(Applicant.phone_hash == phone_hash).with_for_update()
    )
    name = normalize_text(body.name)
    if applicant is None:
        applicant = Applicant(
            id=new_id("apc"),
            tenant_id=tenant_id,
            phone_hash=phone_hash,
            phone_lookup=phone_lookup,
            phone_enc=cipher().encrypt(tenant_id, e164),
            name=name,
            legal_age_band=band if band in ("adult", "young_worker") else "adult",
        )
        session.add(applicant)
        await session.flush()
    else:
        applicant.name = name
        if band in ("adult", "young_worker"):
            applicant.legal_age_band = band
        applicant.anonymized_at = None
    if verification.channel in ("bale", "telegram") and verification.chat_id:
        refs = [r for r in applicant.channel_refs if r.get("channel") != verification.channel]
        applicant.channel_refs = [
            *refs,
            {"channel": verification.channel, "chat_id": verification.chat_id},
        ]
        applicant.stopped_channels = [
            c for c in applicant.stopped_channels if c != verification.channel
        ]
    if resana_user_id:
        applicant.resana_user_id = resana_user_id
    if body.consent.pool_opt_in:
        applicant.pool_opt_in = True
        applicant.pool_until = (clock.now() + timedelta(days=365)).date()
    existing = await session.scalar(
        select(Application).where(
            Application.applicant_id == applicant.id,
            Application.requisition_id == requisition.id,
            Application.status.not_in(tuple(statuses.FINAL_APPLICATION)),
        )
    )
    if existing is not None:
        portal = await tokens.issue(session, existing, "portal")
        raise Problem(
            409,
            "already-applied",
            "Already applied to this requisition",
            application_id=existing.id,
            candidate_token=portal,
            portal_url=apply_url(f"/me/{portal}"),
        )
    if resana_user_id:
        source, publication_id, tracking, referral_ref = "resana", None, None, None
    elif board.get("walk_in"):
        source, publication_id, tracking, referral_ref = "walk_in", None, None, None
    else:
        if session_row and session_row.tracking_code:
            body = body.model_copy(
                update={"source": SourceIn(tracking_code=session_row.tracking_code)}
            )
        source, publication_id, tracking, referral_ref = await _source(
            session, requisition, body, verification.channel
        )
    now = clock.now()
    application = Application(
        id=new_id("app"),
        tenant_id=tenant_id,
        applicant_id=applicant.id,
        requisition_id=requisition.id,
        branch_prefs=prefs,
        shift_availability=_available_shifts(requisition, body.shift_availability, band),
        answers=values,
        source_channel=source,
        publication_id=publication_id,
        tracking_code=tracking,
        referral_ref=referral_ref,
        status="submitted",
        applied_at=now,
        apply_duration_s=int((now - session_row.created_at).total_seconds())
        if session_row
        else None,
        notice_version=body.consent.notice_version,
        consent_ref=f"notice:{body.consent.notice_version}",
        grant_id=str(board["grant_id"]) if board.get("grant_id") else body.grant_id,
        resana_application_id=str(board["resana_application_id"])
        if board.get("resana_application_id")
        else None,
    )
    session.add(application)
    await session.flush()
    evaluation = await screening.evaluate_application(
        session, application, requisition, trigger="submit", rules=rules, ordering=ordering
    )
    await set_status(session, application, evaluation.status)
    if session_row is not None:
        session_row.submitted_at = now
        session_row.step = "submitted"
        session_row.phone_hash = phone_hash
    if publication_id:
        await session.execute(
            update(Publication)
            .where(Publication.id == publication_id)
            .values(applies=Publication.applies + 1)
        )
    if referral_ref:
        await session.execute(
            update(ReferralInvite)
            .where(ReferralInvite.referral_ref == referral_ref)
            .values(status="applied", application_id=application.id)
        )
    session.add(
        FunnelEvent(
            tenant_id=tenant_id,
            kind="applied",
            requisition_id=requisition.id,
            opening_id=open_branches[prefs[0]].id if prefs[0] in open_branches else None,
            branch_id=prefs[0],
            publication_id=publication_id,
            channel=source,
        )
    )
    portal = await tokens.issue(session, application, "portal")
    portal_url = apply_url(f"/me/{portal}")
    await messaging.queue(
        session,
        application=application,
        kind="ack",
        variables={"title": requisition.title, "portal_url": portal_url},
        key=f"{application.id}:ack",
    )
    publish(
        session,
        "fori.application.received",
        tenant_id=tenant_id,
        application_id=application.id,
        requisition_id=requisition.id,
        branch_ids=prefs,
        source={"channel": source, "publication_id": publication_id},
        eligibility=statuses.RECEIVED_ELIGIBILITY[application.status],
        resana_application_id=application.resana_application_id,
        referral_ref=referral_ref,
    )
    if session_row is not None and session_row.answers_partial.get("walk_in"):
        await _walk_in_attendance(
            session, application, applicant, session_row.answers_partial["walk_in"]
        )
    return await result_view(session, application, applicant, requisition, portal)


async def _walk_in_attendance(
    session: AsyncSession, application: Application, applicant: Applicant, walk_in: dict[str, Any]
) -> None:
    """A walk-in confirmed by the applicant: their attendance recorded at the branch counts."""
    slot = await session.get(Slot, walk_in.get("slot_id", ""))
    if slot is None or slot.branch_id not in scheduling.eligible_branch_ids(application):
        return
    booking = Booking(
        id=new_id("bkg"),
        tenant_id=application.tenant_id,
        slot_id=slot.id,
        application_id=application.id,
        status="attended",
        booked_at=clock.now(),
        checked_in_at=clock.now(),
        checkin_method="walk_in",
    )
    session.add(booking)
    await set_status(session, application, "booked")
    await set_status(session, application, "interviewed")


async def result_view(
    session: AsyncSession,
    application: Application,
    applicant: Applicant,
    requisition: Requisition,
    portal_token: str,
) -> dict[str, Any]:
    names = {
        b.id: b.name
        for b in (
            await session.scalars(select(Branch).where(Branch.id.in_(application.branch_prefs)))
        ).all()
    }
    active = set(
        await scheduling.interview_branches(
            session, application, [v["branch_id"] for v in application.verdicts]
        )
    )
    eligible = [
        branch for branch in scheduling.eligible_branch_ids(application) if branch in active
    ]
    slots = await scheduling.free_slots(
        session,
        branch_ids=eligible,
        young_worker=applicant.legal_age_band == "young_worker",
        limit=8,
    )
    waitlist = [b for b in eligible if not any(s["branch_id"] == b for s in slots)]
    waitlist += [
        v["branch_id"]
        for v in application.verdicts
        if v["branch_id"] in active
        and v["result"] == "not_eligible"
        and v.get("rule_type") == "shift_coverage"
    ]
    return {
        "application_id": application.id,
        "status": application.status,
        "rule_set_version": application.rule_set_version,
        "verdicts": [
            {**v, "branch_name": names.get(v["branch_id"], "")} for v in application.verdicts
        ],
        "slots": slots,
        "candidate_token": portal_token,
        "portal_url": apply_url(f"/me/{portal_token}"),
        "actions": {
            "fix_answers": not application.answers_fixed
            and application.status in ("not_eligible", "needs_review"),
            "human_review": application.status in ("not_eligible", "needs_review"),
            "waitlist_branch_ids": list(dict.fromkeys(waitlist)),
        },
    }


async def fix_answers(
    session: AsyncSession,
    application: Application,
    applicant: Applicant,
    *,
    branch_prefs: list[str] | None,
    shift_availability: list[str] | None,
    answers: list[AnswerIn],
) -> Any:
    """ "Fix my answer" — once per application, then the rules run again."""
    if application.answers_fixed:
        raise Problem(409, "already-fixed", "Answers already fixed")
    if application.status not in ("eligible", "not_eligible", "needs_review"):
        raise Problem(409, "invalid-transition", "Not allowed in the current status")
    requisition = await session.get(Requisition, application.requisition_id)
    if requisition is None:
        raise Problem(404, "not-found", "Not found")
    if branch_prefs is not None:
        open_ids = {
            o.branch_id
            for o in await requisitions.openings_of(session, requisition.id)
            if o.status == "open" and not o.suspended
        }
        if not set(branch_prefs) <= open_ids:
            raise Problem(422, "validation-error", "Branch not open for applications")
        application.branch_prefs = list(dict.fromkeys(branch_prefs))
    values = {**application.answers, **answer_values(answers)}
    if values.get("legal_age_band") == "under_15":
        raise Problem(422, "under-legal-age", "Below the legal minimum working age")
    application.shift_availability = _available_shifts(
        requisition,
        application.shift_availability if shift_availability is None else shift_availability,
        values.get("legal_age_band"),
    )
    application.answers = values
    if values.get("legal_age_band") in ("adult", "young_worker"):
        applicant.legal_age_band = values["legal_age_band"]
    application.answers_fixed = True
    evaluation = await screening.evaluate_application(
        session, application, requisition, trigger="fix"
    )
    if evaluation.status != application.status:
        await set_status(session, application, evaluation.status)
    application.version += 1
    return requisition


async def count_under_age(session: AsyncSession) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(FunnelEvent).where(FunnelEvent.kind == "under_age")
        )
        or 0
    )
