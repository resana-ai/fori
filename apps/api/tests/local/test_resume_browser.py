"""Press real Apply controls with and without JavaScript in an isolated browser.

Set FORI_BROWSER_CHECK=1 and CHROMIUM after building the standalone Apply app.
The synthetic Core boundary verifies test codes in memory. Delivery is never started.
"""

import asyncio
import json
import os
import secrets
import socket
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from sqlalchemy import select

from fori_api import clock
from fori_api.domain.rules import normalize_rules, rules_to_json
from fori_api.ids import new_id
from fori_api.models import Branch
from fori_api.models.candidates import Application, ApplySession
from fori_api.models.hiring import Opening, Requisition, RuleSet
from fori_api.models.scheduling import ScheduledMessage
from fori_api.models.work import FunnelEvent
from fori_api.services import apply
from fori_api.services.common import phone_keys

APPLY = Path(__file__).resolve().parents[3] / "apply"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.anyio,
    pytest.mark.skipif(
        os.environ.get("FORI_BROWSER_CHECK") != "1", reason="Needs built Apply and Chromium"
    ),
]


@pytest.mark.parametrize("poster", [False, True], ids=["walk-in", "branch"])
async def test_public_entry(
    poster: bool, app: FastAPI, shop: Any, core: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await asyncio.to_thread((APPLY / ".next/standalone/apps/apply/server.js").is_file)
    clock.reset()
    phone = "+989120000181"
    other_phone = "+989120000182"
    digits = str(secrets.randbelow(90000) + 10000)
    pending: set[str] = set()

    async def send_otp(*, destination: str, purpose: str, binding: str) -> Any:
        assert purpose in ({"fori_apply", "fori_portal"} if poster else {"fori_apply"})
        assert destination in {phone, other_phone}
        challenge = new_id("otp")
        pending.add(challenge)
        return SimpleNamespace(id=challenge)

    async def verify_otp(*, otp_id: str, code: str) -> Any:
        if otp_id in pending and code == digits:
            pending.remove(otp_id)
            return SimpleNamespace(verified=True)
        return None

    monkeypatch.setattr(core, "send_otp", send_otp, raising=False)
    monkeypatch.setattr(core, "verify_otp", verify_otp, raising=False)
    async with shop.session() as db:
        opening = await db.get(Opening, shop.openings["here"])
        assert opening
        requisition = await db.get(Requisition, shop.requisition)
        assert requisition
        requisition.rule_set_version = 1
        rules = normalize_rules(
            [
                {"type": "document_declared", "params": {"doc_type": "health_card"}},
                {"type": "custom_yes_no", "params": {"question": "Can you work weekends?"}},
                {"type": "shift_coverage", "params": {"min_per_week": 3}},
            ]
        )
        db.add(
            RuleSet(
                id=new_id("rls"),
                tenant_id=shop.org,
                requisition_id=shop.requisition,
                version=1,
                rules=rules_to_json(rules),
                ordering=["applied_at"],
                lint_version="local",
            )
        )
        row = await apply.start_session(db, opening=opening, tracking_code=None, channel="web")
        row.phone_hash = phone_keys(shop.org, phone)[0]
        row.step = "walk_in"
        row.answers_partial = {"walk_in": {"branch_id": opening.branch_id}}
        sid, slug = row.id, opening.slug
        branch = await db.get(Branch, opening.branch_id)
        assert branch
        code = branch.public_code if poster else None

    config = uvicorn.Config(app, lifespan="off", access_log=False, log_level="warning", ws="none")
    server = uvicorn.Server(config)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen()
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            browser = await asyncio.create_subprocess_exec(
                "node",
                "e2e/resume.mjs",
                cwd=APPLY,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
            )
            try:
                scenario = json.dumps(
                    {
                        "port": port,
                        "phone": phone,
                        "otherPhone": other_phone,
                        "digits": digits,
                        "sid": sid,
                        "slug": slug,
                        "poster": code,
                    }
                ).encode()
                output, _ = await asyncio.wait_for(browser.communicate(scenario), timeout=142)
            finally:
                if browser.returncode is None:
                    browser.kill()
                    await browser.wait()
            assert browser.returncode == 0, output.decode()[:320]
            assert json.loads(output) == {"resumed": True}
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=10)
    async with shop.session() as db:
        if poster:
            application = (await db.scalars(select(Application))).one()
            assert application.answers_fixed
            assert application.answers["shift_coverage"] == 5
            assert application.status == "eligible"
            assert (
                await db.scalars(
                    select(ScheduledMessage).where(
                        ScheduledMessage.kind == "portal_link",
                        ScheduledMessage.application_id == application.id,
                    )
                )
            ).one()
            assert not pending
            return
        saved = await db.get(ApplySession, sid)
        assert saved
        assert saved.submitted_at is not None
        application = (await db.scalars(select(Application))).one()
        assert application.source_channel == "walk_in"
        assert application.branch_prefs == [shop.branches["here"]]
        assert application.shift_availability == ["morning"]
        assert application.answers["legal_age_band"] == "adult"
        assert application.answers["document:health_card"] == "getting"
        assert application.answers["custom:1"] == "yes"
        assert application.answers["shift_coverage"] == 4
        assert application.answers["earliest_start"] == "2030-03-07"
        assert (await db.scalars(select(FunnelEvent).where(FunnelEvent.kind == "under_age"))).one()
        assert (
            await db.scalars(
                select(ApplySession).where(
                    ApplySession.phone_hash == phone_keys(shop.org, other_phone)[0]
                )
            )
        ).first() is None
    assert not pending
    assert not any(n.template == "fori.continue_apply" for n in core.notices)
