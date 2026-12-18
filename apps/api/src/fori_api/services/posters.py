"""Printable posters with a QR code (spec §3 "poster and QR").

The SVG is built here (segno for the QR, no network, no external fonts — the printer's Vazirmatn or
a system Persian font renders the text); a PDF goes through Core ``documents`` when asked for. The
black-and-white variant is for cheap printers. Only public data: title, branch, pay line, link.
"""

import io
from html import escape

import segno

from fori_api.domain.display import fa

COPPER = "#c2410c"
INK = "#1c1917"


def qr_svg(url: str, *, size_mm: float, dark: str = INK) -> tuple[str, int]:
    """The QR as SVG path markup and its module count (quiet zone included)."""
    code = segno.make(url, error="m", micro=False)
    buffer = io.BytesIO()
    code.save(buffer, kind="svg", xmldecl=False, svgns=False, nl=False, dark=dark, border=2)
    raw = buffer.getvalue().decode()
    modules = int(code.symbol_size(border=2)[0])
    inner = raw[raw.index(">") + 1 : raw.rindex("</svg>")]
    scale = size_mm / modules
    return f'<g transform="scale({scale:.4f})">{inner}</g>', modules


def checkin_svg(token: str) -> str:
    """The attendance QR on the applicant's phone: a standalone SVG that scales to its box."""
    buffer = io.BytesIO()
    segno.make(token, error="m", micro=False).save(
        buffer,
        kind="svg",
        xmldecl=False,
        nl=False,
        dark=INK,
        light="#ffffff",
        border=2,
        omitsize=True,
        svgclass=None,
        lineclass=None,
    )
    return buffer.getvalue().decode()


def poster(
    *,
    headline: str,
    lines: list[str],
    url: str,
    code: str,
    variant: str = "color",
    size: str = "A4",
) -> str:
    """A portrait A4/A5 poster: headline, a few lines, the QR, its link and the code."""
    width, height = (210, 297) if size == "A4" else (148, 210)
    accent = COPPER if variant == "color" else INK
    qr_size = width * 0.55
    qr, _ = qr_svg(url, size_mm=qr_size)
    x = (width - qr_size) / 2
    y = height * 0.36
    body = "".join(
        f'<text x="{width / 2}" y="{height * 0.2 + i * 9}" font-size="6" text-anchor="middle" '
        f'fill="{INK}">{escape(line)}</text>'
        for i, line in enumerate(lines[:4])
    )
    band = (
        f'<rect x="0" y="0" width="{width}" height="{height * 0.12}" fill="{accent}"/>'
        if variant == "color"
        else f'<rect x="4" y="4" width="{width - 8}" height="{height - 8}" fill="none" '
        f'stroke="{INK}" stroke-width="1"/>'
    )
    head_fill = "#ffffff" if variant == "color" else INK
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}mm" height="{height}mm" '
        f'viewBox="0 0 {width} {height}" direction="rtl" '
        f"font-family=\"Vazirmatn, 'Noto Sans Arabic', Tahoma, sans-serif\">"
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>{band}'
        f'<text x="{width / 2}" y="{height * 0.08}" font-size="11" font-weight="700" '
        f'text-anchor="middle" fill="{head_fill}">{escape(headline)}</text>'
        f"{body}"
        f'<g transform="translate({x:.2f},{y:.2f})">{qr}</g>'
        f'<text x="{width / 2}" y="{y + qr_size + 10}" font-size="6" text-anchor="middle" '
        f'fill="{INK}">با دوربین گوشی اسکن کنید؛ بدون رزومه، کمتر از ۲ دقیقه</text>'
        f'<text x="{width / 2}" y="{y + qr_size + 18}" font-size="5" text-anchor="middle" '
        f'direction="ltr" fill="{accent}">{escape(url)}</text>'
        f'<text x="{width / 2}" y="{y + qr_size + 26}" font-size="5" text-anchor="middle" '
        f'fill="{INK}">کد بات بله و تلگرام: {escape(fa(code) if code.isdigit() else code)}</text>'
        f'<text x="{width / 2}" y="{height - 10}" font-size="4.5" text-anchor="middle" '
        f'fill="{INK}">فوری هرگز از شما پول یا اطلاعات کارت بانکی نمی‌خواهد.</text>'
        "</svg>"
    )
