"""Core v2 has no structured screening callback. A legacy adapter may provide one."""

from typing import Any

import pytest

from fori_api.errors import Problem
from fori_api.events.handlers import on_voice_screening_completed, topics
from fori_api.ids import new_id
from fori_api.models.agents import VoiceScreening
from fori_api.models.candidates import Application
from fori_api.services import voice
from fori_api.settings import get_settings

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


async def test_voice_requires_a_dispatcher_and_a_matching_screening(
    shop: Any, core: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    application_id = await shop.person("نیلوفر کریمی")
    ref = new_id("vsc")
    async with shop.session() as session:
        application = await session.get_one(Application, application_id)
        application.answers = {"shift_coverage": 5}
        session.add(
            VoiceScreening(
                id=ref,
                tenant_id=shop.org,
                application_id=application_id,
                question_ids=["shift_coverage", "document:health_card"],
                requested_by="manager",
            )
        )

    data = {
        "ref": ref,
        "status": "completed",
        "answers": [
            {"question_id": "shift_coverage", "value": 3},
            {"question_id": "document:health_card", "value": "have"},
            {"question_id": "not_asked", "value": "yes"},
        ],
    }

    async def deliver(tenant: str) -> None:
        async with shop.session() as session:
            await on_voice_screening_completed(
                session, core, {"data": data | {"tenant_id": tenant}}
            )

    for legacy, enabled in [(False, False), (False, True), (True, False)]:
        monkeypatch.setattr(settings, "legacy_core_integrations", legacy)
        monkeypatch.setattr(settings, "voice_screening", enabled)
        assert "core.realtime" not in topics(settings)
        with pytest.raises(Problem) as exc:
            voice.enabled()
        assert exc.value.slug == "integration-unavailable"
        await deliver(shop.org)

    monkeypatch.setattr(settings, "voice_screening", True)
    assert "core.realtime" in topics(settings)
    voice.enabled()
    await deliver("another_org")
    async with shop.session() as session:
        assert (await session.get_one(VoiceScreening, ref)).status == "requested"
    await deliver(shop.org)
    await deliver(shop.org)
    async with shop.session() as session:
        assert (await session.get_one(VoiceScreening, ref)).status == "completed"
        application = await session.get_one(Application, application_id)
        assert application.answers == {"shift_coverage": 5, "document:health_card": "have"}
        assert application.needs_human_check
