"""Draft PDF: Jinja2 HTML rendered by headless Chromium (Playwright)."""

import os
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.models import CalcRun

FIRM_NAME = "Edler Zain"
FIRM_ADDRESS = "11200 Rockville Pike, Suite 250, North Bethesda, MD 20852"
_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
)


def _money(v: str | Decimal | float | None) -> str:
    if v is None or str(v) == "":
        return "0"
    d = Decimal(str(v))
    s = f"{abs(d):,.0f}"
    return f"({s})" if d < 0 else s


_env.filters["money"] = _money


def render_plan_html(client_name: str, tax_year: int, run: CalcRun) -> str:
    html = _env.get_template("plan.html").render(
        firm_name=FIRM_NAME,
        firm_address=FIRM_ADDRESS,
        client_name=client_name,
        tax_year=tax_year,
        prepared=datetime.now(UTC).strftime("%B %-d, %Y"),
        results=run.results,
        snapshot_hash=run.snapshot_hash[:12],
        rates_verified=run.rates_verified,
    )
    if "\u2014" in html:
        raise ValueError("em dash found in PDF output")
    return html


def html_to_pdf(html: str) -> bytes:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        exe = os.environ.get("PDF_CHROMIUM_PATH") or None
        browser = pw.chromium.launch(executable_path=exe)
        try:
            page = browser.new_page()
            page.set_content(html, wait_until="load")
            pdf: bytes = page.pdf(
                format="Letter",
                print_background=True,
                margin={"top": "0.6in", "bottom": "0.6in", "left": "0.6in", "right": "0.6in"},
            )
            return pdf
        finally:
            browser.close()


def _num(v: str | Decimal | None, unit: str = "usd") -> str:
    if v is None or str(v) == "":
        return "n/a"
    d = Decimal(str(v))
    if unit == "pct":
        return f"{d:,.1f}%"
    if unit in ("ratio",):
        return f"{d:,.2f}x"
    if unit in ("days", "months"):
        return f"{d:,.1f}"
    return _money(d)


_env.filters["num"] = _num


def render_finance_html(template: str, data: dict[str, object], client_name: str) -> str:
    """Month-end report or quarterly board pack. Draft watermark; the reviewer signs off."""
    html = _env.get_template(template).render(
        firm_name=FIRM_NAME,
        firm_address=FIRM_ADDRESS,
        client_name=client_name,
        prepared=datetime.now(UTC).strftime("%B %-d, %Y"),
        d=data,
    )
    if "\u2014" in html:
        raise ValueError("em dash found in report output")
    return html
