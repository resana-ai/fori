"""A small chain for integration tests: a region, two branches with staff and capacity, and an
open two-branch requisition — built through the API exactly as HQ would, by people signed up in the
real Core. Applicants verify their phone with the code Core really sends: in tests Core's SMS goes
through its e-mail-to-SMS gateway into Mailpit, where the helpers read it."""

import asyncio
import base64
import re
import secrets
import time
import uuid
from collections.abc import Callable
from typing import Any

import asyncpg
import httpx
import pytest
from httpx import AsyncClient

from fori_common.persian import to_latin_digits

# The applicant of a test unless it names another: a new number each test (Core allows five codes
# per number in fifteen minutes), written in Persian digits as people type it.
DEFAULT_PHONE = ["۰۹۱۲۱۲۳۴۵۶۷"]
_PERSIAN = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


@pytest.fixture(autouse=True)
def fresh_default_phone() -> str:
    DEFAULT_PHONE[0] = f"0912{secrets.randbelow(10**7):07d}".translate(_PERSIAN)
    return DEFAULT_PHONE[0]


async def _truncate(owner_url: str) -> None:
    connection = await asyncpg.connect(owner_url.replace("+asyncpg", ""))
    try:
        tables = await connection.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename <> 'alembic_version'"
        )
        names = ", ".join(f'"{row["tablename"]}"' for row in tables)
        await connection.execute(f"TRUNCATE {names} RESTART IDENTITY CASCADE")
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def clean_database(database_urls: tuple[str, str]) -> None:
    """Every test starts from empty tables (the container is shared by the session)."""
    asyncio.run(_truncate(database_urls[0]))


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


@pytest.fixture
async def world(client: AsyncClient, as_user: Callable[..., Any], people: Any) -> dict[str, Any]:
    as_user("usr_admin")
    region = await ok(
        await client.post(
            "/v1/regions",
            json={"name": "غرب تهران", "manager_user_ids": [people.uid("usr_region")]},
        ),
        201,
    )
    branches = {}
    for code, name, district in (("SDG-01", "صادقیه", "صادقیه"), ("TJR-02", "تجریش", "تجریش")):
        branches[code] = await ok(
            await client.post(
                "/v1/branches",
                json={
                    "code": code,
                    "name": name,
                    "region_id": region["id"],
                    "city": "تهران",
                    "district": district,
                    "address_text": f"{name}، خیابان اصلی، پلاک ۱",
                    "geo": {"lat": 35.71, "lng": 51.33},
                },
            ),
            201,
        )
    a, b = branches["SDG-01"]["id"], branches["TJR-02"]["id"]
    await ok(
        await client.put(
            f"/v1/branches/{a}/staff",
            json={
                "managers": [people.uid("usr_manager")],
                "shift_leads": [people.uid("usr_lead")],
            },
        )
    )
    await ok(
        await client.put(
            f"/v1/branches/{b}/staff", json={"managers": [people.uid("usr_manager_b")]}
        )
    )
    for branch_id, items in (
        (
            a,
            [
                {
                    "kind": "group_interview",
                    "weekdays": [0, 1, 2, 3, 4, 5, 6],
                    "start": "11:00",
                    "duration_min": 60,
                    "capacity": 8,
                },
                {
                    "kind": "group_interview",
                    "weekdays": [0, 1, 2, 3, 4, 5, 6],
                    "start": "16:00",
                    "duration_min": 60,
                    "capacity": 8,
                },
                {
                    "kind": "trial_shift",
                    "weekdays": [0, 1, 2, 3, 4, 5],
                    "start": "08:00",
                    "duration_min": 480,
                    "capacity": 3,
                    "trial_pay": 30_000_000,
                },
            ],
        ),
        (
            b,
            [
                {
                    "kind": "group_interview",
                    "weekdays": [0, 1, 2, 3, 4, 5, 6],
                    "start": "12:00",
                    "duration_min": 60,
                    "capacity": 4,
                },
            ],
        ),
    ):
        etag = (await client.get(f"/v1/branches/{branch_id}")).headers["etag"]
        await ok(
            await client.put(
                f"/v1/branches/{branch_id}/capacity-templates",
                json={"items": items},
                headers={"If-Match": etag},
            )
        )
    requisition = await ok(
        await client.post(
            "/v1/requisitions",
            json={
                "title": "صندوقدار",
                "description": "کار در صندوق فروشگاه با آموزش اولیه.",
                "employment_type": "part_time",
                "pay": {
                    "min": 150_000_000,
                    "max": 180_000_000,
                    "period": "monthly",
                    "insurance": True,
                },
                "shifts": [
                    {
                        "key": "morning",
                        "name": "صبح",
                        "weekdays": [0, 1, 2, 3, 4, 5, 6],
                        "start": "07:00",
                        "end": "15:00",
                    },
                    {
                        "key": "evening",
                        "name": "عصر",
                        "weekdays": [0, 1, 2, 3, 4, 5, 6],
                        "start": "15:00",
                        "end": "23:00",
                    },
                ],
                "required_documents": ["national_id_card", "health_card"],
                "allocations": [{"branch_id": a, "headcount": 1}, {"branch_id": b, "headcount": 2}],
                "rules": [{"type": "shift_coverage", "params": {"min_per_week": 3}}],
                "channels": ["resana", "own_channel", "guided_manual", "qr"],
            },
            headers=key(),
        ),
        201,
    )
    opened = await ok(
        await client.post(f"/v1/requisitions/{requisition['id']}/open", headers=key())
    )
    slugs = {o["branch_id"]: o["slug"] for o in opened["openings"]}
    return {
        "region": region["id"],
        "a": a,
        "b": b,
        "branches": branches,
        "requisition": opened,
        "requisition_id": opened["id"],
        "slug_a": slugs[a],
        "slug_b": slugs[b],
        "openings": {o["branch_id"]: o["id"] for o in opened["openings"]},
    }


def ip_of(phone: str) -> dict[str, str]:
    """A client address per applicant, so per-IP limits do not mix people up in tests."""
    digits = to_latin_digits(phone)[-6:]
    return {"X-Forwarded-For": f"10.{int(digits[:2])}.{int(digits[2:4])}.{int(digits[4:])}"}


def sms_box(phone: str) -> str:
    """Core's e-mail-to-SMS gateway mailbox of ``phone`` (CORE_SMS_SMTP_DOMAIN)."""
    return f"{e164(phone).lstrip('+')}@{CORE[0].sms_domain}"


async def verified_phone(client: AsyncClient, phone: str | None = None) -> str:
    phone = phone or DEFAULT_PHONE[0]
    started = time.time()
    # the mailbox's clock tolerance can show the previous code too: wait for a message not seen
    earlier = set(await asyncio.to_thread(CORE[0].mails, sms_box(phone), after=started))
    otp = await ok(
        await client.post("/v1/public/otp", json={"phone": phone}, headers=ip_of(phone)), 201
    )
    pattern = r"\b(\d{6})\b"
    text = await asyncio.to_thread(
        CORE[0].wait_mail,
        sms_box(phone),
        after=started,
        accept=lambda body: body not in earlier and re.search(pattern, body) is not None,
    )
    found = re.search(pattern, text)
    assert found
    code = found.group(1)
    proof = await ok(
        await client.post(
            "/v1/public/otp/verify",
            json={"otp_id": otp["otp_id"], "code": code},
            headers=ip_of(phone),
        )
    )
    return str(proof["otp_verification"])


async def apply_to(
    client: AsyncClient,
    world: dict[str, Any],
    *,
    phone: str | None = None,
    name: str = "مهدیس رضایی",
    branches: list[str] | None = None,
    shifts: list[str] | None = None,
    coverage: int = 4,
    age: str = "adult",
    tracking_code: str | None = None,
    pool_opt_in: bool = False,
) -> dict[str, Any]:
    phone = phone or DEFAULT_PHONE[0]
    session = await ok(
        await client.post(
            "/v1/public/apply-sessions", json={"slug": world["slug_a"]}, headers=ip_of(phone)
        ),
        201,
    )
    proof = await verified_phone(client, phone)
    body = {
        "apply_session_id": session["id"],
        "requisition_id": world["requisition_id"],
        "otp_verification": proof,
        "name": name,
        "branch_prefs": branches or [world["a"], world["b"]],
        "shift_availability": shifts or ["morning", "evening"],
        "answers": [
            {"question_id": "legal_age_band", "value": age},
            {"question_id": "shift_coverage", "value": coverage},
            {"question_id": "experience_same_role", "value": "under_1y"},
            {"question_id": "earliest_start", "value": "2026-11-05"},
        ],
        "consent": {"notice_version": "fori-notice-1405-11", "pool_opt_in": pool_opt_in},
    }
    if tracking_code:
        body["source"] = {"tracking_code": tracking_code}
    return dict(
        await ok(
            await client.post(
                "/v1/public/applications", json=body, headers={**key(), **ip_of(phone)}
            ),
            201,
        )
    )


async def interviewed(
    client: AsyncClient,
    as_user: Callable[..., Any],
    world: dict[str, Any],
    phone: str,
    name: str = "مهدیس رضایی",
) -> dict[str, Any]:
    """Apply, book the first slot at branch A and get checked in by its shift lead."""
    as_user("usr_admin")
    result = await apply_to(client, world, phone=phone, name=name)
    token = result["candidate_token"]
    slot = next(s for s in result["slots"] if s["branch_id"] == world["a"])
    held = await ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"slot_id": slot["slot_id"]},
            headers=key(),
        )
    )
    booked = await ok(
        await client.post(
            f"/v1/public/applications/{token}/bookings",
            json={"hold_token": held["hold_token"]},
            headers=key(),
        )
    )
    as_user("usr_lead")
    await ok(
        await client.post(
            f"/v1/bookings/{booked['booking_id']}/check-in",
            json={"method": "code", "code": booked["checkin_code"]},
            headers=key(),
        )
    )
    as_user("usr_admin")
    return {**result, "booking": booked, "id": result["application_id"]}


def e164(phone: str) -> str:
    digits = to_latin_digits(phone)
    return digits if digits.startswith("+") else "+98" + digits[1:]


def sent_link(phone: str, marker: str, after: float = 0) -> str:
    """The token after ``marker`` (``/w/``…) in the latest SMS Core delivered to ``phone``."""
    return str(CORE[0].mail_to(sms_box(phone), after=after, pattern=re.escape(marker) + r"(\S+)"))


async def deliver(
    app: Any, event_type: str, match: Callable[[dict[str, Any]], bool] | None = None
) -> dict[str, Any]:
    """Read the first ``event_type`` event Core published to the bus (that ``match`` accepts)
    and hand it to Fori's consumer, as ``python -m fori_api.events.consumer`` does in a cluster.
    Returns the CloudEvent."""
    from aiokafka import AIOKafkaConsumer

    from fori_api.events.consumer import handle
    from fori_api.events.handlers import HANDLERS
    from fori_common.cloudevents import loads

    consumer = AIOKafkaConsumer(
        ".".join(event_type.split(".")[:2]),
        bootstrap_servers=CORE[0].kafka,
        group_id=f"fori-test-{uuid.uuid4().hex}",
        auto_offset_reset="earliest",
        enable_auto_commit=False,
    )
    await consumer.start()
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            batch = await consumer.getmany(timeout_ms=500)
            for records in batch.values():
                for record in records:
                    event = loads(record.value)
                    if event["type"] == event_type and (match is None or match(event)):
                        await handle(
                            app.state.sessionmaker, app.state.platform, HANDLERS, record.value
                        )
                        return dict(event)
    finally:
        await consumer.stop()
    raise AssertionError(f"Core published no {event_type} event that matches")


async def sms(phone: str, accept: Callable[[str], bool], after: float = 0) -> str:
    """The newest SMS Core delivered to ``phone`` (since ``after``) that ``accept`` takes."""
    return str(
        await asyncio.to_thread(CORE[0].wait_mail, sms_box(phone), after=after, accept=accept)
    )


def sms_texts(phone: str, after: float = 0) -> list[str]:
    """Every SMS Core delivered to ``phone`` since ``after``, newest first."""
    return list(CORE[0].mails(sms_box(phone), after=after))


async def no_sms(phone: str, accept: Callable[[str], bool], after: float, wait: float = 3) -> None:
    """Nothing ``accept`` takes reaches ``phone`` within ``wait`` seconds."""
    await asyncio.sleep(wait)
    assert not [t for t in sms_texts(phone, after) if accept(t)]


# a real 1×1 JPEG (what a phone camera sends, only smaller)
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////"
    "////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQAB"
    "PxA="
)


async def upload(url: str, content: bytes, content_type: str) -> httpx.Response:
    """PUT a file to the upload link Core signed, as the applicant's browser does."""
    async with httpx.AsyncClient(timeout=30) as http:
        return await http.put(url, content=content, headers={"Content-Type": content_type})


async def download(url: str) -> httpx.Response:
    async with httpx.AsyncClient(timeout=30) as http:
        answer = await http.get(url)
    assert answer.status_code == 200, answer.text
    return answer


async def holds(app: Any, user_id: str, relation: str, obj: str, org: str = "org_test") -> bool:
    """What Core's authorisation answers right now (a fresh client: no cached answer)."""
    from fori_api.platform.http import HttpPlatform

    platform = HttpPlatform(app.state.settings)
    try:
        return await platform.authz_check(
            subject=f"user:{user_id}", relation=relation, object=obj, org_id=CORE[0].orgs[org]
        )
    finally:
        await platform.aclose()


async def notice(
    person: str,
    kind: str,
    match: Callable[[dict[str, Any]], bool] | None = None,
    wait: float = 15,
    org: str = "org_test",
) -> dict[str, Any]:
    """The newest in-app notification of ``kind`` (that ``match`` accepts) Core holds for the
    test person ``person`` in the test organisation ``org``."""
    deadline = time.monotonic() + wait
    org_id = WORLD[0].org(org)
    while True:
        items = await asyncio.to_thread(CORE[0].notifications, CORE[0].people[person], org_id)
        found = [n for n in items if n["kind"] == kind and (match is None or match(n))]
        if found:
            return dict(found[0])
        if time.monotonic() > deadline:
            raise AssertionError(
                f"no {kind} notification for {person}: {[n['kind'] for n in items]}"
            )
        await asyncio.sleep(0.5)


CORE: list[Any] = []  # the session's Core, for the module-level helpers
WORLD: list[Any] = []  # the session's people and organisations


@pytest.fixture(autouse=True)
def bind_core(people: Any) -> None:
    CORE[:] = [people.core]
    WORLD[:] = [people]


@pytest.fixture
def h(fresh_default_phone: str) -> Any:
    """Helpers for test modules (``--import-mode=importlib`` cannot import this conftest)."""
    from types import SimpleNamespace

    return SimpleNamespace(
        ok=ok,
        key=key,
        apply_to=apply_to,
        interviewed=interviewed,
        verified_phone=verified_phone,
        ip_of=ip_of,
        e164=e164,
        sent_link=sent_link,
        sms_box=sms_box,
        deliver=deliver,
        HOOK_URL="http://mailpit:8025/fori-hook",
        notice=notice,
        holds=holds,
        upload=upload,
        download=download,
        JPEG=JPEG,
        sms=sms,
        sms_texts=sms_texts,
        no_sms=no_sms,
        PHONE=fresh_default_phone,
    )
