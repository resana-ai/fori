"""Discrimination lint: recall on biased phrasings in every spelling, precision on normal ads."""

import pytest

from fori_api.domain.lint import (
    DICTIONARY_VERSION,
    blocking,
    lint_fields,
    lint_key,
    lint_text,
    remove_blocked,
)

BIASED = {
    "gender": [
        "استخدام صندوقدار فقط آقا",
        "فقط آقايان",  # Arabic yeh
        "فقط آقا‌یان",  # ZWNJ
        "فقـط بانوان",  # kashida
        "نیروی خانم برای فروشگاه",
        "به یک پسر جوان نیازمندیم",
        "جنسیت: مذکر",
        "فقط خانم‌ها",
    ],
    "age": [
        "حداکثر ۳۵ سال",
        "حداکثر 35 سال",
        "سن بین ۲۰ تا ۳۰",
        "رده سنی مناسب",
        "متولدین ۱۳۸۰ به بعد",
        "زیر ۲۵ سال",
        "نیروی جوان و پرانرژی",
    ],
    "marital": ["ترجیحاً متأهل", "فقط مجرد"],
    "appearance": ["ظاهر مناسب", "خوش‌چهره و خوش‌برخورد", "قد حداقل ۱۷۵", "بدون اضافه وزن"],
    "ethnicity": ["ترجیحاً ترک‌زبان", "اولویت با بومی", "کرد زبان"],
    "religion": ["متدین و نمازخوان", "با حجاب کامل", "فقط مسلمان"],
    "nationality": ["اتباع خارجی پذیرفته نمی‌شود", "فقط ایرانی", "تابعیت ایران الزامی"],
    "military": ["پایان خدمت", "کارت پایان خدمت یا معافیت دائم", "مشمولین نیایند"],
    "health": ["سلامت کامل جسمی", "بدون بیماری خاص"],
    "photo": ["ارسال عکس پرسنلی الزامی"],
    "money": ["واریز هزینه ثبت نام", "پرداخت ودیعه"],
}

NEUTRAL = [
    "حداقل ۴ شیفت در هفته تا ۱۵ فروردین",
    "سابقه کار حداقل ۲ سال در همین نقش",
    "شیفت صبح ۷ تا ۱۵ و عصر ۱۵ تا ۲۳",
    "زنجیره‌ی فروشگاه‌های صادقیه",
    "شروع از مرداد ماه",
    "ترک کار بدون اطلاع قبلی ممنوع است",
    "حداقل سن قانونی کار",
    "دستمزد ماهانه با بیمه و ناهار",
    "کار با صندوق و پوز",
    "محیط کار شاد و منظم",
    "تمیز و مرتب با لباس فرم",
    "انباردار با توانایی جابه‌جایی بار تا ۲۰ کیلو",
]


@pytest.mark.parametrize(
    ("category", "text"), [(c, t) for c, texts in BIASED.items() for t in texts]
)
def test_biased_phrasings_are_blocked(category: str, text: str) -> None:
    findings = lint_text(text, "description")
    assert any(f.category == category and f.severity == "block" for f in findings), (text, findings)
    assert all(f.suggestion for f in findings)


@pytest.mark.parametrize("text", NEUTRAL)
def test_normal_ads_pass(text: str) -> None:
    assert blocking(lint_text(text, "description")) == [], text


def test_recall_and_precision_on_the_fixture() -> None:
    biased = [t for texts in BIASED.values() for t in texts]
    found = sum(1 for t in biased if blocking(lint_text(t, "x")))
    false = sum(1 for t in NEUTRAL if blocking(lint_text(t, "x")))
    assert found / len(biased) >= 0.95
    assert (found / (found + false)) >= 0.9


def test_warnings_do_not_block() -> None:
    findings = lint_text("نیروی متعهد با ظاهر آراسته؛ سابقه کار الزامی", "description")
    assert {f.category for f in findings} == {"religion", "appearance", "experience"}
    assert blocking(findings) == []


def test_findings_carry_field_and_no_duplicates() -> None:
    findings = lint_fields(
        [("title", "صندوقدار فقط آقا"), ("description", ""), ("rules[0]", "فقط آقا")]
    )
    assert [f.field for f in findings] == ["title", "rules[0]"]
    assert findings[0].as_dict()["term"] == "فقط آقا"
    assert DICTIONARY_VERSION.startswith("lint-")


def test_normalisation_and_removal() -> None:
    assert lint_key("فقـط  آقايان‌ها ۳۵") == "فقط آقایان ها 35"
    listed = remove_blocked("صندوقدار فقط آقا، حداکثر ۳۵ سال، شیفت صبح")
    assert listed == "صندوقدار، شیفت صبح"
    cleaned = remove_blocked("صندوقدار فقط آقا حداکثر ۳۵ سال شیفت صبح")
    assert "آقا" not in cleaned
    assert "35" not in cleaned
    assert "شیفت صبح" in cleaned
