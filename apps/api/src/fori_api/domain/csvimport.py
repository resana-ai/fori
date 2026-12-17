"""Branch import from CSV/Excel: preview with an error per row, commit only the healthy rows
(spec §3 "branches"). Re-importing a code updates that branch instead of creating a duplicate.
"""

import csv
import io
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from fori_api.domain.shifts import parse_time
from fori_common.persian import normalize_text, to_latin_digits

MAX_ROWS = 2000
COLUMNS = (
    "code",
    "name",
    "region",
    "city",
    "district",
    "address",
    "lat",
    "lng",
    "map_url",
    "phone",
    "shifts",
)
# Persian headers accepted in the downloadable template
HEADER_FA = {
    "کد": "code",
    "کد شعبه": "code",
    "نام": "name",
    "نام شعبه": "name",
    "منطقه": "region",
    "شهر": "city",
    "محله": "district",
    "آدرس": "address",
    "عرض جغرافیایی": "lat",
    "طول جغرافیایی": "lng",
    "لینک نقشه": "map_url",
    "تلفن": "phone",
    "شیفت‌ها": "shifts",
    "شیفت ها": "shifts",
}
_CODE = re.compile(r"^[A-Za-z0-9-]{2,16}$")
_SHIFT = re.compile(
    r"^\s*(?P<name>[^:]+?)\s*[:：]\s*(?P<start>\d{1,2}:\d{2})\s*-\s*(?P<end>\d{1,2}:\d{2})\s*$"
)
_MAP = re.compile(r"^(https?://\S+|geo:-?\d+(\.\d+)?,-?\d+(\.\d+)?)$")

TEMPLATE_CSV = (
    "﻿کد شعبه,نام شعبه,منطقه,شهر,محله,آدرس,عرض جغرافیایی,طول جغرافیایی,لینک نقشه,تلفن,شیفت‌ها\n"
    "SDG-01,صادقیه,غرب تهران,تهران,صادقیه,بلوار آیت‌الله کاشانی، نبش خیابان پنجم,35.7172,51.3341,"
    '"geo:35.7172,51.3341",02144000000,صبح: 07:00-15:00; عصر: 15:00-23:00\n'
)


@dataclass
class ImportRow:
    row: int
    data: dict[str, Any]
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _header(name: str) -> str:
    clean = normalize_text(name).strip().lower()
    return HEADER_FA.get(clean, clean)


def _geo(lat_raw: str, lng_raw: str) -> dict[str, float]:
    lat, lng = float(to_latin_digits(lat_raw)), float(to_latin_digits(lng_raw))
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError(f"{lat},{lng}")
    return {"lat": lat, "lng": lng}


def parse_shifts(raw: str) -> list[dict[str, str]]:
    shifts = []
    for part in [p for p in re.split(r"[;؛]", to_latin_digits(raw)) if p.strip()]:
        match = _SHIFT.match(part)
        if not match:
            raise ValueError(part.strip())
        start, end = parse_time(match["start"]), parse_time(match["end"])
        shifts.append(
            {"name": match["name"].strip(), "start": f"{start:%H:%M}", "end": f"{end:%H:%M}"}
        )
    return shifts


def parse_rows(
    records: Iterable[Sequence[str]], existing_codes: set[str] | None = None
) -> list[ImportRow]:
    rows = iter(records)
    try:
        header = [_header(h) for h in next(rows)]
    except StopIteration:
        return []
    seen: dict[str, int] = {}
    parsed: list[ImportRow] = []
    for number, values in enumerate(rows, start=2):
        if not any(v.strip() for v in values):
            continue
        if len(parsed) >= MAX_ROWS:
            parsed.append(ImportRow(number, {}, [f"too many rows: at most {MAX_ROWS} per file"]))
            break
        raw = {header[i]: values[i].strip() for i in range(min(len(header), len(values)))}
        item = ImportRow(number, {})
        code = to_latin_digits(raw.get("code", "")).upper()
        if not _CODE.match(code):
            item.errors.append("invalid_code")
        elif code in seen:
            item.errors.append(f"duplicate_code:row {seen[code]}")
        else:
            seen[code] = number
        name = normalize_text(raw.get("name", ""))
        if not name:
            item.errors.append("empty_name")
        address = normalize_text(raw.get("address", ""))
        if not address:
            item.errors.append("empty_address")
        map_url = raw.get("map_url", "").strip()
        if map_url and not _MAP.match(map_url):
            item.errors.append("broken_map_link")
        geo: dict[str, float] | None = None
        if raw.get("lat") or raw.get("lng"):
            try:
                geo = _geo(raw.get("lat", ""), raw.get("lng", ""))
            except ValueError:
                item.errors.append("invalid_geo")
        shifts: list[dict[str, str]] = []
        if raw.get("shifts"):
            try:
                shifts = parse_shifts(raw["shifts"])
            except ValueError as exc:
                item.errors.append(f"invalid_shift:{exc}")
        item.data = {
            "code": code,
            "name": name,
            "region": normalize_text(raw.get("region", "")) or None,
            "city": normalize_text(raw.get("city", "")) or None,
            "district": normalize_text(raw.get("district", "")) or None,
            "address": address,
            "geo": geo,
            "map_url": map_url or (f"geo:{geo['lat']},{geo['lng']}" if geo else None),
            "phone": to_latin_digits(raw.get("phone", "")) or None,
            "shifts": shifts,
            "update": code in (existing_codes or set()),
        }
        parsed.append(item)
    return parsed


def parse_csv(content: bytes, existing_codes: set[str] | None = None) -> list[ImportRow]:
    text = content.decode("utf-8-sig", errors="replace")
    return parse_rows(csv.reader(io.StringIO(text)), existing_codes)


def parse_xlsx(content: bytes, existing_codes: set[str] | None = None) -> list[ImportRow]:
    from openpyxl import load_workbook

    sheet = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
    if sheet is None:
        return []
    records = (
        ["" if v is None else str(v) for v in row] for row in sheet.iter_rows(values_only=True)
    )
    return parse_rows(records, existing_codes)
