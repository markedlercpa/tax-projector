"""Workpaper workbook (openpyxl). Values only; every figure ties to the workpaper JSON the app
shows. Aptos per firm standard."""

from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

FONT = "Aptos"
NUM = '#,##0.00;(#,##0.00);"-"'
HEAD_FILL = PatternFill("solid", fgColor="E2EDEE")


def _n(v: Any) -> Any:
    if v is None or v == "":
        return None
    try:
        return float(Decimal(str(v)))
    except Exception:
        return v


def _sheet(wb: Workbook, title: str, heading: str, sub: str) -> Worksheet:
    ws = wb.create_sheet(title[:31])
    ws["A1"] = heading
    ws["A1"].font = Font(name=FONT, size=13, bold=True)
    ws["A2"] = sub
    ws["A2"].font = Font(name=FONT, size=9, italic=True, color="6B7280")
    return ws


def _table(
    ws: Worksheet, start: int, headers: list[str], rows: list[list[Any]], money_cols: set[int]
) -> int:
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=start, column=c, value=h)
        cell.font = Font(name=FONT, size=10, bold=True)
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    r = start
    for row in rows:
        r += 1
        for c, v in enumerate(row, start=1):
            cell = ws.cell(row=r, column=c, value=_n(v) if (c - 1) in money_cols else v)
            cell.font = Font(name=FONT, size=10)
            if (c - 1) in money_cols:
                cell.number_format = NUM
    for c in range(1, len(headers) + 1):
        letter = ws.cell(row=start, column=c).column_letter
        ws.column_dimensions[letter].width = 16 if (c - 1) in money_cols else 32
    return r + 2


def workbook(wp: dict[str, Any]) -> Workbook:
    wb = Workbook()
    assert wb.active is not None
    wb.remove(wb.active)
    ret = wp["return"]
    title = f"{ret['name']} | {ret['return_form']} | Tax year {ret['tax_year']}"
    sub = wp["draft_notice"]
    if ret["kind"] == "business":
        _business(wb, wp, title, sub)
    else:
        _individual(wb, wp, title, sub)
    return wb


def _business(wb: Workbook, wp: dict[str, Any], title: str, sub: str) -> None:
    ws = _sheet(wb, "Checks", title, sub)
    r = _table(
        ws,
        4,
        ["Check", "Status"],
        [[c["label"], "OK" if c["ok"] else "Open"] for c in wp["checks"]],
        set(),
    )
    if wp["flags"]:
        _table(ws, r, ["Review points"], [[f] for f in wp["flags"]], set())

    tb = wp["trial_balance"]
    ws = _sheet(wb, "Trial Balance", f"Adjusted trial balance at {tb['period_end']}", sub)
    rows = [
        [x["name"], x["acct_type"], x["category"] or "", x["unadjusted"], x["aje"], x["adjusted"]]
        for x in tb["rows"]
    ]
    rows.append(["Out of balance", "", "", None, None, tb["out_of_balance"]])
    rows.append(["Book income (loss)", "", "", None, None, tb["book_income"]])
    _table(
        ws,
        4,
        ["Account", "Type", "Tax category", "Unadjusted", "AJEs", "Adjusted"],
        rows,
        {3, 4, 5},
    )

    ws = _sheet(wb, "AJEs", "Book adjusting entries", sub)
    rows = []
    for j in wp["ajes"]:
        for ln in j["lines"]:
            rows.append([j["number"], j["description"], ln.get("account", ""), ln["amount"]])
    _table(ws, 4, ["AJE", "Description", "Account", "Debit (credit)"], rows, {3})

    m1 = wp["m1"]
    ws = _sheet(wb, "Schedule M-1", "Schedule M-1: book income to income per return", sub)
    rows = [["", "Net income (loss) per books", "", "", m1["book_income"]]]
    for ln in m1["lines"]:
        for it in ln["items"]:
            rows.append([ln["line"], it["label"], it["kind"], it["source"], it["amount"]])
    rows.append(["", "Income per return", "", "", m1["income_per_return"]])
    if m1.get("expected") is not None:
        rows.append(["", m1["expected_label"] + " (engine)", "", "", m1["expected"]])
        rows.append(["", "Difference", "", "", m1["difference"]])
    _table(ws, 4, ["Line", "Description", "Kind", "Source", "Amount"], rows, {4})

    m3 = wp["m3"]
    ws = _sheet(wb, "Schedule M-3", "Schedule M-3 differences by line", sub)
    ws["A3"] = ("Required: " + m3["reason"]) if m3["required"] else "Not required by the "
    "total assets test on the trial balance."
    rows = [
        [x["line"], x["label"], x["book_amount"], x["temporary"], x["permanent"]]
        for x in m3["rows"]
    ]
    _table(ws, 4, ["Line", "Description", "Per books", "Temporary", "Permanent"], rows, {2, 3, 4})

    ws = _sheet(wb, "Temporary Differences", "Temporary difference roll-forward", sub)
    rows = [
        [t["description"], t["source"], t["beginning"], t["current"], t["ending"]]
        for t in wp["temporary"]
    ]
    _table(ws, 4, ["Difference", "Source", "Beginning", "Current year", "Ending"], rows, {2, 3, 4})

    a = wp["assets"]
    ws = _sheet(wb, "Fixed Assets", "Fixed asset ledger: tax and book", sub)
    rows = [
        [
            x["description"],
            x["class_key"],
            x["placed_in_service"],
            x["cost"],
            x["tax_begin"],
            x["sec179"],
            x["bonus"],
            x["macrs"],
            x["tax_end"],
            x["book_method"],
            x["book_begin"],
            x["book_current"],
            x["book_end"],
            x["tax_gain"],
            x["book_gain"],
        ]
        for x in a["rows"]
    ]
    t = a.get("totals") or {}
    if rows:
        rows.append(
            [
                "Total",
                "",
                "",
                t.get("cost"),
                t.get("tax_begin"),
                None,
                None,
                t.get("tax_current"),
                t.get("tax_end"),
                "",
                t.get("book_begin"),
                t.get("book_current"),
                t.get("book_end"),
                t.get("tax_gain"),
                t.get("book_gain"),
            ]
        )
        rows.append(
            [
                "Depreciation per trial balance",
                "",
                "",
                None,
                None,
                None,
                None,
                None,
                None,
                "",
                None,
                t.get("tb_depreciation"),
                None,
                None,
                None,
            ]
        )
    _table(
        ws,
        4,
        [
            "Asset",
            "Class",
            "In service",
            "Cost",
            "Tax accum. beg.",
            "Sec. 179",
            "Bonus",
            "MACRS",
            "Tax accum. end",
            "Book method",
            "Book accum. beg.",
            "Book current",
            "Book accum. end",
            "Tax gain",
            "Book gain",
        ],
        rows,
        {3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14},
    )

    ap = wp["apportionment"]
    ws = _sheet(wb, "State Apportionment", "State apportionment factors", sub)
    rows = []
    ev = ap.get("everywhere") or {}
    for s in ap["states"]:
        res = s.get("result") or {}
        inp = s.get("inputs") or {}
        for f, key in (("Sales", "sales"), ("Payroll", "payroll"), ("Property", "property")):
            if key == "property":
                inside = (_n(inp.get("property_begin")) or 0) + (_n(inp.get("property_end")) or 0)
                every = (_n(ev.get("property_begin")) or 0) + (_n(ev.get("property_end")) or 0)
                inside, every = inside / 2, every / 2
            else:
                inside, every = inp.get(key), ev.get(key)
            rows.append(
                [
                    s["state"],
                    f,
                    inside,
                    every,
                    res.get(f"{key}_factor"),
                    (res.get("weights") or {}).get(key, ""),
                ]
            )
        rows.append([s["state"], "Apportionment %", None, None, res.get("pct"), ""])
        rows.append(
            [
                s["state"],
                "Apportioned income",
                None,
                None,
                s.get("apportioned_income"),
                res.get("authority", ""),
            ]
        )
    _table(
        ws,
        4,
        [
            "State",
            "Factor",
            "Inside state",
            "Everywhere",
            "Percent or amount",
            "Weight or authority",
        ],
        rows,
        {2, 3},
    )

    ws = _sheet(wb, "Basis and M-2", "Owner basis and Schedule M-2", sub)
    rows = []
    for o in wp["basis"]["owners"]:
        res = o.get("result") or {}
        rows.append(
            [
                o["owner_name"],
                o["profit_pct"],
                res.get("beginning_stock"),
                res.get("ending_stock"),
                res.get("ending_debt"),
                res.get("loss_allowed_stock"),
                res.get("loss_suspended"),
                res.get("distribution_gain"),
            ]
        )
    r = _table(
        ws,
        4,
        [
            "Owner",
            "Percent",
            "Beginning basis",
            "Ending basis",
            "Ending debt basis",
            "Loss allowed (stock)",
            "Loss suspended",
            "Distribution over basis",
        ],
        rows,
        {2, 3, 4, 5, 6, 7},
    )
    m2 = wp["m2"]
    ws.cell(row=r, column=1, value=m2["title"]).font = Font(name=FONT, bold=True)
    _table(ws, r + 1, ["Line", "Amount"], [[x["label"], x["amount"]] for x in m2["rows"]], {1})


def _individual(wb: Workbook, wp: dict[str, Any], title: str, sub: str) -> None:
    ws = _sheet(wb, "Documents", title, sub)
    rows = []
    for it in wp["items"]:
        rows.append(
            [
                it["category"],
                it["name"],
                it["payer"],
                it["status"],
                ", ".join(d["name"] for d in it["documents"]),
                it["note"],
            ]
        )
    _table(ws, 4, ["Category", "Item", "Payer or issuer", "Status", "Files", "Note"], rows, set())

    ws = _sheet(wb, "Input Listing", "Amounts keyed from source documents (for CCH input)", sub)
    from app.services import cch

    fmap = {(m.item_key, m.app_field): m for m in cch.field_map("I")}
    rows = []
    for it in wp["items"]:
        if it["status"] == "na":
            continue
        labels = {f["key"]: f["label"] for f in it["fields"]}
        key = it["item_key"]
        if key == "k1":
            key = f"k1@{(it['data'] or {}).get('form', '')}"
        for k, v in (it["data"] or {}).items():
            m = fmap.get((key, k))
            where = f"{m.form_id} {m.form_name} .{m.cch_field}" if m else "Key by hand"
            rows.append([it["name"], it["payer"], labels.get(k, k), k, where, v])
    _table(
        ws,
        4,
        [
            "Document",
            "Payer or issuer",
            "Box or field",
            "Gameplan key",
            "CCH form and field",
            "Amount",
        ],
        rows,
        {5},
    )

    pre = wp.get("precalc") or {}
    ws = _sheet(wb, "Pre-Calculation", "Form 1040 pre-calculation", sub)
    rows = [[k.replace("_", " ").capitalize(), v] for k, v in (pre.get("lines") or {}).items()]
    r = _table(ws, 4, ["Line", "Amount"], rows, {1})
    if wp["flags"]:
        _table(ws, r, ["Review points"], [[f] for f in wp["flags"]], set())
