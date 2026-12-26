"""CCH Axcess import file (.dat) for a Form 1040, built from the document list.

Format (cch-tax-prep skill): UTF-16LE with CRLF line endings.

    **BEGIN,{YEAR}:{TYPE}:{CLIENT_ID}:{INSTANCE},{SSN},{FLAGS},{OFFICE}
    \\@{FORM_ID} \\ {FORM_NAME}
    \\:{INSTANCE}
    \\&{SEQUENCE}
    .{FIELD_NUM} {VALUE}
    \\*

Only the current-year field (.{NUM}) is written, never the prior-year comparison
field (.{NUM}M). Form and field numbers come only from `seed/cch_field_map.csv`, where every
row names its source; amounts with no row there are listed for keying by hand.

The header line is copied from the client's prior-year CCH export (recall file) with the
year changed, so the client ID, SSN, flags and office match the client in CCH. Gameplan does
not build a header on its own. The recall file holds the SSN: it is never logged and the
API returns only the year, return type and client ID from it.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import lru_cache
from typing import Any

from sqlalchemy.orm import Session

from app.models import TaxReturn
from app.services import compliance as svc

HEADER = re.compile(r"^\*\*BEGIN,(\d{4}):([A-Z]):([^:,]*):([^,]*),")
MAX_RECALL = 10 * 1024 * 1024


class DatError(ValueError):
    pass


@dataclass(frozen=True)
class MapRow:
    item_key: str
    app_field: str
    form_id: str
    form_name: str
    cch_field: str
    exact_cents: bool
    combine: bool
    source: str


@lru_cache
def field_map(return_type: str = "I") -> tuple[MapRow, ...]:
    rows = []
    with (svc.SEED_DIR / "cch_field_map.csv").open() as f:
        for r in csv.DictReader(f):
            if r["return_type"] != return_type:
                continue
            if not r["source"].strip():
                raise DatError(f"cch_field_map.csv row without a source: {r}")
            rows.append(
                MapRow(
                    r["item_key"],
                    r["app_field"],
                    r["form_id"],
                    r["form_name"],
                    r["cch_field"],
                    r["exact_cents"] == "yes",
                    r.get("combine") == "yes",
                    r["source"],
                )
            )
    return tuple(rows)


# Recall files --------------------------------------------------------------------------------


def decode(data: bytes) -> str:
    if data.startswith(b"\xff\xfe"):
        data = data[2:]
    try:
        text = data.decode("utf-16-le")
    except UnicodeDecodeError as e:
        raise DatError("The file is not a CCH export (UTF-16)") from e
    if not text.startswith("**BEGIN,") or HEADER.match(text) is None:
        raise DatError("The file is not a CCH export: it does not start with **BEGIN")
    return text


def header_info(text: str) -> dict[str, str]:
    m = HEADER.match(text)
    assert m is not None
    return {"year": m.group(1), "return_type": m.group(2), "client_id": m.group(3)}


def parse(text: str) -> dict[str, Any]:
    """{form_id: {"name", "instances": [{field: value}]}} plus "_header"."""
    out: dict[str, Any] = {"_header": None}
    form: str | None = None
    inst: dict[str, str] | None = None
    for line in text.splitlines():
        if line.startswith("**BEGIN"):
            out["_header"] = line
        elif line.startswith("\\@"):
            m = re.match(r"\\@(\S+)\s*\\?\s*(.*)", line)
            if m:
                form = m.group(1)
                out.setdefault(form, {"name": m.group(2).strip(), "instances": []})
                inst = None
        elif line.startswith("\\:") and form:
            inst = {}
            out[form]["instances"].append(inst)
        elif line.startswith(".") and form:
            m = re.match(r"\.(\d+M?)\s+(.*)", line)
            if m:
                if inst is None:
                    inst = {}
                    out[form]["instances"].append(inst)
                inst[m.group(1)] = m.group(2).strip()
    return out


# Building ------------------------------------------------------------------------------------


def _round(v: Decimal, exact: bool) -> str:
    if exact:
        return str(v.quantize(Decimal("0.01"), ROUND_HALF_UP))
    return str(v.quantize(Decimal("1"), ROUND_HALF_UP))


def _text(v: str) -> str:
    return " ".join(v.replace("\\", " ").split())


@dataclass
class Built:
    forms: list[tuple[str, str, list[dict[str, str]]]] = field(default_factory=list)
    lines: list[dict[str, Any]] = field(default_factory=list)
    not_mapped: list[dict[str, str]] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


K1_LINKED = (
    "ordinary_income",
    "guaranteed_payments",
    "interest",
    "ordinary_dividends",
    "qualified_dividends",
    "st_capital_gain",
    "lt_capital_gain",
)


def _item_values(
    db: Session, r: TaxReturn, it: Any, out: Built
) -> tuple[str, dict[str, tuple[Any, str, str]]] | None:
    """(map key, {app field: (value, label, kind)}) for one document item."""
    t = svc.template(it.item_key) or {"fields": []}
    labels = {f["key"]: f["label"] for f in t["fields"]}
    kinds = {f["key"]: f["kind"] for f in t["fields"]}
    data = {k: v for k, v in (it.data or {}).items() if v not in (None, "") and k != "form"}
    vals = {k: (v, labels.get(k, k), kinds.get(k, "amount")) for k, v in data.items()}
    if it.item_key != "k1":
        return it.item_key, vals
    form = str((it.data or {}).get("form") or "")
    linked = None
    if it.linked_entity_id and r.taxpayer_id:
        linked = svc.linked_k1(db, it.linked_entity_id, r.tax_year, str(r.taxpayer_id))
    if linked is not None:
        form = form or linked.source_form
        if not any(k in svc.K1_FIELDS for k in data):
            vals = {
                k: (str(getattr(linked, k)), f"{labels.get(k, k)} (Gameplan return)", "amount")
                for k in K1_LINKED
                if getattr(linked, k)
            }
    if not vals:
        return None
    if form not in ("1120-S", "1065"):
        out.flags.append(
            f"{it.payer or it.name}: choose the K-1 form (1120-S or 1065) "
            "to place it in the import."
        )
        return None
    return f"k1@{form}", vals


def build(db: Session, r: TaxReturn) -> Built:
    by_item: dict[str, dict[str, MapRow]] = {}
    for m in field_map("I"):
        by_item.setdefault(m.item_key, {})[m.app_field] = m
    out = Built()
    forms: dict[str, tuple[str, list[dict[str, str]]]] = {}
    combined: dict[str, tuple[str, dict[str, Decimal], dict[str, MapRow]]] = {}
    combined_lines: list[dict[str, Any]] = []
    for it in svc.doc_items(db, r):
        if it.status == "na":
            continue
        got = _item_values(db, r, it, out)
        if got is None:
            continue
        key, vals = got
        mapped = by_item.get(key, {})
        inst: dict[str, str] = {}
        form_id = form_name = ""
        start = len(out.lines)
        for field_key, (raw, label, kind) in vals.items():
            fm = mapped.get(field_key)
            if fm is None:
                out.not_mapped.append(
                    {"document": it.name, "payer": it.payer, "field": label, "value": str(raw)}
                )
                continue
            if kind == "text":
                value = _text(str(raw))
            else:
                try:
                    amount = Decimal(str(raw))
                except InvalidOperation:
                    out.flags.append(f"{it.name}: {label} is not an amount.")
                    continue
                value = _round(amount, fm.exact_cents)
                if fm.combine:
                    entry = combined.setdefault(fm.form_id, (fm.form_name, {}, {}))
                    entry[1][fm.cch_field] = entry[1].get(fm.cch_field, Decimal(0)) + amount
                    entry[2][fm.cch_field] = fm
                    combined_lines.append(
                        {
                            "document": it.name,
                            "payer": it.payer,
                            "field": label,
                            "form": f"{fm.form_id} {fm.form_name}",
                            "cch_field": f".{fm.cch_field}",
                            "value": value,
                            "source": fm.source,
                            "instance": 1,
                            "combined": True,
                        }
                    )
                    continue
            inst[fm.cch_field] = value
            form_id, form_name = fm.form_id, fm.form_name
            out.lines.append(
                {
                    "document": it.name,
                    "payer": it.payer,
                    "field": label,
                    "form": f"{fm.form_id} {fm.form_name}",
                    "cch_field": f".{fm.cch_field}",
                    "value": value,
                    "source": fm.source,
                }
            )
        if inst:
            name_row = mapped.get("payer")
            if name_row is not None and it.payer.strip():
                inst[name_row.cch_field] = _text(it.payer)
            ordered = dict(sorted(inst.items(), key=lambda kv: int(kv[0])))
            forms.setdefault(form_id, (form_name, []))[1].append(ordered)
            for ln in out.lines[start:]:
                ln["instance"] = len(forms[form_id][1])
    for fid, (name, sums, rows) in combined.items():
        fields = {k: _round(v, rows[k].exact_cents) for k, v in sums.items()}
        forms[fid] = (name, [dict(sorted(fields.items(), key=lambda kv: int(kv[0])))])
        if sum(1 for ln in combined_lines if ln["form"].startswith(f"{fid} ")) > 1:
            out.flags.append(
                f"Form {fid} {name} holds totals: Gameplan added the amounts from "
                "several documents into one entry."
            )
    out.lines.extend(combined_lines)
    out.forms = [
        (fid, name, inst_list)
        for fid, (name, inst_list) in sorted(forms.items(), key=lambda kv: int(kv[0]))
    ]
    if out.not_mapped:
        out.flags.append(
            f"{len(out.not_mapped)} keyed amounts have no CCH field in the field map; "
            "key them in CCH by hand (listed below)."
        )
    return out


def header_for(r: TaxReturn) -> str:
    if r.prior_dat is None:
        raise DatError(
            "Upload last year's CCH export for this client first "
            "(Return Manager > Utilities > Tax Data > Export), so the header matches CCH."
        )
    text = decode(r.prior_dat)
    first = text.splitlines()[0]
    info = header_info(first)
    if info["return_type"] != "I":
        raise DatError("The prior-year export is not an individual (1040) return")
    return re.sub(r"^\*\*BEGIN,\d{4}:", f"**BEGIN,{r.tax_year}:", first, count=1)


def render(header: str, forms: list[tuple[str, str, list[dict[str, str]]]]) -> bytes:
    lines = [header]
    for fid, name, instances in forms:
        lines.append(f"\\@{fid} \\ {name}")
        for n, fields in enumerate(instances, 1):
            lines += [f"\\:{n}", "\\&1"]
            lines += [f".{k} {v}" for k, v in fields.items()]
    lines.append("\\*")
    return ("\r\n".join(lines) + "\r\n").encode("utf-16-le")


def _num(v: str | None) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", "").rstrip("."))
    except ValueError:
        return None


def compare(
    prior: dict[str, Any], forms: list[tuple[str, str, list[dict[str, str]]]]
) -> list[dict[str, Any]]:
    """Year-over-year alerts on the forms Gameplan maps (skill thresholds: 10% or $5,000)."""
    mapped = {m.form_id: m.form_name for m in field_map("I")}
    fields = {(m.form_id, m.cch_field) for m in field_map("I")}
    current = {fid: inst for fid, _n, inst in forms}
    alerts: list[dict[str, Any]] = []
    for fid, name in sorted(mapped.items()):
        p = prior.get(fid, {}).get("instances", [])
        c = current.get(fid, [])
        if len(p) > len(c):
            alerts.append(
                {
                    "level": "MISSING",
                    "form": f"{fid} {name}",
                    "detail": f"{len(p)} last year, {len(c)} this year: a document may be missing",
                }
            )
        elif len(c) > len(p):
            alerts.append(
                {
                    "level": "NEW",
                    "form": f"{fid} {name}",
                    "detail": f"{len(c)} this year, {len(p)} last year",
                }
            )
        for i, (pi, ci) in enumerate(zip(p, c, strict=False), 1):
            for k in sorted({k for f, k in fields if f == fid}, key=int):
                a, b = _num(pi.get(k)), _num(ci.get(k))
                if a is None and b is None:
                    continue
                if a is None or b is None:
                    if a is not None and b is None:
                        alerts.append(
                            {
                                "level": "MISSING",
                                "form": f"{fid} {name}",
                                "detail": f"#{i} .{k}: {a:,.0f} last year, none this year",
                            }
                        )
                    continue
                if abs(b - a) > 5000 or (a and abs(b - a) / abs(a) > 0.10):
                    alerts.append(
                        {
                            "level": "CHANGED",
                            "form": f"{fid} {name}",
                            "detail": f"#{i} .{k}: {a:,.2f} last year, {b:,.2f} this year",
                        }
                    )
    return alerts


def report(db: Session, r: TaxReturn) -> dict[str, Any]:
    b = build(db, r)
    out: dict[str, Any] = {
        "prior_year": None,
        "ready": False,
        "lines": b.lines,
        "not_mapped": b.not_mapped,
        "flags": list(b.flags),
        "alerts": [],
        "map_rows": len(field_map("I")),
    }
    if r.prior_dat is None:
        out["flags"].insert(0, "Upload last year's CCH export to build the import file.")
        return out
    try:
        text = decode(r.prior_dat)
        info = header_info(text)
        out["prior_year"] = info | {
            "name": r.prior_dat_name,
            "uploaded_at": r.prior_dat_at.isoformat() if r.prior_dat_at else None,
        }
        if info["return_type"] != "I":
            out["flags"].insert(0, "The prior-year export is not an individual (1040) return.")
            return out
        if int(info["year"]) != r.tax_year - 1:
            out["flags"].append(
                f"The prior-year export is for {info['year']}, not {r.tax_year - 1}."
            )
        out["alerts"] = compare(parse(text), b.forms)
        out["ready"] = bool(b.forms)
        if not b.forms:
            out["flags"].append("No keyed amount has a CCH field yet, so the file would be empty.")
    except DatError as e:
        out["flags"].insert(0, str(e))
    return out
