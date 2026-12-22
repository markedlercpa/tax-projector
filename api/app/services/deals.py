"""Deals: buyside and sellside M&A transactions.

Deal terms, the net working capital peg and true-up, and the default diligence request list.
All arithmetic is Decimal and rounded to cents. Every output is a draft for a qualified team
member to review.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ZERO = Decimal(0)
CENT = Decimal("0.01")

STAGES = {
    "sell": ["readiness", "cim", "marketing", "loi", "diligence", "close"],
    "buy": ["screening", "ioi", "loi", "diligence", "close"],
}
STAGE_LABELS = {
    "readiness": "Readiness",
    "cim": "CIM",
    "marketing": "Marketing",
    "screening": "Screening",
    "ioi": "IOI",
    "loi": "LOI",
    "diligence": "Diligence",
    "close": "Close",
}

TERM_FIELDS = (
    "price",
    "seller_note",
    "earnout",
    "rollover",
    "escrow",
    "debt_payoff",
    "transaction_costs",
)

REQUEST_CATEGORIES = ["Financial", "Tax", "Legal", "Human resources", "Operations", "IT"]

DEFAULT_REQUESTS: list[tuple[str, str]] = [
    ("Financial", "Monthly financial statements, last 36 months and year to date"),
    ("Financial", "General ledger and trial balance detail for the same months"),
    ("Financial", "Bank statements and reconciliations, last 24 months"),
    ("Financial", "Accounts receivable and accounts payable agings at each year end and latest"),
    ("Financial", "Revenue by customer and by product or service line, last 36 months"),
    ("Financial", "Budget or forecast for the current and next year"),
    ("Financial", "Debt agreements, lines of credit and capital leases"),
    ("Tax", "Federal and state income tax returns, last 3 years"),
    ("Tax", "Sales and use, payroll and property tax filings, last 3 years"),
    ("Tax", "Notices, audits or correspondence with any taxing authority"),
    ("Tax", "Entity classification and any S election (Form 2553) acceptance"),
    ("Legal", "Formation documents, operating or shareholder agreements and cap table"),
    ("Legal", "Material customer, vendor and lease agreements"),
    ("Legal", "Pending or threatened litigation"),
    ("Human resources", "Employee census with compensation, benefits and tenure"),
    ("Human resources", "Owner and related-party compensation and benefits"),
    ("Operations", "Fixed asset register and capital expenditure history"),
    ("Operations", "Insurance policies and claims history"),
    ("IT", "Systems list, software licenses and data security policies"),
]


def cents(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def d(v: Any) -> Decimal:
    if v in (None, ""):
        return ZERO
    return Decimal(str(v))


def nwc_true_up(nwc: dict[str, Any], peg_from_books: Decimal | None) -> dict[str, Any]:
    """Closing net working capital against the peg, with an optional collar (a band around the
    peg inside which no adjustment is paid)."""
    method = str(nwc.get("peg_method") or "ttm_average")
    peg = d(nwc.get("peg")) if method == "manual" else peg_from_books
    closing = nwc.get("closing_nwc")
    collar = d(nwc.get("collar"))
    out: dict[str, Any] = {
        "peg_method": method,
        "peg": None if peg is None else str(cents(peg)),
        "closing_nwc": None if closing in (None, "") else str(cents(d(closing))),
        "collar": str(cents(collar)),
        "adjustment": None,
    }
    if peg is None or closing in (None, ""):
        return out
    diff = d(closing) - peg
    if abs(diff) <= collar:
        adj = ZERO
    else:
        adj = diff - collar if diff > 0 else diff + collar
    out["difference"] = str(cents(diff))
    out["adjustment"] = str(cents(adj))
    return out


def terms_summary(terms: dict[str, Any], nwc_adjustment: Decimal) -> dict[str, str]:
    """Headline price to cash at close. Seller note, earnout and rollover are paid later or in
    equity; escrow is withheld at close and paid later if no claims are made."""
    t = {k: d(terms.get(k)) for k in TERM_FIELDS}
    deferred = t["seller_note"] + t["earnout"] + t["rollover"]
    cash_component = t["price"] - deferred
    cash_at_close = (
        cash_component + nwc_adjustment - t["debt_payoff"] - t["transaction_costs"] - t["escrow"]
    )
    return {
        **{k: str(cents(v)) for k, v in t.items()},
        "deferred_consideration": str(cents(deferred)),
        "cash_component": str(cents(cash_component)),
        "nwc_adjustment": str(cents(nwc_adjustment)),
        "cash_to_seller_at_close": str(cents(cash_at_close)),
        "total_consideration": str(cents(t["price"] + nwc_adjustment)),
    }
