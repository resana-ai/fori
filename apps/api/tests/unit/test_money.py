"""Amounts an assistant sends: whole toman in, Rials kept, words back."""

from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError, create_model

from fori_api.domain import money
from fori_api.errors import Problem
from fori_api.mcp.pay import AMOUNTS, PayToman, in_words, offered, to_rials
from fori_api.schemas.hiring import PayIn
from fori_api.settings import get_settings


def refused(low: int | None, high: int | None, kind: str = "monthly") -> str:
    with pytest.raises(money.ImplausiblePayError) as caught:
        money.ensure_range(low, high, kind, money.LIMITS)
    return str(caught.value)


def test_an_amount_that_lost_its_millions_is_refused_with_what_to_send() -> None:
    assert refused(25, 35).startswith(
        "25 toman a month is not possible; for 25 million toman send 25000000."
    )
    assert "send 25000000" in refused(25_000, None)
    assert "for 90 thousand toman send 90000" in refused(90, None, "hourly")


def test_rials_sent_as_toman_are_refused() -> None:
    said = refused(250_000_000, 350_000_000)
    assert "it is 25 million toman: send 25000000" in said
    assert "a person" in said


def test_the_lowest_amount_may_not_be_more_than_the_highest() -> None:
    assert "35 million toman" in refused(35_000_000, 25_000_000)


@pytest.mark.parametrize(
    ("low", "high"),
    [(25_000_000, 35_000_000), (25_000_000, None), (None, 35_000_000), (None, None)],
)
def test_real_amounts_pass_with_one_side_missing(low: int | None, high: int | None) -> None:
    money.ensure_range(low, high, "monthly", money.LIMITS)
    assert money.warning(low, "monthly", money.LIMITS) is None


@pytest.mark.parametrize("given", ["۲۵۰۰۰۰۰۰", "٢٥٠٠٠٠٠٠", "۲۵٬۰۰۰٬۰۰۰", "25,000,000", 25_000_000])
def test_digits_of_every_kind_are_read(given: object) -> None:
    assert TypeAdapter(money.Toman).validate_python(given) == 25_000_000


def test_words_are_not_guessed() -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(money.Toman).validate_python("۲۵ میلیون")


@pytest.mark.parametrize(
    ("low", "high", "fa", "en"),
    [
        (25_000_000, 35_000_000, "۲۵ تا ۳۵ میلیون تومان در ماه", "25 to 35 million toman a month"),
        (900_000, 1_200_000, "۹۰۰ هزار تا ۱٫۲ میلیون تومان در ماه", "900 thousand to 1.2 million"),
        (25_000_000, None, "از ۲۵ میلیون تومان در ماه", "from 25 million toman a month"),
        (None, 35_000_000, "تا ۳۵ میلیون تومان در ماه", "up to 35 million toman a month"),
        (25_000_000, 25_000_000, "۲۵ میلیون تومان در ماه", "25 million toman a month"),
        (25_123_456, 25_123_456, "۲۵٬۱۲۳٬۴۵۶ تومان در ماه", "25,123,456 toman a month"),
    ],
)
def test_amounts_in_words(low: int | None, high: int | None, fa: str, en: str) -> None:
    said = money.in_words(low, high, "monthly")
    assert said["fa"] == fa
    assert said["en"].startswith(en)


def given(**amounts: Any) -> PayToman:
    return PayToman.model_validate({"period": "monthly", "insurance": True, **amounts})


def test_an_assistant_sends_toman_and_fori_keeps_rials() -> None:
    pay = given(min_toman="۲۵۰۰۰۰۰۰", max_toman=35_000_000).rials()
    assert (pay.min, pay.max) == (250_000_000, 350_000_000)
    assert in_words(pay)["fa"] == "۲۵ تا ۳۵ میلیون تومان در ماه، با بیمه"
    one = given(min_toman=25_000_000).rials()
    assert (one.min, one.max) == (250_000_000, None)
    assert in_words(one)["en"] == "25 million toman a month, with insurance"


def test_callers_from_before_may_still_send_rials() -> None:
    pay = given(min=150_000_000, max=160_000_000).rials()
    assert (pay.min, pay.max) == (150_000_000, 160_000_000)


def test_mixed_units_cannot_silently_drop_one_end_of_the_range() -> None:
    with pytest.raises(ValidationError):
        given(min=250_000_000, max_toman=35_000_000)
    with pytest.raises(ValidationError):
        given(min_toman=25_000_000, max=350_000_000)
    with pytest.raises(Problem):
        to_rials("create_slot", {"trial_pay_toman": 800_000, "trial_pay": 9_000_000})


@pytest.mark.parametrize(
    "amounts",
    [
        {"min_toman": 25, "max_toman": 35},
        {"min_toman": 250_000_000},
        {"min_toman": 35_000_000, "max_toman": 25_000_000},
        {"min": 250},
    ],
)
def test_an_amount_nobody_means_never_reaches_a_draft(amounts: dict[str, int]) -> None:
    with pytest.raises(Problem) as caught:
        given(**amounts).rials()
    assert caught.value.detail


def test_an_amount_is_needed_and_rials_are_not_offered() -> None:
    with pytest.raises(ValidationError):
        given(max_toman=35_000_000)
    offered = PayToman.model_json_schema()["properties"]
    assert {"min_toman", "max_toman"} <= set(offered)
    assert not {"min", "max"} & set(offered)


def test_limits_are_a_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "pay_limits_toman", {"monthly": (1, 900_000_000)})
    assert given(min_toman=250_000_000).rials() == PayIn(
        min=2_500_000_000, max=None, period="monthly", insurance=True
    )


@pytest.mark.parametrize(
    ("tool", "sent", "stored", "fa"),
    [
        (
            "create_slot",
            {"trial_pay_toman": "۸۰۰۰۰۰"},
            {"trial_pay": 8_000_000},
            "۸۰۰ هزار تومان برای شیفت آزمایشی",
        ),
        (
            "update_publication",
            {"declared_cost_toman": 2_000_000},
            {"declared_cost": 20_000_000},
            "۲ میلیون تومان برای آگهی",
        ),
        (
            "set_branch_hours",
            {"values": {"items": [{"trial_pay_toman": 800_000}, {"kind": "group_interview"}]}},
            {"values": {"items": [{"trial_pay": 8_000_000}, {"kind": "group_interview"}]}},
            "۸۰۰ هزار تومان برای شیفت آزمایشی",
        ),
        (
            "change_replacement",
            {"values": {"pay": {"min_toman": 25_000_000, "period": "monthly", "insurance": True}}},
            {
                "values": {
                    "pay": {
                        "min": 250_000_000,
                        "max": None,
                        "period": "monthly",
                        "insurance": True,
                        "basis": None,
                    }
                }
            },
            "۲۵ میلیون تومان در ماه، با بیمه",
        ),
    ],
)
def test_every_other_amount_is_sent_in_toman_too(
    tool: str, sent: dict[str, Any], stored: dict[str, Any], fa: str
) -> None:
    said = to_rials(tool, sent)
    assert sent == stored
    assert said is not None
    assert said["fa"] == fa


@pytest.mark.parametrize(
    ("tool", "sent"),
    [
        ("create_slot", {"trial_pay_toman": 800}),
        ("update_publication", {"declared_cost_toman": 2}),
        ("set_branch_hours", {"values": {"items": [{"trial_pay_toman": 8}]}}),
        ("set_branch_hours", {"values": {"items": [{"trial_pay_toman": "a lot"}]}}),
    ],
)
def test_a_lost_thousand_is_refused_there_too(tool: str, sent: dict[str, Any]) -> None:
    with pytest.raises(Problem):
        to_rials(tool, sent)


def test_the_page_fields_in_rials_are_not_offered() -> None:
    for tool, (name, _, _) in AMOUNTS.items():
        fields: dict[str, Any] = dict(offered(tool))
        shown = create_model("Shown", **fields).model_json_schema()["properties"]
        assert set(shown) == {f"{name}_toman"}
