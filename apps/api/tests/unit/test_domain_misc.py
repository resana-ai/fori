"""State machines, fairness, funnel, pay, tokens, texts and the branch import."""

from datetime import UTC, date, datetime, time

import pytest

from fori_api.domain.csvimport import MAX_ROWS, TEMPLATE_CSV, parse_csv, parse_rows, parse_shifts
from fori_api.domain.fairness import four_fifths
from fori_api.domain.funnel import STAGES, Funnel, median_days
from fori_api.domain.legal import DEFAULT_LEGAL, legal_config
from fori_api.domain.pay import Pay, pay_issues
from fori_api.domain.rules import normalize_rules
from fori_api.domain.shifts import Shift
from fori_api.domain.statuses import TransitionError, allowed, check
from fori_api.domain.text import (
    NO_MONEY,
    TEMPLATES,
    AdInput,
    TemplateError,
    ad_text,
    guided_pack,
    polish_matches,
    render,
    template_variables,
    validate_template,
)
from fori_api.domain.tokens import LENGTH, checkin_code, hash_token, keyed_hash, new_token


def test_application_machine() -> None:
    assert allowed("application", "submitted", "eligible")
    assert allowed("application", "booked", "interviewed")
    assert allowed("application", "interviewed", "rejected")
    assert not allowed("application", "submitted", "rejected")  # a rule never rejects
    # a closed requisition: only through an outcome message a person confirmed
    assert allowed("application", "eligible", "rejected")
    assert allowed("application", "trial", "withdrawn")
    assert not allowed("application", "hired", "withdrawn")
    with pytest.raises(TransitionError, match="offered → eligible"):
        check("application", "offered", "eligible")


def test_booking_and_offer_machines() -> None:
    assert allowed("booking", "held", "booked")
    assert allowed("booking", "attended", "booked")
    assert not allowed("booking", "cancelled", "booked")
    assert allowed("offer", "draft", "sent")
    assert not allowed("offer", "accepted", "withdrawn")
    check("offer", "sent", "expired")


def test_four_fifths_rule_hides_small_groups() -> None:
    report = four_fifths({"a": (30, 60), "b": (10, 40), "c": (3, 10)})
    assert report.hidden_groups == 1
    assert [g.group for g in report.groups] == ["a", "b"]
    assert report.impact_ratio == 0.5
    assert report.flagged
    fine = four_fifths({"a": (30, 60), "b": (19, 40)})
    assert not fine.flagged
    assert four_fifths({"a": (3, 10)}).impact_ratio is None


def test_funnel_rates() -> None:
    stages = dict.fromkeys(STAGES, 0) | {
        "apply_started": 10,
        "applied": 7,
        "eligible": 6,
        "booked": 5,
        "attended": 4,
    }
    rates = Funnel(stages).rates
    assert rates["completion"] == 0.7
    assert rates["attendance"] == 0.8
    assert rates["day_one"] is None
    assert median_days([86400, 3 * 86400, 5 * 86400]) == 3.0
    assert median_days([]) is None


def test_pay_against_minimum_wage() -> None:
    assert legal_config() is DEFAULT_LEGAL
    ok = Pay(130_000_000, None, "monthly", True)
    assert pay_issues(ok) == []
    assert ok.display() == "۱۳٬۰۰۰٬۰۰۰ تومان ماهانه، با بیمه"
    low = Pay(50_000_000, None, "monthly", False)
    assert pay_issues(low) == ["below_minimum"]
    assert pay_issues(Pay(50_000_000, None, "monthly", False, basis="پاره‌وقت ۴ ساعت در روز")) == []
    ranged = Pay(800_000, 700_000, "hourly", True)
    assert pay_issues(ranged) == ["range_inverted"]
    assert (
        Pay(800_000, 900_000, "hourly", False).display()
        == "۸۰٬۰۰۰ تا ۹۰٬۰۰۰ تومان ساعتی، بدون بیمه"
    )


def test_tokens() -> None:
    token = new_token()
    assert len(token) == LENGTH
    assert token.isalnum()
    assert hash_token(token) != token
    assert len(hash_token(token)) == 64
    assert len(checkin_code()) == 4
    assert keyed_hash(b"k", "x") == keyed_hash(b"k", "x")


def ad() -> AdInput:
    return AdInput(
        title="صندوقدار",
        company="فروشگاه‌های نمونه",
        branch_name="صادقیه",
        city="تهران",
        district="صادقیه",
        shifts=[Shift("morning", "صبح", time(7), time(15))],
        pay=Pay(140_000_000, None, "monthly", True),
        employment_type="temporary",
        documents=["national_id_card", "no_criminal_record"],
        rules=normalize_rules([{"type": "shift_coverage", "params": {"min_per_week": 4}}]),
        deadline=date(2027, 3, 11),
        apply_url="https://fori.resana.ai/j/sadeghieh-cashier?t=q7KX2m",
    )


def test_ad_text_and_guided_pack() -> None:
    text = ad_text(ad())
    assert "شعبه‌ی صادقیه" in text
    assert "موقت" in text
    assert "شرایط این آگهی:" in text
    assert "حداقل ۴ شیفت در هفته." in text
    assert NO_MONEY in text
    assert "مهلت: ۲۰ اسفند" in text
    pack = guided_pack(
        ad(),
        role_key="cashier",
        tracking_code="q7KX2m",
        short_link="https://fori.resana.ai/a/q7KX2m",
    )
    assert "صندوقدار" in str(pack["category"])
    assert "https://fori.resana.ai/a/q7KX2m" in str(pack["body"])
    assert len(str(pack["title"])) <= 50
    assert len(pack["checklist"]) == 4
    assert (
        guided_pack(ad(), role_key=None, tracking_code="x", short_link="y")["category"]
        == "استخدام و کاریابی"
    )


def test_ad_polish_keeps_every_number_identity_and_link() -> None:
    source = ad()
    original = ad_text(source)
    required = [source.title, source.city, source.branch_name, source.apply_url, NO_MONEY]
    assert polish_matches(original, original.replace("استخدام", "دعوت به همکاری"), required)
    for part in required:
        assert not polish_matches(original, original.replace(part, ""), required)
    assert not polish_matches(original, original.replace("۱۴", "۱۵"), required)
    assert not polish_matches(original, original + " https://example.com", required)
    assert not polish_matches(
        original, original.replace(source.apply_url, source.apply_url + "x"), required
    )


def test_templates_keep_mandatory_parts() -> None:
    message = render(
        "booked",
        {
            "sender": "فوری",
            "when": "یکشنبه",
            "branch": "صادقیه",
            "map_url": "geo:1,2",
            "code": "4821",
            "confirm_url": "https://x/c/abc",
        },
    )
    assert "4821" in message
    assert NO_MONEY in message
    with pytest.raises(TemplateError, match="missing"):
        render("booked", {"sender": "فوری"})
    validate_template("ack", TEMPLATES["ack"])
    with pytest.raises(TemplateError, match="keep"):
        validate_template("offer", "{sender}: {offer_url}")
    with pytest.raises(TemplateError, match="not allowed"):
        validate_template("no_show", "{sender} {iban} {portal_url}")
    with pytest.raises(TemplateError, match="unknown"):
        validate_template("promo", "{sender}")
    assert template_variables("{a} {b}") == {"a", "b"}


def test_branch_import_preview() -> None:
    content = (
        TEMPLATE_CSV
        + "TJR-01,تجریش,شمال تهران,تهران,تجریش,میدان تجریش,35.8,51.43,https://nshn.ir/x,02122,صبح: 08:00-16:00\n"
        + "TJR-01,تکراری,,تهران,,آدرس,,,,,\n"
        + "VNK,ونک,,تهران,ونک,,,,,,\n"
        + "BAD CODE!,بد,,تهران,,آدرس,,,ftp://x,,\n"
        + "KRJ-01,کرج,,کرج,گوهردشت,خیابان اصلی,95,51,,,شب 22-06\n"
        + ",,,,,,,,,,\n"
    ).encode()
    rows = parse_csv(content, existing_codes={"SDG-01"})
    assert [r.row for r in rows] == [2, 3, 4, 5, 6, 7]
    assert rows[0].ok
    assert rows[0].data["update"]
    assert rows[0].data["shifts"][1] == {"name": "عصر", "start": "15:00", "end": "23:00"}
    assert rows[1].ok
    assert rows[1].data["geo"] == {"lat": 35.8, "lng": 51.43}
    assert rows[2].errors == ["duplicate_code:row 3"]
    assert rows[3].errors == ["empty_address"]
    assert set(rows[4].errors) == {"invalid_code", "broken_map_link"}
    assert set(rows[5].errors) == {"invalid_geo", "invalid_shift:شب 22-06"}


def test_branch_import_limits() -> None:
    assert parse_rows([]) == []
    header = ["code", "name", "address"]
    rows = parse_rows([header] + [[f"B{i:04d}", "x", "y"] for i in range(MAX_ROWS + 5)])
    assert len(rows) == MAX_ROWS + 1
    assert rows[-1].errors[0].startswith("too many rows")
    assert parse_shifts("صبح: ۰۷:۰۰-۱۵:۰۰؛ عصر:15:00-23:00")[0]["start"] == "07:00"


def test_branch_import_from_excel() -> None:
    from io import BytesIO

    from openpyxl import Workbook

    from fori_api.domain.csvimport import parse_xlsx

    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["کد شعبه", "نام شعبه", "آدرس"])
    sheet.append(["SDG-01", "صادقیه", "بلوار کاشانی"])
    sheet.append(["SDG-02", None, "بلوار کاشانی"])
    buffer = BytesIO()
    book.save(buffer)
    rows = parse_xlsx(buffer.getvalue())
    assert rows[0].ok
    assert rows[1].errors == ["empty_name"]


def test_aware_datetimes_only() -> None:
    assert datetime(2027, 1, 1, tzinfo=UTC).tzinfo is UTC
