"""Parse a QBO TrialBalance report into account rows."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any


@dataclass(frozen=True)
class TbRow:
    source_account_id: str
    name: str
    debit: Decimal
    credit: Decimal


def _money(v: Any) -> Decimal:
    s = str(v or "").replace(",", "").strip()
    if not s:
        return Decimal("0")
    try:
        return Decimal(s)
    except InvalidOperation:
        return Decimal("0")


def _walk(rows: list[dict[str, Any]], out: list[TbRow]) -> None:
    for row in rows:
        if "Rows" in row:
            _walk(row["Rows"].get("Row", []), out)
        cols = row.get("ColData")
        if not cols or row.get("type") == "Section" or row.get("group") == "GrandTotal":
            continue
        acct_id = str(cols[0].get("id", "")).strip()
        if not acct_id:
            continue
        out.append(
            TbRow(
                source_account_id=acct_id,
                name=str(cols[0].get("value", "")),
                debit=_money(cols[1].get("value") if len(cols) > 1 else ""),
                credit=_money(cols[2].get("value") if len(cols) > 2 else ""),
            )
        )


def parse_trial_balance(report: dict[str, Any]) -> list[TbRow]:
    out: list[TbRow] = []
    _walk(report.get("Rows", {}).get("Row", []), out)
    return out


# Account type to suggested firm tax category (suggestion only; preparer confirms).
TYPE_SUGGESTIONS = {
    "Bank": "BS_ASSET",
    "Accounts Receivable": "BS_ASSET",
    "Other Current Asset": "BS_ASSET",
    "Fixed Asset": "BS_ASSET",
    "Other Asset": "BS_ASSET",
    "Accounts Payable": "BS_LIABILITY",
    "Credit Card": "BS_LIABILITY",
    "Other Current Liability": "BS_LIABILITY",
    "Long Term Liability": "BS_LIABILITY",
    "Equity": "BS_EQUITY",
    "Income": "INC_GROSS_RECEIPTS",
    "Other Income": "INC_OTHER",
    "Cost of Goods Sold": "COGS",
    "Expense": "EXP_OTHER",
    "Other Expense": "OEXP_OTHER",
}
NAME_SUGGESTIONS = [
    ("meal", "EXP_MEALS"),
    ("entertain", "EXP_ENTERTAINMENT"),
    ("officer", "EXP_OFFICER_COMP"),
    ("payroll", "EXP_SALARIES"),
    ("wage", "EXP_SALARIES"),
    ("salar", "EXP_SALARIES"),
    ("rent", "EXP_RENT"),
    ("repair", "EXP_REPAIRS"),
    ("advertis", "EXP_ADVERTISING"),
    ("insurance", "EXP_INSURANCE"),
    ("legal", "EXP_PROFESSIONAL"),
    ("professional", "EXP_PROFESSIONAL"),
    ("interest", "EXP_INTEREST"),
    ("depreciation", "EXP_DEPRECIATION"),
    ("tax", "EXP_TAXES_LICENSES"),
    ("license", "EXP_TAXES_LICENSES"),
    ("distribution", "BS_DISTRIBUTIONS"),
]


def suggest_category(acct_type: str, name: str) -> str | None:
    base = TYPE_SUGGESTIONS.get(acct_type)
    if base in ("EXP_OTHER", "OEXP_OTHER") or (base == "BS_EQUITY"):
        lower = name.lower()
        for needle, code in NAME_SUGGESTIONS:
            if needle in lower and (base != "BS_EQUITY" or code == "BS_DISTRIBUTIONS"):
                return code
    return base
