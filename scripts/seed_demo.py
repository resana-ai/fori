"""Fictional Persian demo data for screenshots, GIFs and local runs (``make seed-demo``).

Everything goes through the real services of the compose stack, as people would do it:

* Resana Core: the demo people sign up on Core's pages (the verification codes come from
  Mailpit), the owner creates the organisation and invites the others, and Resana operations
  (an address in ``CORE_STAFF_EMAILS``) moves it to a plan in Core's console and approves the
  company's verification, which the owner asks for on the Platform API;
* Fori: the owner signs in with the authorization-code flow (PKCE) of the ``fori`` client and
  builds branches, requisitions and openings through the API; applicants apply through the
  public API with the code Core texted them (each SMS is a mail in Mailpit).

Running it twice changes nothing: people sign in instead of signing up, and an organisation that
already has branches is left alone. ``--env owner`` prints a token of a seeded person and the
organisation's id instead (``make token``), for curl and the contract fuzzer.
"""

import argparse
import base64
import hashlib
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

CSRF = re.compile(r'name="csrf" value="([^"]+)"')
CODE = re.compile(r"\b(\d{6})\b")
SCOPES = (
    "openid profile fori.profile:read fori.branches:read fori.branches:write "
    "fori.requisitions:read fori.requisitions:write fori.openings:read fori.publications:write "
    "fori.slots:read fori.slots:write fori.applications:read fori.applications:write "
    "fori.decisions:write fori.offers:write fori.hires:read fori.reports:read fori.exports:read "
    "fori.settings:read fori.settings:write"
)
ORG_NAME = "فروشگاه‌های زنجیره‌ای نمونه"
PLAN = "fori-chain"

# key → (name, Core role in the organisation); "owner" creates it, "ops" is Resana operations
PEOPLE = {
    "owner": ("نگار احمدی", "owner"),
    "hq": ("مریم ستاد", "recruiter"),
    "region": ("حمید منطقه", "hiring_manager"),
    "manager": ("علی مدیر", "hiring_manager"),
    "lead": ("سینا سرپرست", "interviewer"),
}

# code, name, district, (lat, lng), manager keys, shift lead keys, capacity templates
BRANCHES: list[tuple[str, str, str, tuple[float, float], list[str], list[str], list[Any]]] = [
    (
        "SDG-01",
        "صادقیه",
        "صادقیه",
        (35.717, 51.333),
        ["manager"],
        ["lead"],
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
        "TJR-02",
        "تجریش",
        "تجریش",
        (35.804, 51.427),
        [],
        [],
        [
            {
                "kind": "group_interview",
                "weekdays": [0, 1, 2, 3, 4, 5],
                "start": "12:00",
                "duration_min": 60,
                "capacity": 4,
            }
        ],
    ),
    (
        "VNK-03",
        "ونک",
        "ونک",
        (35.757, 51.409),
        ["manager"],
        ["lead"],
        [
            {
                "kind": "group_interview",
                "weekdays": [0, 1, 2, 3, 4, 5, 6],
                "start": "10:00",
                "duration_min": 60,
                "capacity": 6,
            }
        ],
    ),
]

SHIFTS = [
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
]

# title, description, employment, monthly pay (rials), headcount per branch code, min shifts a week
REQUISITIONS = [
    (
        "صندوقدار",
        "کار پشت صندوق فروشگاه با آموزش اولیه؛ برخورد خوب با مشتری مهم‌تر از سابقه است.",
        "part_time",
        (150_000_000, 180_000_000),
        {"SDG-01": 2, "TJR-02": 1},
        3,
    ),
    (
        "باریستا",
        "آماده‌کردن نوشیدنی‌ها در کافه‌ی فروشگاه؛ دوره‌ی آموزشی یک‌هفته‌ای داریم.",
        "full_time",
        (170_000_000, 200_000_000),
        {"VNK-03": 2},
        4,
    ),
]

# name, requisition index, branch codes, shifts a week, age band, book the first slot
APPLICANTS = [
    ("مهدیس رضایی", 0, ["SDG-01", "TJR-02"], 4, "adult", True),
    ("امیر حسینی", 0, ["SDG-01"], 5, "adult", True),
    ("زهرا محمدی", 0, ["TJR-02"], 2, "adult", False),
    ("کیان جعفری", 1, ["VNK-03"], 5, "adult", True),
    ("سارا کریمی", 1, ["VNK-03"], 4, "adult", False),
    ("محمد صادقی", 0, ["SDG-01"], 3, "young_worker", False),
]


@dataclass
class Config:
    core: str
    api: str
    mailpit: str
    web: str
    password: str
    domain: str
    ops_email: str
    phone_prefix: str


def csrf_of(page: httpx.Response) -> str:
    found = CSRF.search(page.text)
    if not found:
        raise SystemExit(f"no form on {page.url} ({page.status_code})")
    return found.group(1)


def seen(cfg: Config, address: str) -> set[str]:
    with httpx.Client(base_url=cfg.mailpit, timeout=10) as mail:
        found = mail.get("/api/v1/search", params={"query": f'to:"{address}"', "limit": 100})
    return {m["ID"] for m in found.json().get("messages", [])}


def new_match(cfg: Config, address: str, before: set[str], pattern: re.Pattern[str]) -> str:
    """The first match of ``pattern`` in a message to ``address`` that was not there before."""
    deadline = time.time() + 60
    with httpx.Client(base_url=cfg.mailpit, timeout=10) as mail:
        while time.time() < deadline:
            found = mail.get("/api/v1/search", params={"query": f'to:"{address}"', "limit": 20})
            for item in found.json().get("messages", []):
                if item["ID"] in before:
                    continue
                text = mail.get(f"/api/v1/message/{item['ID']}").json()
                match = pattern.search(f"{text.get('Text', '')}\n{text.get('HTML', '')}")
                if match:
                    return match.group(1)
            time.sleep(1)
    raise SystemExit(f"nothing reached {address}; is Mailpit at {cfg.mailpit}?")


def person(cfg: Config, email: str, name: str) -> httpx.Client:
    """A browser signed in to Core as ``email``, signing the person up the first time."""
    browser = httpx.Client(
        base_url=cfg.core, timeout=30, follow_redirects=False, headers={"Accept-Language": "fa"}
    )
    csrf = csrf_of(browser.get("/signin"))
    before = seen(cfg, email)
    signed_in = browser.post(
        "/signin", data={"email": email, "password": cfg.password, "csrf": csrf, "next": ""}
    )
    if signed_in.status_code in (302, 303):
        return browser
    if not (signed_in.status_code == 200 and 'name="code"' in signed_in.text):
        # no account yet (an account whose address was never confirmed gets a new code instead)
        csrf = csrf_of(browser.get("/signup"))
        signed_up = browser.post(
            "/signup",
            data={
                "name": name,
                "email": email,
                "password": cfg.password,
                "csrf": csrf,
                "accept": "yes",
            },
        )
        if signed_up.status_code != 200:
            raise SystemExit(f"could not sign up {email}: {signed_up.status_code}")
    code = new_match(cfg, email, before, CODE)
    verified = browser.post(
        "/signin/code/verify",
        data={"email": email, "code": code, "csrf": csrf, "purpose": "verify"},
    )
    if verified.status_code not in (302, 303):
        raise SystemExit(f"could not verify {email}: {verified.status_code}")
    return browser


def access_token(cfg: Config, browser: httpx.Client, scope: str = SCOPES) -> str:
    """The authorization-code flow of the console's ``fori`` client (public, PKCE S256)."""
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    redirect = f"{cfg.web}/api/auth/callback"
    params = {
        "response_type": "code",
        "client_id": "fori",
        "redirect_uri": redirect,
        "scope": scope,
        "state": secrets.token_urlsafe(8),
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    answer = browser.get("/oauth/authorize", params=params)
    if answer.status_code == 200 and 'name="decision"' in answer.text:
        answer = browser.post(
            "/oauth/consent",
            data={
                "query": str(httpx.QueryParams(params)),
                "decision": "allow",
                "csrf": csrf_of(answer),
            },
        )
    if answer.status_code not in (302, 303):
        raise SystemExit(f"sign-in was refused: {answer.status_code}")
    code = parse_qs(urlsplit(answer.headers["location"]).query)["code"][0]
    issued = httpx.post(
        f"{cfg.core}/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect,
            "client_id": "fori",
            "code_verifier": verifier,
        },
        timeout=10,
    )
    issued.raise_for_status()
    return str(issued.json()["access_token"])


def platform(cfg: Config, token: str, org_id: str | None = None) -> httpx.Client:
    headers = {"Authorization": f"Bearer {token}"}
    if org_id:
        headers["X-Resana-Org"] = org_id
    return httpx.Client(base_url=f"{cfg.core}/platform/v1", timeout=30, headers=headers)


def organisation(cfg: Config, owner: httpx.Client) -> str:
    with platform(cfg, access_token(cfg, owner, "openid profile")) as core:
        for org in core.get("/me").json().get("orgs") or []:
            if org.get("name") == ORG_NAME:
                return str(org["id"])
        created = core.post(
            "/orgs", json={"name": ORG_NAME}, headers={"Idempotency-Key": uuid.uuid4().hex}
        )
        created.raise_for_status()
        return str(created.json()["id"])


def install_fori(cfg: Config, owner: httpx.Client, org_id: str) -> str:
    """Fori acts for the organisation only once Resana installed it there: Core does so when the
    organisation is created through Fori's sign-in or at a plan change; otherwise the owner
    installs it (Platform API). Answers how it was installed."""
    with platform(cfg, access_token(cfg, owner, "openid profile"), org_id) as core:
        installed = {
            i["product"]: i["source"] for i in ok(core.get(f"/orgs/{org_id}/products"))["items"]
        }
        if "fori" not in installed:
            added = core.put(f"/orgs/{org_id}/products/fori")
            if added.status_code not in (200, 201):
                raise SystemExit(f"could not install Fori for {org_id}: {added.text}")
            installed["fori"] = str(added.json().get("source") or "owner")
        return str(installed["fori"])


def join(
    cfg: Config,
    owner: httpx.Client,
    org_id: str,
    member: httpx.Client,
    email: str,
    name: str,
    role: str,
) -> None:
    with platform(cfg, access_token(cfg, member, "openid profile")) as core:
        if any(o.get("id") == org_id for o in core.get("/me").json().get("orgs") or []):
            return
    before = seen(cfg, email)
    with platform(cfg, access_token(cfg, owner, "openid profile"), org_id) as core:
        core.post(
            f"/orgs/{org_id}/invitations",
            json={"email": email, "role": role, "name": name},
            headers={"Idempotency-Key": uuid.uuid4().hex},
        ).raise_for_status()
    token = new_match(cfg, email, before, re.compile(r"/invitations/([A-Za-z0-9_\-]+)"))
    page = member.get(f"/invitations/{token}")
    member.post(f"/invitations/{token}/accept", data={"csrf": csrf_of(page)})


def set_plan(ops: httpx.Client, org_id: str) -> None:
    page = ops.get("/admin/orgs")
    moved = ops.post(f"/admin/orgs/{org_id}/plan", data={"plan_id": PLAN, "csrf": csrf_of(page)})
    if moved.status_code not in (302, 303):
        raise SystemExit(f"could not move the organisation to {PLAN}: {moved.status_code}")


def national_id() -> str:
    """A company national ID (شناسه ملی) with the check digit Core verifies; fictional."""
    digits = [secrets.randbelow(10) for _ in range(10)]
    digits[0] = 1 + secrets.randbelow(9)
    tens = digits[9] + 2
    weights = (29, 27, 23, 19, 17, 29, 27, 23, 19, 17)
    remainder = sum((d + tens) * w for d, w in zip(digits, weights, strict=True)) % 11
    return "".join(map(str, digits)) + str(0 if remainder == 10 else remainder)


def verify_company(cfg: Config, owner: httpx.Client, ops: httpx.Client, org_id: str) -> None:
    """The owner asks Resana to verify the company and Resana operations approve it, over the
    Platform API (Resana's job board lists verified companies only). Skipped once verified."""
    with platform(cfg, access_token(cfg, owner, "openid profile"), org_id) as core:
        state = ok(core.get(f"/orgs/{org_id}/verification"))
        if state["company_verified"]:
            return
        if (state.get("request") or {}).get("status") != "pending":
            ok(
                core.post(
                    f"/orgs/{org_id}/verification",
                    json={"legal_name": ORG_NAME, "national_id": national_id()},
                    headers=key(),
                ),
                201,
            )
    # core.admin: Core's staff-only scope, which a token gets only when it names it
    with platform(cfg, access_token(cfg, ops, "openid profile core.admin")) as core:
        ok(
            core.post(
                f"/admin/orgs/{org_id}/verification",
                json={"approve": True, "note": "داده‌ی نمایشی"},
                headers=key(),
            )
        )


def ok(response: httpx.Response, status: int = 200) -> Any:
    if response.status_code != status:
        raise SystemExit(f"{response.request.method} {response.request.url.path}: {response.text}")
    return response.json()


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def build(
    cfg: Config, api: httpx.Client, public: httpx.Client, users: dict[str, str]
) -> dict[str, int]:
    """Branches, requisitions and openings as the owner (``api``); applications as applicants
    (``public``: the public routes take no staff token)."""
    region = ok(
        api.post("/v1/regions", json={"name": "غرب تهران", "manager_user_ids": [users["region"]]}),
        201,
    )
    ids: dict[str, str] = {}
    for code, name, district, (lat, lng), managers, leads, templates in BRANCHES:
        branch = ok(
            api.post(
                "/v1/branches",
                json={
                    "code": code,
                    "name": name,
                    "region_id": region["id"],
                    "city": "تهران",
                    "district": district,
                    "address_text": f"تهران، {district}، خیابان اصلی، پلاک ۱۲",
                    "geo": {"lat": lat, "lng": lng},
                },
            ),
            201,
        )
        ids[code] = branch["id"]
        if managers or leads:
            ok(
                api.put(
                    f"/v1/branches/{branch['id']}/staff",
                    json={
                        "managers": [users[k] for k in managers],
                        "shift_leads": [users[k] for k in leads],
                    },
                )
            )
        etag = api.get(f"/v1/branches/{branch['id']}").headers["etag"]
        ok(
            api.put(
                f"/v1/branches/{branch['id']}/capacity-templates",
                json={"items": templates},
                headers={"If-Match": etag},
            )
        )
    opened: list[dict[str, Any]] = []
    for title, description, employment, (low, high), headcount, min_shifts in REQUISITIONS:
        created = ok(
            api.post(
                "/v1/requisitions",
                json={
                    "title": title,
                    "description": description,
                    "employment_type": employment,
                    "pay": {"min": low, "max": high, "period": "monthly", "insurance": True},
                    "shifts": SHIFTS,
                    "required_documents": ["national_id_card", "health_card"],
                    "allocations": [
                        {"branch_id": ids[c], "headcount": n} for c, n in headcount.items()
                    ],
                    "rules": [{"type": "shift_coverage", "params": {"min_per_week": min_shifts}}],
                    "channels": ["resana", "own_channel", "guided_manual", "qr"],
                },
                headers=key(),
            ),
            201,
        )
        opened.append(ok(api.post(f"/v1/requisitions/{created['id']}/open", headers=key())))
    booked = 0
    for i, (name, req, codes, shifts, age, book) in enumerate(APPLICANTS):
        phone = f"{cfg.phone_prefix}{i + 1:02d}"
        ip = {"X-Forwarded-For": f"10.20.0.{i + 1}"}
        requisition = opened[req]
        slug = next(o["slug"] for o in requisition["openings"] if o["branch_id"] == ids[codes[0]])
        ad = ok(public.get(f"/v1/public/openings/{slug}", headers=ip))
        box = f"98{phone[1:]}@sms.localhost"  # Core's e-mail-to-SMS gateway (CORE_SMS_SMTP_DOMAIN)
        before = seen(cfg, box)
        otp = ok(public.post("/v1/public/otp", json={"phone": phone}, headers=ip), 201)
        code = new_match(cfg, box, before, CODE)
        proof = ok(
            public.post(
                "/v1/public/otp/verify", json={"otp_id": otp["otp_id"], "code": code}, headers=ip
            )
        )
        result = ok(
            public.post(
                "/v1/public/applications",
                json={
                    "requisition_id": requisition["id"],
                    "otp_verification": proof["otp_verification"],
                    "name": name,
                    "branch_prefs": [ids[c] for c in codes],
                    "shift_availability": ["morning", "evening"],
                    "answers": [
                        {"question_id": "legal_age_band", "value": age},
                        {"question_id": "shift_coverage", "value": shifts},
                        {"question_id": "experience_same_role", "value": "under_1y"},
                    ],
                    "consent": {"notice_version": ad["notice_version"], "pool_opt_in": i % 2 == 0},
                },
                headers={**key(), **ip},
            ),
            201,
        )
        if book and result["slots"]:
            path = f"/v1/public/applications/{result['candidate_token']}/bookings"
            held = ok(
                public.post(
                    path, json={"slot_id": result["slots"][0]["slot_id"]}, headers={**key(), **ip}
                )
            )
            ok(public.post(path, json={"hold_token": held["hold_token"]}, headers={**key(), **ip}))
            booked += 1
    return {
        "branches": len(ids),
        "requisitions": len(opened),
        "applications": len(APPLICANTS),
        "bookings": booked,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--core", default="http://localhost:8080")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--mailpit", default="http://localhost:8025")
    parser.add_argument("--web", default="http://localhost:3000", help="the console (redirects)")
    parser.add_argument("--password", default="Fori-Demo-Pass-2026")
    parser.add_argument("--domain", default="fori.localhost")
    parser.add_argument("--ops-email", default="ops@fori.localhost", help="in CORE_STAFF_EMAILS")
    parser.add_argument("--phone-prefix", default="091200001", help="applicants' numbers")
    parser.add_argument(
        "--env",
        metavar="PERSON",
        choices=sorted(PEOPLE),
        help="seed nothing; print TOKEN=… and ORG=… for that seeded person (make token)",
    )
    args = parser.parse_args()
    cfg = Config(
        args.core,
        args.api,
        args.mailpit,
        args.web,
        args.password,
        args.domain,
        args.ops_email,
        args.phone_prefix,
    )

    if args.env:
        browser = person(cfg, f"{args.env}@{cfg.domain}", PEOPLE[args.env][0])
        with platform(cfg, access_token(cfg, browser, "openid profile")) as core:
            orgs = core.get("/me").json().get("orgs") or []
        org_id = next((str(o["id"]) for o in orgs if o.get("name") == ORG_NAME), "")
        if not org_id:
            raise SystemExit(f"{args.env}@{cfg.domain} is not in {ORG_NAME}; run make seed-demo")
        print(f"TOKEN={access_token(cfg, browser)}\nORG={org_id}")
        return

    browsers = {k: person(cfg, f"{k}@{cfg.domain}", name) for k, (name, _) in PEOPLE.items()}
    org_id = organisation(cfg, browsers["owner"])
    for k, (name, role) in PEOPLE.items():
        if k != "owner":
            join(cfg, browsers["owner"], org_id, browsers[k], f"{k}@{cfg.domain}", name, role)
    ops = person(cfg, cfg.ops_email, "عملیات رسانا")
    set_plan(ops, org_id)
    print(f"Fori is installed for {ORG_NAME}: {install_fori(cfg, browsers['owner'], org_id)}")
    verify_company(cfg, browsers["owner"], ops, org_id)
    users = {}
    for k, browser in browsers.items():
        with platform(cfg, access_token(cfg, browser, "openid profile")) as core:
            users[k] = str(core.get("/me").json()["sub"])
    token = access_token(cfg, browsers["owner"])
    with (
        httpx.Client(
            base_url=cfg.api,
            timeout=60,
            headers={"Authorization": f"Bearer {token}", "X-Resana-Org": org_id},
        ) as api,
        httpx.Client(base_url=cfg.api, timeout=60) as public,
    ):
        if ok(api.get("/v1/branches")).get("items"):
            print(f"seed skipped: {ORG_NAME} ({org_id}) already has branches")
            return
        counts = build(cfg, api, public, users)
    print(f"seeded {ORG_NAME} ({org_id}): {counts}; sign in as owner@{cfg.domain}")


if __name__ == "__main__":
    main()
