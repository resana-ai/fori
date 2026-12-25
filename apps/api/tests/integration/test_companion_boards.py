"""Job boards without an API are done by the browser the company paired in the old Core (only with
``FORI_LEGACY_CORE_INTEGRATIONS``): it posts the ad with the company's own board account, reads
the applicants into the review queue and closes the ad when the opening closes. Nobody posts,
pastes a link or removes an ad by hand. Without the setting these boards are posted by hand with
the guided pack (``test_channels_on_core_v2.py``)."""

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api.db import system_session
from fori_api.errors import Problem
from fori_api.events.consumer import handle
from fori_api.events.handlers import HANDLERS
from fori_api.models.candidates import Applicant, Application
from fori_api.models.decisions import DocumentRequest
from fori_api.models.hiring import Publication
from fori_api.models.work import Task
from fori_common.cloudevents import dumps

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


@pytest.fixture
def platform(legacy: Any) -> Any:
    """The old Core's browser companion (the stub), as these tests name it."""
    return legacy


AD = "https://divar.ir/v/cashier-sadeghieh/AbCd123"
MANAGE = "https://divar.ir/my-divar/my-posts/AbCd123"
APPLICANTS = "https://divar.ir/my-divar/my-posts/AbCd123/applicants"
PEOPLE = [
    {"name": "مهسا کریمی", "phone": "09121112233", "external_id": "701", "note": "ساکن صادقیه"},
    {
        "name": "رضا احمدی",
        "phone": "۰۹۳۵۴۴۴۵۵۶۶",
        "profile_url": "https://divar.ir/applicant/88",
        "applied_at": "2026-10-20T08:30:00Z",
        "resume_file_id": "file_01JDQ3R8WZK5V0Y3B6N4M2X7TA",
        "resume_name": "reza.pdf",
    },
    {"name": "بدون شماره", "email": "no.phone@example.com", "external_id": "703"},
]


def tasks(platform: Any, ref: str, kind: str) -> list[dict[str, Any]]:
    return [t for t in platform.companion.values() if t["ref"] == ref and t["kind"] == kind]


async def report(app: Any, platform: Any, task_id: str, **outcome: Any) -> None:
    event = platform.companion_finish(task_id, **outcome)
    assert await handle(app.state.sessionmaker, app.state.platform, HANDLERS, dumps(event))


async def publication(app: Any, publication_id: str) -> Publication:
    async with system_session(app.state.sessionmaker) as session:
        row = await session.get(Publication, publication_id)
        assert row is not None
        return row


async def board_applications(app: Any, publication_id: str) -> list[Application]:
    async with system_session(app.state.sessionmaker) as session:
        return list(
            (
                await session.scalars(
                    select(Application).where(Application.publication_id == publication_id)
                )
            ).all()
        )


async def test_a_board_ad_is_posted_read_and_closed_by_the_paired_browser(
    app: Any,
    platform: Any,
    world: dict[str, Any],
    client: AsyncClient,
    as_user: Callable[..., Any],
    h: Any,
) -> None:
    opening_id = world["openings"][world["a"]]
    channels = {c["channel"]: c for c in await h.ok(await client.get("/v1/channels"))}
    assert channels["board:divar"]["mode"] == "companion"
    assert channels["board:jobinja"]["mode"] == "companion"
    assert channels["board:divar"]["companion"]["online"] == 1
    assert "guided_manual" not in channels

    posted = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:divar"},
            headers=h.key(),
        ),
        201,
    )
    assert (posted["mode"], posted["status"], posted["links"]) == ("companion", "publishing", {})
    [task] = tasks(platform, posted["id"], "publish_job")
    assert task["provider"] == "divar"
    assert task["idempotency_key"].startswith(f"publish:{posted['id']}:")
    job = task["payload"]["job"]
    assert job["title"] == "استخدام صندوقدار — صادقیه"
    assert job["apply_url"] == posted["short_link"]
    assert posted["short_link"] in job["description"]
    assert job["salary"] == {
        "min": 150_000_000,
        "max": 180_000_000,
        "currency": "IRR",
        "period": "monthly",
    }
    assert (job["city"], job["employment_type"], job["remote_type"]) == (
        "تهران",
        "part_time",
        "onsite",
    )
    assert (job["company"], job["headcount"], job["locale"]) == ("شرکت آزمایشی", 1, "fa")
    assert job["careers_url"].endswith(f"/j/{world['slug_a']}")
    assert task["payload"]["publication_id"] == posted["id"]
    async with system_session(app.state.sessionmaker) as session:
        assert (await session.scalars(select(Task).where(Task.ref == posted["id"]))).all() == []

    again = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:divar"},
            headers=h.key(),
        ),
        201,
    )
    assert again["id"] == posted["id"]
    assert len(tasks(platform, posted["id"], "publish_job")) == 1
    early = await client.post(f"/v1/publications/{posted['id']}/sync", headers=h.key())
    assert early.status_code == 409

    await report(
        app,
        platform,
        task["id"],
        result={
            "url": AD,
            "manage_url": MANAGE,
            "applicants_url": APPLICANTS,
            "filled": ["title", "description", "city"],
        },
    )
    live = next(
        p
        for p in await h.ok(await client.get(f"/v1/openings/{opening_id}/publications"))
        if p["id"] == posted["id"]
    )
    assert (live["status"], live["external_url"], live["error"]) == ("live", AD, None)
    assert live["links"] == {"manage_url": MANAGE, "applicants_url": APPLICANTS}
    shown = await h.ok(await client.get(f"/v1/openings/{opening_id}/companion"))
    assert shown["available"] is True
    assert [(t["kind"], t["status"]) for t in shown["tasks"]] == [("publish_job", "done")]

    synced = await h.ok(
        await client.post(f"/v1/publications/{posted['id']}/sync", headers=h.key()), 202
    )
    [sync] = tasks(platform, posted["id"], "sync_applicants")
    assert synced == {"publication_id": posted["id"], "queued": True, "task_id": sync["id"]}
    assert sync["payload"] == {"url": APPLICANTS, "publication_id": posted["id"]}
    await report(app, platform, sync["id"], result={"applicants": PEOPLE})
    first = await board_applications(app, posted["id"])
    assert sorted(a.status for a in first) == ["needs_review", "needs_review"]
    for application in first:
        assert "imported" in application.labels
        assert "from:divar" in application.labels
        assert all("0912" not in label and "divar.ir" not in label for label in application.labels)
    row = await publication(app, posted["id"])
    assert row.applies == 2
    assert row.synced_at is not None
    async with system_session(app.state.sessionmaker) as session:
        names = sorted((await session.scalars(select(Applicant.name))).all())
        resumes = (await session.scalars(select(DocumentRequest))).all()
    assert "بدون شماره" not in names
    [resume] = resumes
    assert resume.items[0]["doc_type"] == "resume"
    assert resume.items[0]["files"][0]["file_id"] == PEOPLE[1]["resume_file_id"]

    second = await distribution_sync(app, platform, posted["id"])
    await report(app, platform, second, result={"applicants": PEOPLE})
    assert len(await board_applications(app, posted["id"])) == 2
    assert (await publication(app, posted["id"])).applies == 2

    await h.ok(await client.post(f"/v1/openings/{opening_id}/close", headers=h.key()))
    [removal] = tasks(platform, posted["id"], "remove_job")
    assert removal["payload"]["url"] == MANAGE
    closing = await publication(app, posted["id"])
    assert closing.status == "removal_pending"
    assert closing.error == "waiting for a paired browser to close the ad on divar"
    await report(app, platform, removal["id"], result={"closed": True})
    closed = await publication(app, posted["id"])
    assert (closed.status, closed.error) == ("removed", None)
    assert closed.removed_at is not None


async def distribution_sync(app: Any, platform: Any, publication_id: str) -> str:
    from fori_api.services import distribution

    async with system_session(app.state.sessionmaker) as session:
        row = await session.get(Publication, publication_id)
        assert row is not None
        task = await distribution.request_sync(
            app.state.platform, row, key=f"sync:{publication_id}:again"
        )
    assert task is not None
    return str(task["id"])


async def test_a_post_the_board_refused_fails_with_the_reason_and_can_be_posted_again(
    app: Any,
    platform: Any,
    world: dict[str, Any],
    client: AsyncClient,
    h: Any,
) -> None:
    opening_id = world["openings"][world["a"]]
    posted = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:jobinja"},
            headers=h.key(),
        ),
        201,
    )
    [task] = tasks(platform, posted["id"], "publish_job")
    await report(
        app,
        platform,
        task["id"],
        error="The board asked for a sign-in the browser does not have",
        error_code="sign_in_required",
    )
    failed = await publication(app, posted["id"])
    assert failed.status == "failed"
    assert failed.error == "The board asked for a sign-in the browser does not have"

    retried = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:jobinja"},
            headers=h.key(),
        ),
        201,
    )
    assert (retried["id"], retried["status"], retried["error"]) == (
        posted["id"],
        "publishing",
        None,
    )
    assert len(tasks(platform, posted["id"], "publish_job")) == 2

    await h.ok(await client.post(f"/v1/openings/{opening_id}/close", headers=h.key()))
    cancelled = [t["status"] for t in tasks(platform, posted["id"], "publish_job")]
    assert cancelled == ["failed", "cancelled"]
    assert tasks(platform, posted["id"], "remove_job") == []
    assert (await publication(app, posted["id"])).status == "closed"


async def test_core_refusing_the_task_fails_the_post_and_manual_posting_is_only_by_name(
    app: Any,
    platform: Any,
    world: dict[str, Any],
    client: AsyncClient,
    h: Any,
) -> None:
    opening_id = world["openings"][world["a"]]
    platform.companion_refuse = Problem(
        422, "validation-error", "The browser companion did not take the task", detail="too big"
    )
    refused = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:karboom"},
            headers=h.key(),
        ),
        201,
    )
    assert (refused["status"], refused["error"]) == ("failed", "too big")

    by_hand = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:e-estekhdam", "mode": "guided_manual"},
            headers=h.key(),
        ),
        201,
    )
    assert (by_hand["mode"], by_hand["status"]) == ("guided_manual", "awaiting_manual")
    assert tasks(platform, by_hand["id"], "publish_job") == []


async def test_the_scheduler_reads_applicants_every_six_hours_and_settles_missed_results(
    app: Any,
    platform: Any,
    world: dict[str, Any],
    client: AsyncClient,
    h: Any,
) -> None:
    from datetime import timedelta

    from fori_api import clock
    from fori_api.services import distribution

    opening_id = world["openings"][world["a"]]
    posted = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:divar"},
            headers=h.key(),
        ),
        201,
    )
    [task] = tasks(platform, posted["id"], "publish_job")
    platform.companion_finish(
        task["id"], result={"url": AD, "manage_url": MANAGE, "applicants_url": APPLICANTS}
    )
    assert await distribution.companion_due(app.state.sessionmaker, app.state.platform) == 0
    later = clock.now() + timedelta(minutes=11)
    clock.freeze(later)
    assert await distribution.companion_due(app.state.sessionmaker, app.state.platform) == 1
    assert (await publication(app, posted["id"])).status == "live"

    assert await distribution.companion_due(app.state.sessionmaker, app.state.platform) == 1
    [sync] = tasks(platform, posted["id"], "sync_applicants")
    assert await distribution.companion_due(app.state.sessionmaker, app.state.platform) == 0
    await report(app, platform, sync["id"], result={"applicants": PEOPLE[:1]})
    assert await distribution.companion_due(app.state.sessionmaker, app.state.platform) == 0
    clock.freeze(later + timedelta(hours=6, minutes=1))
    assert await distribution.companion_due(app.state.sessionmaker, app.state.platform) == 1
    assert len(tasks(platform, posted["id"], "sync_applicants")) == 2


async def test_erasing_a_board_applicant_takes_their_key_and_resume_with_them(
    app: Any,
    platform: Any,
    world: dict[str, Any],
    client: AsyncClient,
    h: Any,
) -> None:
    from fori_api.services import privacy

    opening_id = world["openings"][world["a"]]
    posted = await h.ok(
        await client.post(
            f"/v1/openings/{opening_id}/publications",
            json={"channel": "board:divar"},
            headers=h.key(),
        ),
        201,
    )
    [task] = tasks(platform, posted["id"], "publish_job")
    await report(
        app,
        platform,
        task["id"],
        result={"url": AD, "manage_url": MANAGE, "applicants_url": APPLICANTS},
    )
    await h.ok(await client.post(f"/v1/publications/{posted['id']}/sync", headers=h.key()), 202)
    [sync] = tasks(platform, posted["id"], "sync_applicants")
    await report(app, platform, sync["id"], result={"applicants": PEOPLE[:2]})
    async with system_session(app.state.sessionmaker) as session:
        mahsa = await session.scalar(select(Applicant).where(Applicant.name == "مهسا کریمی"))
        reza = await session.scalar(select(Applicant).where(Applicant.name == "رضا احمدی"))
        assert mahsa is not None
        assert reza is not None
        await privacy.anonymize_applicant(session, app.state.platform, mahsa)
        await privacy.erase_applicant(session, app.state.platform, reza, reason="dsr")
    left = await board_applications(app, posted["id"])
    assert len(left) == 1
    assert not [label for label in left[0].labels if label.startswith("src:")]
    deleted = [kw["file_id"] for name, kw in platform.calls if name == "delete_file"]
    assert PEOPLE[1]["resume_file_id"] in deleted
    async with system_session(app.state.sessionmaker) as session:
        assert (await session.scalars(select(DocumentRequest))).all() == []
