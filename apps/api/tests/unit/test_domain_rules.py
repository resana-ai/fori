"""The rule engine: only declared rule types, exact reasons, never a rejection (spec §2, §5, §10)."""

from datetime import UTC, date, datetime, time
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fori_api.domain.rules import (
    ALL_ELIGIBLE_TEXT,
    MAX_CUSTOM_YES_NO,
    Answers,
    Rule,
    RuleError,
    evaluate,
    impact_counts,
    normalize_ordering,
    normalize_rules,
    rule_text,
    rules_from_json,
    rules_to_json,
)
from fori_api.domain.shifts import Shift

MORNING = Shift("morning", "صبح", time(7), time(15))
EVENING = Shift("evening", "عصر", time(15), time(23))
SHIFTS = (MORNING, EVENING)
AT = datetime(2027, 2, 20, 8, 0, tzinfo=UTC)


def answers(**values: Any) -> Answers:
    prefs = values.pop("prefs", ("br_a", "br_b"))
    shifts = values.pop("shifts", ("morning", "evening"))
    base: dict[str, Any] = {"legal_age_band": "adult", "shift_coverage": 4}
    base.update(values)
    return Answers(tuple(prefs), tuple(shifts), base, AT)


def test_platform_rules_are_always_added_and_cannot_be_removed() -> None:
    rules = normalize_rules(
        [{"type": "legal_min_age"}, {"type": "start_by", "params": {"date": "2027-03-01"}}]
    )
    types = [r.type for r in rules]
    assert types == ["branch_choice", "start_by", "legal_min_age", "young_worker_limits"]
    assert all(r.candidate_text for r in rules)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"type": "gender"}, "not allowed"),
        ({"type": "age_max"}, "not allowed"),
        ({"type": "shift_coverage", "params": {"min_per_week": 9}}, "between 1 and 7"),
        ({"type": "shift_coverage", "params": {"min_per_week": True}}, "between 1 and 7"),
        ({"type": "start_by", "params": {"date": "tomorrow"}}, "ISO date"),
        (
            {"type": "document_declared", "params": {"doc_type": "military_card"}},
            "declared document",
        ),
        ({"type": "experience_declared", "params": {"min_band": "none"}}, "min_band"),
        ({"type": "custom_yes_no", "params": {"question": "؟"}}, "3 to 120"),
        (
            {"type": "custom_yes_no", "params": {"question": "شب‌کاری؟", "required": "maybe"}},
            "yes or no",
        ),
        ({"type": "branch_choice", "params": {"max_choices": 0}}, "between 1 and 10"),
    ],
)
def test_rules_outside_the_allowed_list_are_refused(raw: dict[str, Any], message: str) -> None:
    with pytest.raises(RuleError, match=message) as info:
        normalize_rules([raw])
    assert info.value.index == 0


def test_at_most_two_custom_questions() -> None:
    question = {"type": "custom_yes_no", "params": {"question": "می‌توانید جمعه‌ها بیایید؟"}}
    assert (
        len(
            [
                r
                for r in normalize_rules([question] * MAX_CUSTOM_YES_NO)
                if r.type == "custom_yes_no"
            ]
        )
        == 2
    )
    with pytest.raises(RuleError, match="two custom"):
        normalize_rules([question] * 3)


def test_ordering_only_with_declared_keys_and_fifo_breaks_ties() -> None:
    assert normalize_ordering(None) == ["applied_at"]
    assert normalize_ordering(["branch_preference"]) == ["branch_preference", "applied_at"]
    with pytest.raises(RuleError, match="not allowed"):
        normalize_ordering(["age"])
    with pytest.raises(RuleError, match="unique"):
        normalize_ordering(["applied_at", "applied_at"])


def test_texts_are_plain_persian_with_persian_digits() -> None:
    rules = normalize_rules(
        [
            {"type": "shift_coverage", "params": {"min_per_week": 4, "until": "2027-04-04"}},
            {"type": "document_declared", "params": {"doc_type": "health_card"}},
            {
                "type": "document_declared",
                "params": {"doc_type": "no_criminal_record", "accept_getting": False},
            },
            {"type": "experience_declared", "params": {"min_band": "under_1y"}},
            {
                "type": "custom_yes_no",
                "params": {"question": "می‌توانید جمعه‌ها بیایید؟", "required": "no"},
            },
            {"type": "branch_choice", "params": {"max_choices": 2}},
        ]
    )
    texts = {r.type + str(i): r.candidate_text for i, r in enumerate(rules)}
    assert "حداقل ۴ شیفت در هفته تا ۱۵ فروردین." in texts.values()
    assert "داشتن کارت بهداشت (یا در حال گرفتن آن)." in texts.values()
    assert "داشتن گواهی عدم سوءپیشینه." in texts.values()
    assert "می‌توانید تا ۲ شعبه را انتخاب کنید." in texts.values()
    assert any("جواب لازم: خیر" in t for t in texts.values())
    custom = normalize_rules(
        [{"type": "start_by", "params": {"date": "2027-03-01"}, "candidate_text": "تا اول اسفند"}]
    )
    assert custom[1].candidate_text == "تا اول اسفند"


def test_spec_example_one_branch_eligible_one_not() -> None:
    rules = normalize_rules(
        [
            {
                "type": "shift_coverage",
                "params": {"min_per_week": 4, "until": "2027-04-04"},
                "branch_ids": ["br_b"],
            }
        ]
    )
    result = evaluate(rules, answers(shift_coverage=2), SHIFTS)
    by_branch = {v.branch_id: v for v in result.verdicts}
    assert by_branch["br_a"].result == "eligible"
    assert by_branch["br_a"].candidate_text == ALL_ELIGIBLE_TEXT
    assert by_branch["br_b"].result == "not_eligible"
    assert by_branch["br_b"].rule_type == "shift_coverage"
    assert by_branch["br_b"].candidate_text == (
        "این شعبه تا ۱۵ فروردین حداقل ۴ شیفت در هفته لازم دارد؛ شما ۲ شیفت انتخاب کرده‌اید."
    )
    assert result.status == "eligible"
    assert result.eligible_branch_ids == ["br_a"]


def test_young_workers_never_get_night_only_shifts() -> None:
    rules = normalize_rules([])
    night_only = evaluate(
        rules, answers(legal_age_band="young_worker", shifts=("evening",)), SHIFTS
    )
    assert {v.result for v in night_only.verdicts} == {"not_eligible"}
    assert "ساعت شب" in night_only.verdicts[0].candidate_text
    mixed = evaluate(rules, answers(legal_age_band="young_worker"), SHIFTS)
    assert mixed.status == "eligible"


@pytest.mark.parametrize(
    ("rule", "values", "expected"),
    [
        (
            {"type": "start_by", "params": {"date": "2027-03-01"}},
            {"earliest_start": "2027-02-25"},
            "eligible",
        ),
        (
            {"type": "start_by", "params": {"date": "2027-03-01"}},
            {"earliest_start": "2027-03-10"},
            "not_eligible",
        ),
        (
            {"type": "start_by", "params": {"date": "2027-03-01"}},
            {"earliest_start": "soon"},
            "unknown",
        ),
        (
            {"type": "start_by", "params": {"date": "2027-03-01"}},
            {"earliest_start": date(2027, 2, 1)},
            "eligible",
        ),
        (
            {"type": "document_declared", "params": {"doc_type": "health_card"}},
            {"document:health_card": "getting"},
            "eligible",
        ),
        (
            {
                "type": "document_declared",
                "params": {"doc_type": "health_card", "accept_getting": False},
            },
            {"document:health_card": "getting"},
            "not_eligible",
        ),
        (
            {"type": "document_declared", "params": {"doc_type": "health_card"}},
            {"document:health_card": "no"},
            "not_eligible",
        ),
        ({"type": "document_declared", "params": {"doc_type": "health_card"}}, {}, "unknown"),
        (
            {"type": "experience_declared", "params": {"min_band": "1_3y"}},
            {"experience_same_role": "over_3y"},
            "eligible",
        ),
        (
            {"type": "experience_declared", "params": {"min_band": "1_3y"}},
            {"experience_same_role": "under_1y"},
            "not_eligible",
        ),
        ({"type": "experience_declared", "params": {"min_band": "1_3y"}}, {}, "unknown"),
        (
            {"type": "custom_yes_no", "params": {"question": "جمعه‌ها می‌آیید؟"}},
            {"custom:1": "yes"},
            "eligible",
        ),
        (
            {"type": "custom_yes_no", "params": {"question": "جمعه‌ها می‌آیید؟"}},
            {"custom:1": "no"},
            "not_eligible",
        ),
        ({"type": "custom_yes_no", "params": {"question": "جمعه‌ها می‌آیید؟"}}, {}, "unknown"),
        (
            {"type": "shift_coverage", "params": {"min_per_week": 3}},
            {"shift_coverage": "many"},
            "unknown",
        ),
        (
            {"type": "shift_coverage", "params": {"min_per_week": 3}},
            {"shift_coverage": 3},
            "eligible",
        ),
    ],
)
def test_each_rule_type(rule: dict[str, Any], values: dict[str, Any], expected: str) -> None:
    base: dict[str, Any] = {"legal_age_band": "adult"}
    base.update(values)
    result = evaluate(normalize_rules([rule]), Answers(("br_a",), ("morning",), base, AT), SHIFTS)
    assert result.verdicts[0].result == expected
    assert result.verdicts[0].candidate_text


def test_no_offered_shift_chosen_and_unknown_age() -> None:
    rules = normalize_rules([{"type": "shift_coverage", "params": {"min_per_week": 1}}])
    wrong = evaluate(rules, answers(shifts=("night",)), SHIFTS)
    assert wrong.verdicts[0].result == "not_eligible"
    unsure = evaluate(normalize_rules([]), answers(legal_age_band="not_sure"), SHIFTS)
    assert unsure.status == "needs_review"


def test_not_eligible_wins_over_unknown_and_status_follows() -> None:
    rules = normalize_rules(
        [
            {"type": "experience_declared", "params": {"min_band": "1_3y"}},
            {"type": "start_by", "params": {"date": "2027-03-01"}},
        ]
    )
    result = evaluate(rules, answers(prefs=("br_a",), earliest_start="2027-05-01"), SHIFTS)
    assert result.verdicts[0].result == "not_eligible"
    assert result.verdicts[0].rule_type == "start_by"
    assert result.status == "not_eligible"


def test_ordering_keys_sort_as_declared() -> None:
    rules = normalize_rules([])
    early = evaluate(
        rules,
        Answers(
            ("br_b", "br_a"),
            ("morning",),
            {"legal_age_band": "adult", "earliest_start": "2027-03-01"},
            AT,
        ),
        SHIFTS,
        ordering=["branch_preference", "shift_overlap", "earliest_start", "applied_at"],
    )
    later = evaluate(
        rules,
        Answers(("br_a",), ("morning", "evening"), {"legal_age_band": "adult"}, AT),
        SHIFTS,
        ordering=["branch_preference", "shift_overlap", "earliest_start", "applied_at"],
    )
    assert early.order_key.split("|")[0] == "00"
    assert later.order_key.split("|")[1] == "97"  # two overlapping shifts sort first
    assert later.order_key.split("|")[2] == "9999-12-31"
    nobody = evaluate(
        rules,
        answers(legal_age_band="not_sure"),
        SHIFTS,
        ordering=normalize_ordering(["branch_preference"]),
    )
    assert nobody.order_key.startswith("99|")


def test_impact_preview_counts_only_with_enough_data() -> None:
    rules = normalize_rules([{"type": "shift_coverage", "params": {"min_per_week": 4}}])
    few = impact_counts(rules, [(answers(shift_coverage=1), SHIFTS)] * 5)
    assert set(few.values()) == {None}
    many = impact_counts(
        rules, [(answers(shift_coverage=1), SHIFTS)] * 7 + [(answers(), SHIFTS)] * 5
    )
    assert many["1:shift_coverage"] == 7
    assert many["0:branch_choice"] == 0


def test_round_trip_through_json() -> None:
    rules = normalize_rules(
        [{"type": "start_by", "params": {"date": "2027-03-01"}, "branch_ids": ["br_a"]}]
    )
    again = rules_from_json(rules_to_json(rules))
    assert again == rules
    assert again[1].applies_to("br_a")
    assert not again[1].applies_to("br_b")
    assert rule_text(Rule("legal_min_age")) == "حداقل سن قانونی کار (۱۵ سال تمام)."


CHOICES = st.sampled_from(["morning", "evening", "night"])


@given(
    band=st.sampled_from(["young_worker", "adult", "not_sure", None]),
    shifts=st.lists(CHOICES, min_size=0, max_size=3, unique=True),
    coverage=st.one_of(st.none(), st.integers(min_value=0, max_value=7)),
    experience=st.sampled_from(["none", "under_1y", "1_3y", "over_3y", None]),
    prefs=st.lists(st.sampled_from(["br_a", "br_b", "br_c"]), min_size=1, max_size=3, unique=True),
)
def test_property_every_chosen_branch_gets_a_reasoned_verdict_and_never_a_rejection(
    band: str | None,
    shifts: list[str],
    coverage: int | None,
    experience: str | None,
    prefs: list[str],
) -> None:
    rules = normalize_rules(
        [
            {"type": "shift_coverage", "params": {"min_per_week": 3}},
            {"type": "experience_declared", "params": {"min_band": "under_1y"}},
        ]
    )
    values: dict[str, Any] = {
        "legal_age_band": band,
        "shift_coverage": coverage,
        "experience_same_role": experience,
    }
    result = evaluate(rules, Answers(tuple(prefs), tuple(shifts), values, AT), SHIFTS)
    assert [v.branch_id for v in result.verdicts] == prefs
    assert all(v.result in {"eligible", "not_eligible", "unknown"} for v in result.verdicts)
    assert all(v.candidate_text for v in result.verdicts)
    assert result.status in {"eligible", "not_eligible", "needs_review"}
    if band == "young_worker" and set(shifts) <= {"evening", "night"}:
        assert result.status != "eligible"
