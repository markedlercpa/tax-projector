"""Prep binder: cover, index and pre-calculation pages, then every received PDF and image in
document-list order, merged into one PDF."""

import io
from datetime import UTC, datetime
from typing import Any

from pypdf import PdfReader, PdfWriter
from sqlalchemy.orm import Session

from app.models import TaxReturn
from app.pdf import FIRM_ADDRESS, FIRM_NAME, _env
from app.services import compliance as svc

PRECALC_LINES = (
    ("Wages (W-2)", "wages"),
    ("Interest", "interest"),
    ("Ordinary dividends", "ordinary_dividends"),
    ("Capital gain included", "capital_gain"),
    ("K-1 business income", "k1_income"),
    ("Total income", "total_income"),
    ("Adjusted gross income", "agi"),
    ("Deduction (standard or itemized)", "deduction"),
    ("Qualified business income deduction", "qbi_deduction"),
    ("Taxable income", "taxable_income"),
    ("Income tax", "income_tax"),
    ("Self-employment tax", "se_tax"),
    ("Net investment income tax", "niit"),
    ("Total federal tax", "total_federal_tax"),
    ("Federal withholding", "federal_withholding"),
    ("Federal estimates paid", "federal_estimates_paid"),
    ("Federal balance due (refund)", "federal_balance_due"),
    ("State tax", "state_tax"),
)


def _image_pdf(data: bytes) -> bytes:
    from PIL import Image

    src = Image.open(io.BytesIO(data))
    img = src.convert("RGB") if src.mode not in ("RGB", "L") else src
    out = io.BytesIO()
    img.save(out, format="PDF", resolution=150)
    return out.getvalue()


def build(db: Session, r: TaxReturn, version: int, render: Any) -> tuple[bytes, int]:
    """render(html) -> pdf bytes (Playwright in the worker, a stub in tests)."""
    wp = svc.individual_workpaper(db, r)
    docs = {str(d.id): d for d in svc.documents(db, r)}
    parts: list[tuple[str, bytes]] = []
    index: list[dict[str, Any]] = []
    skipped: list[str] = []
    for n, it in enumerate([i for i in wp["items"] if i["status"] != "na"], start=1):
        tab = f"{n:02d}"
        names = []
        for d in it["documents"]:
            doc = docs[d["id"]]
            if doc.media_type == "application/pdf":
                parts.append((tab, doc.data))
                names.append(doc.name)
            elif doc.media_type.startswith("image/"):
                try:
                    parts.append((tab, _image_pdf(doc.data)))
                    names.append(doc.name)
                except Exception:
                    skipped.append(f"{doc.name} (image could not be read)")
            else:
                skipped.append(doc.name)
        index.append(
            {
                "tab": tab,
                "name": it["name"],
                "payer": it["payer"],
                "status": it["status"],
                "files": ", ".join(names) or "None",
                "page": None,
            }
        )
    for d in wp["unfiled_documents"]:
        skipped.append(f"{d['name']} (not filed to an item)")

    def front(idx: list[dict[str, Any]]) -> bytes:
        html = _env.get_template("prep_binder.html").render(
            firm_name=FIRM_NAME,
            firm_address=FIRM_ADDRESS,
            name=svc.subject_name(db, r),
            year=r.tax_year,
            version=version,
            built=datetime.now(UTC).strftime("%B %-d, %Y"),
            status=r.status.replace("_", " "),
            preparer=r.preparer,
            reviewer=r.reviewer,
            notice=wp["draft_notice"],
            rates_verified=wp["rates_verified"],
            index=idx,
            outstanding=wp["outstanding"],
            skipped=skipped,
            precalc=wp["precalc"],
            lines=PRECALC_LINES,
            k1s=wp["k1s"],
            flags=wp["flags"],
        )
        return bytes(render(html))

    first = front(index)
    try:
        front_pages = len(PdfReader(io.BytesIO(first)).pages)
    except Exception:
        front_pages = 0
    # Page numbers for the index, then render once more with them.
    page = front_pages + 1
    readers: list[tuple[str, PdfReader]] = []
    for tab, data in parts:
        try:
            rd = PdfReader(io.BytesIO(data))
            _ = len(rd.pages)
        except Exception:
            skipped.append(f"Tab {tab}: a PDF could not be read")
            continue
        readers.append((tab, rd))
    first_page: dict[str, int] = {}
    for tab, rd in readers:
        first_page.setdefault(tab, page)
        page += len(rd.pages)
    for row in index:
        row["page"] = first_page.get(row["tab"])
    writer = PdfWriter()
    try:
        cover = PdfReader(io.BytesIO(front(index)))
        for p in cover.pages:
            writer.add_page(p)
    except Exception:
        pass
    for tab, rd in readers:
        start = len(writer.pages)
        for p in rd.pages:
            writer.add_page(p)
        hit = next((x for x in index if x["tab"] == tab), {})
        if hit and start < len(writer.pages) and first_page.get(tab) == start + 1:
            writer.add_outline_item(f"{tab} {hit['name']}", start)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), len(writer.pages)
