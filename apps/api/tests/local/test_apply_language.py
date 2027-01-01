"""The applicant sees the published conditions and the actual reason for each result."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from fori_api.domain.rules import Rule, normalize_rules, rules_to_json
from fori_api.ids import new_id
from fori_api.models import Application, Opening, Requisition
from fori_api.models.candidates import EligibilityResult
from fori_api.models.hiring import RuleSet
from fori_api.services import screening, tokens

pytestmark = [pytest.mark.integration, pytest.mark.anyio]


def version(shop: Any, number: int, rules: list[Rule]) -> RuleSet:
    return RuleSet(
        id=new_id("rls"),
        tenant_id=shop.org,
        requisition_id=shop.requisition,
        version=number,
        rules=rules_to_json(rules),
        ordering=["applied_at"],
        lint_version="local",
    )


async def test_opening_translates_only_generated_rules(client: AsyncClient, shop: Any) -> None:
    custom = "کارت بهداشت را روز اول همراه بیاورید."
    rules = normalize_rules(
        [
            {"type": "shift_coverage", "params": {"min_per_week": 3, "until": "2027-04-04"}},
            {
                "type": "document_declared",
                "params": {"doc_type": "health_card"},
                "candidate_text": custom,
            },
            {"type": "custom_yes_no", "params": {"question": "Can you work weekends?"}},
        ]
    )
    async with shop.session() as db:
        job = await db.get(Requisition, shop.requisition)
        opening = await db.get(Opening, shop.openings["here"])
        assert job
        assert opening
        job.rule_set_version = 1
        db.add(version(shop, 1, rules))
        path = f"/v1/public/openings/{opening.slug}"

    english = await client.get(path, headers={"Accept-Language": "en-GB,en;q=0.8"})
    assert english.status_code == 200
    text = {item["type"]: item["candidate_text"] for item in english.json()["rules"]}
    assert "3 shifts" in text["shift_coverage"]
    assert "15 Farvardin" in text["shift_coverage"]
    assert text["document_declared"] == custom
    assert "Can you work weekends?" in text["custom_yes_no"]
    assert "Yes" in text["custom_yes_no"]
    assert "order" in english.json()["ordering_text"]
    assert "accept-language" in english.headers["vary"].lower()
    persian = await client.get(path)
    assert persian.status_code == 200
    assert [item["candidate_text"] for item in persian.json()["rules"]] == [
        rule.candidate_text for rule in rules
    ]
    assert "accept-language" in persian.headers["vary"].lower()


async def test_portal_keeps_the_evaluated_shift_limits_across_edits(
    client: AsyncClient, shop: Any
) -> None:
    person = await shop.person("Sample", prefs=("here", "near"), status="not_eligible")
    rules = normalize_rules(
        [
            {
                "type": "shift_coverage",
                "params": {"min_per_week": 3, "until": "2027-04-04"},
                "branch_ids": [shop.branches["here"]],
            },
            {
                "type": "shift_coverage",
                "params": {"min_per_week": 4},
                "branch_ids": [shop.branches["near"]],
            },
        ]
    )
    async with shop.session() as db:
        job = await db.get(Requisition, shop.requisition)
        row = await db.get(Application, person)
        assert job
        assert row
        row.answers = {"legal_age_band": "adult", "shift_coverage": 1}
        job.rule_set_version = 1
        db.add(version(shop, 1, rules))
        await db.flush()
        await screening.evaluate_application(db, row, job, trigger="submit")
        original = row.verdicts
        token = await tokens.issue(db, row, "portal")
        job.rule_set_version = 2
        updated = normalize_rules([{"type": "shift_coverage", "params": {"min_per_week": 6}}])
        db.add(version(shop, 2, updated))

    path = f"/v1/public/me/{token}"
    english = await client.get(path, headers={"Accept-Language": "en-US"})
    assert english.status_code == 200
    [card] = english.json()["applications"]
    assert card["status"] == "not_eligible"
    assert card["actions"]["fix_answers"]
    here, near = card["verdicts"]
    assert "3 shifts" in here["candidate_text"]
    assert "15 Farvardin" in here["candidate_text"]
    assert "4 shifts" in near["candidate_text"]
    assert "Farvardin" not in near["candidate_text"]
    for item in (here, near):
        assert "selected 1" in item["candidate_text"]
        assert "6 shifts" not in item["candidate_text"]
        assert item["result"] == "not_eligible"

    persian = await client.get(path)
    [translated] = persian.json()["applications"]
    assert [v["candidate_text"] for v in translated["verdicts"]] == [
        v["candidate_text"] for v in original
    ]
    async with shop.session() as db:
        saved = await db.get(Application, person)
        assert saved
        assert saved.rule_set_version == 1
        assert saved.verdicts == original
        assert (await db.scalars(select(EligibilityResult))).one().verdicts == original


async def test_portal_keeps_an_unrecognised_historical_reason(
    client: AsyncClient, shop: Any
) -> None:
    person = await shop.person("Sample", status="needs_review")
    async with shop.session() as db:
        row = await db.get(Application, person)
        assert row
        row.verdicts = [
            {
                "branch_id": shop.branches["here"],
                "result": "unknown",
                "rule_type": "legal_min_age",
                "candidate_text": "Earlier explanation",
            }
        ]
        token = await tokens.issue(db, row, "portal")
    response = await client.get(f"/v1/public/me/{token}", headers={"Accept-Language": "en"})
    [card] = response.json()["applications"]
    assert card["verdicts"][0]["candidate_text"] == "Earlier explanation"


@pytest.mark.parametrize(
    ("kind", "params", "fields", "result", "detail"),
    [
        ("legal_min_age", {}, {"legal_age_band": "not_sure"}, "unknown", "age group"),
        ("young_worker_limits", {}, {"legal_age_band": "young_worker"}, "not_eligible", "22:00"),
        ("shift_coverage", {"min_per_week": 3}, {}, "unknown", "how many shifts"),
        ("shift_coverage", {"min_per_week": 3}, {"shift_coverage": 5}, "not_eligible", "None"),
        ("start_by", {"date": "2027-04-04"}, {}, "unknown", "earliest date"),
        (
            "start_by",
            {"date": "2027-04-04"},
            {"earliest_start": "2027-04-05"},
            "not_eligible",
            "16 Farvardin",
        ),
        ("document_declared", {"doc_type": "health_card"}, {}, "unknown", "health card"),
        (
            "document_declared",
            {"doc_type": "work_permit"},
            {"document:work_permit": "no"},
            "not_eligible",
            "work permit",
        ),
        ("experience_declared", {"min_band": "1_3y"}, {}, "unknown", "how much experience"),
        (
            "experience_declared",
            {"min_band": "over_3y"},
            {"experience_same_role": "under_1y"},
            "not_eligible",
            "more than three years",
        ),
        ("custom_yes_no", {"question": "Weekend work?"}, {}, "unknown", "Weekend work?"),
        (
            "custom_yes_no",
            {"question": "Weekend work?"},
            {"custom:1": "no"},
            "not_eligible",
            "Weekend work?",
        ),
    ],
)
async def test_portal_explains_the_saved_outcome(
    client: AsyncClient,
    shop: Any,
    kind: str,
    params: dict[str, Any],
    fields: dict[str, Any],
    result: str,
    detail: str,
) -> None:
    shifts: tuple[str, ...] = ("night",) if kind == "young_worker_limits" else ("morning",)
    if kind == "shift_coverage" and fields:
        shifts = ()
    status = "needs_review" if result == "unknown" else "not_eligible"
    person = await shop.person("Sample", status=status, shifts=shifts)
    async with shop.session() as db:
        job = await db.get(Requisition, shop.requisition)
        row = await db.get(Application, person)
        assert job
        assert row
        if kind not in {"legal_min_age", "young_worker_limits"}:
            job.rule_set_version = 1
            rules = normalize_rules([{"type": kind, "params": params}])
            db.add(version(shop, 1, rules))
            await db.flush()
        row.answers = {"legal_age_band": "adult", **fields}
        await screening.evaluate_application(db, row, job, trigger="submit")
        token = await tokens.issue(db, row, "portal")
        [original] = row.verdicts
    assert original["rule_type"] == kind
    assert original["result"] == result
    response = await client.get(f"/v1/public/me/{token}", headers={"Accept-Language": "en"})
    assert response.status_code == 200
    [verdict] = response.json()["applications"][0]["verdicts"]
    assert verdict["rule_type"] == kind
    assert verdict["result"] == result
    assert detail in verdict["candidate_text"]
    assert verdict["candidate_text"] != original["candidate_text"]
