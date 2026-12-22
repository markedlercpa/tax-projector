"""Parse QBO AgedReceivableDetail and AgedPayableDetail reports into open items."""

from decimal import Decimal
from typing import Any

from app.qbo.tb import _money

KEYS = {
    "tx_date": "date",
    "txn_type": "type",
    "doc_num": "ref",
    "cust_name": "name",
    "vend_name": "name",
    "due_date": "due",
    "subt_open_bal": "amount",
    "open_bal": "amount",
}
TITLES = {
    "date": "date",
    "transaction type": "type",
    "num": "ref",
    "customer": "name",
    "vendor": "name",
    "due date": "due",
    "open balance": "amount",
}


def _columns(report: dict[str, Any]) -> list[str | None]:
    out: list[str | None] = []
    for c in report.get("Columns", {}).get("Column", []):
        key = None
        for m in c.get("MetaData", []) or []:
            if m.get("Name") == "ColKey":
                key = KEYS.get(str(m.get("Value", "")))
        if key is None:
            key = TITLES.get(str(c.get("ColTitle", "")).strip().lower())
        out.append(key)
    return out


def parse_aging(report: dict[str, Any]) -> list[dict[str, str]]:
    """Open items as {id, type, ref, name, due, amount}; amount is the open balance."""
    cols = _columns(report)
    out: list[dict[str, str]] = []

    def walk(rows: list[dict[str, Any]]) -> None:
        for row in rows:
            if "Rows" in row:
                walk(row["Rows"].get("Row", []))
            data = row.get("ColData")
            if not data or row.get("type") == "Section":
                continue
            item: dict[str, str] = {}
            txn_id = ""
            for i, cell in enumerate(data):
                key = cols[i] if i < len(cols) else None
                if key is None:
                    continue
                item[key] = str(cell.get("value", "")).strip()
                if key == "type" and cell.get("id"):
                    txn_id = str(cell["id"])
            amt = _money(item.get("amount"))
            if amt == Decimal(0) or not item.get("name"):
                continue
            item["amount"] = str(amt)
            item["id"] = txn_id or f"{item.get('ref', '')}|{item.get('name', '')}|{len(out)}"
            out.append(
                {k: item.get(k, "") for k in ("id", "type", "ref", "name", "due", "date", "amount")}
            )

    walk(report.get("Rows", {}).get("Row", []))
    return out
