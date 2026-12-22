"""13-week cash flow forecast.

A port of the firm's Daily Liquidity Report engine, generalized for any client: open A/R by
aging curve, open A/P by due date, scheduled billings (autopay or manual pay), and recurring
model lines with schedules and caps. Overrides adjust single A/R, A/P or billing items.
Weeks end on the Friday on or after the as-of date; anything past due lands in week 1.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from ez_engine.money import ZERO, cents

ONE = Decimal(1)
DEFAULT_RULES: dict[str, Any] = {
    "ar": {
        "current_lag_days": 7,
        "current_pct": "1",
        "buckets": [
            {"key": "1-30", "min": 1, "max": 30, "pct": "0.9", "from": 1, "to": 4},
            {"key": "31-60", "min": 31, "max": 60, "pct": "0.75", "from": 2, "to": 6},
            {"key": "61-90", "min": 61, "max": 90, "pct": "0.5", "from": 3, "to": 8},
            {"key": "91+", "min": 91, "max": 99999, "pct": "0.2", "from": 4, "to": 13},
        ],
    },
    "ap": {"ignore_under": "1", "overdue_from": 1, "overdue_to": 4},
    "billings": {
        "autopay_lag_days": 3,
        "autopay_pct": "0.97",
        "manual_lag_days": 30,
        "manual_pct": "0.9",
    },
}
RECEIPT_ORDER = ["Scheduled billings", "A/R current", "A/R past due"]
DISB_ORDER = ["A/P current", "A/P past due"]


def friday_on_or_after(d: date) -> date:
    return d + timedelta(days=(4 - d.weekday()) % 7)


def _d(v: Any) -> Decimal:
    if isinstance(v, float):
        raise TypeError("float is not allowed")
    return Decimal(str(v)) if v is not None and v != "" else ZERO


def _date(v: Any) -> date | None:
    if not v or v == "0-00-00":
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _weekday_back(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d - timedelta(days=2)
    return d


def _add_months(y: int, m: int, k: int) -> tuple[int, int]:
    t = y * 12 + (m - 1) + k
    return t // 12, t % 12 + 1


@dataclass
class Flow:
    src: str
    id: str
    name: str
    category: str
    section: str  # receipts | disbursements | financing
    week: int  # 0-based
    amount: Decimal
    date: date | None = None
    ref: str = ""
    note: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "src": self.src,
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "section": self.section,
            "week": self.week + 1,
            "amount": str(self.amount),
            "date": self.date.isoformat() if self.date else None,
            "ref": self.ref,
            "note": self.note,
        }


@dataclass
class Excluded:
    src: str
    name: str
    amount: Decimal
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {
            "src": self.src,
            "name": self.name,
            "amount": str(self.amount),
            "reason": self.reason,
        }


@dataclass
class Forecast:
    as_of: date
    ends: list[date]
    flows: list[Flow]
    excluded: list[Excluded]
    beginning: list[Decimal]
    ending: list[Decimal]
    receipts: list[Decimal]
    disbursements: list[Decimal]
    financing: list[Decimal]
    categories: list[dict[str, object]]
    loc_balance: list[Decimal]
    loc_available: list[Decimal]
    min_cash: Decimal
    flags: list[str] = field(default_factory=list)

    @property
    def low(self) -> tuple[Decimal, int]:
        i = min(range(len(self.ending)), key=lambda k: self.ending[k])
        return self.ending[i], i

    def first_breach(self) -> int | None:
        for k, v in enumerate(self.ending):
            if v < self.min_cash:
                return k
        return None

    def as_dict(self) -> dict[str, object]:
        low, li = self.low
        fb = self.first_breach()
        return {
            "as_of": self.as_of.isoformat(),
            "week_ends": [d.isoformat() for d in self.ends],
            "beginning": [str(v) for v in self.beginning],
            "receipts": [str(v) for v in self.receipts],
            "disbursements": [str(v) for v in self.disbursements],
            "financing": [str(v) for v in self.financing],
            "ending": [str(v) for v in self.ending],
            "loc_balance": [str(v) for v in self.loc_balance],
            "loc_available": [str(v) for v in self.loc_available],
            "categories": self.categories,
            "flows": [f.as_dict() for f in self.flows],
            "excluded": [e.as_dict() for e in self.excluded],
            "summary": {
                "beginning_cash": str(self.beginning[0]),
                "week13_end": str(self.ending[-1]),
                "low": str(low),
                "low_week": li + 1,
                "low_date": self.ends[li].isoformat(),
                "first_breach_week": None if fb is None else fb + 1,
                "total_receipts": str(sum(self.receipts, ZERO)),
                "total_disbursements": str(sum(self.disbursements, ZERO)),
                "min_cash": str(self.min_cash),
                "held_back_ar": str(
                    sum((e.amount for e in self.excluded if e.reason.startswith("Held back")), ZERO)
                ),
            },
            "flags": self.flags,
        }


def _match(ov: dict[str, Any], item: dict[str, Any]) -> bool:
    m = ov.get("match") or {}
    if not m:
        return False
    if "id" in m and str(m["id"]) != str(item.get("id")):
        return False
    if "ref" in m and str(m["ref"]) != str(item.get("ref", "")):
        return False
    return not ("name" in m and str(m["name"]).lower() not in str(item.get("name", "")).lower())


def build(model: dict[str, Any], src: dict[str, list[dict[str, Any]]]) -> Forecast:
    """model: {settings, rules, lines, overrides}; src: {ar, ap, billings} item lists."""
    s = model.get("settings") or {}
    as_of = _date(s.get("as_of")) or date.today()
    weeks = int(s.get("weeks") or 13)
    week1 = _date(s.get("week1_end")) or friday_on_or_after(as_of)
    ends = [week1 + timedelta(days=7 * k) for k in range(weeks)]
    horizon = ends[-1]
    rules = {**DEFAULT_RULES, **(model.get("rules") or {})}
    overrides = list(model.get("overrides") or [])
    flows: list[Flow] = []
    excluded: list[Excluded] = []
    flags: list[str] = []

    def wk(d: date) -> int:
        if d <= ends[0]:
            return 0
        for k, e in enumerate(ends):
            if d <= e:
                return k
        return -1

    def push(f: Flow, cut: date | None = None) -> None:
        f.amount = cents(f.amount)
        if f.amount == ZERO:
            return
        if f.week < 0:
            excluded.append(Excluded(f.src, f.name, f.amount, "After week 13"))
            return
        when = f.date or ends[f.week]
        if cut is not None and when >= cut:
            excluded.append(Excluded(f.src, f.name, f.amount, f"Excluded from {cut.isoformat()}"))
            return
        flows.append(f)

    def spread(base: Flow, total: Decimal, a: int, b: int, cut: date | None) -> None:
        a = max(1, min(a, weeks))
        b = max(a, min(b, weeks))
        n = b - a + 1
        each = cents(total / n)
        rem = cents(total) - each * n
        for k in range(a - 1, b):
            amt = each + (rem if k == b - 1 else ZERO)
            push(
                Flow(
                    base.src,
                    base.id,
                    base.name,
                    base.category,
                    base.section,
                    k,
                    amt,
                    None,
                    base.ref,
                    base.note,
                ),
                cut,
            )

    def override_for(target: str, item: dict[str, Any]) -> dict[str, Any] | None:
        hit = None
        for ov in overrides:
            if ov.get("target") == target and _match(ov, item):
                hit = ov
        return hit

    def apply_override(
        target: str, item: dict[str, Any], base: Flow, raw: Decimal
    ) -> tuple[bool, date | None, Decimal | None]:
        """Returns (handled, cut, amount_override)."""
        ov = override_for(target, item)
        if ov is None:
            return False, None, None
        st = ov.get("set") or {}
        if st.get("exclude"):
            excluded.append(
                Excluded(base.src, base.name, raw, "Override: " + str(ov.get("note", "excluded")))
            )
            return True, None, None
        amt = raw
        if "amount" in st:
            amt = abs(_d(st["amount"])) * (1 if raw >= 0 else -1)
        if "pct" in st:
            amt = raw * _d(st["pct"])
        cut = _date(st.get("exclude_from"))
        base.note = str(ov.get("note", ""))
        if "date" in st:
            d = max(_date(st["date"]) or as_of, as_of)
            base.date = d
            base.week = wk(d)
            base.amount = (
                amt * (1 if base.section == "receipts" else -1) if target != "ap" else -amt
            )
            push(base, cut)
            return True, None, None
        if "weeks" in st:
            a, b = st["weeks"]
            spread(base, amt if target != "ap" else -amt, int(a), int(b), cut)
            return True, None, None
        return False, cut, amt if ("amount" in st or "pct" in st) else None

    # A/R
    ar_r = rules["ar"]
    for it in src.get("ar", []):
        amt = _d(it.get("amount"))
        name = str(it.get("name", ""))
        if amt <= ZERO:
            excluded.append(Excluded("ar", name, amt, "Unapplied credit or deposit"))
            continue
        due = _date(it.get("due")) or as_of
        dpd = (as_of - due).days
        base = Flow(
            "ar", str(it.get("id", "")), name, "", "receipts", 0, ZERO, None, str(it.get("ref", ""))
        )
        handled, cut, oamt = apply_override("ar", it, base, amt)
        if handled:
            continue
        if dpd <= 0:
            d = due + timedelta(days=int(ar_r["current_lag_days"]))
            base.category = "A/R current"
            base.date = d
            base.week = wk(d)
            base.amount = oamt if oamt is not None else amt * _d(ar_r["current_pct"])
            push(base, cut)
            continue
        base.category = "A/R past due"
        if oamt is not None:
            b0 = ar_r["buckets"][0]
            spread(base, oamt, int(b0["from"]), int(b0["to"]), cut)
            continue
        bucket = next((b for b in ar_r["buckets"] if int(b["min"]) <= dpd <= int(b["max"])), None)
        if bucket is None:
            excluded.append(Excluded("ar", name, amt, "No aging bucket"))
            continue
        pct = _d(bucket["pct"])
        spread(base, amt * pct, int(bucket["from"]), int(bucket["to"]), cut)
        held = cents(amt * (ONE - pct))
        if held:
            excluded.append(Excluded("ar", name, held, f"Held back by {bucket['key']} curve"))

    # Scheduled billings (recurring invoices and contracted billings not yet invoiced)
    bl = rules["billings"]
    for it in src.get("billings", []):
        amt = _d(it.get("amount"))
        if amt == ZERO:
            continue
        bd = max(_date(it.get("date")) or as_of, as_of)
        auto = bool(it.get("autopay"))
        lag = int(bl["autopay_lag_days" if auto else "manual_lag_days"])
        pct = _d(bl["autopay_pct" if auto else "manual_pct"])
        d = bd + timedelta(days=lag)
        base = Flow(
            "billings",
            str(it.get("id", "")),
            str(it.get("name", "")),
            "Scheduled billings",
            "receipts",
            wk(d),
            ZERO,
            d,
            str(it.get("ref", "")),
            "Autopay" if auto else "Manual pay",
        )
        handled, cut, oamt = apply_override("billings", it, base, amt)
        if handled:
            continue
        base.amount = oamt if oamt is not None else amt * pct
        push(base, cut)

    # A/P
    ap_r = rules["ap"]
    for it in src.get("ap", []):
        amt = _d(it.get("amount"))
        name = str(it.get("name", ""))
        if abs(amt) < _d(ap_r["ignore_under"]):
            excluded.append(Excluded("ap", name, amt, "Under the minimum"))
            continue
        due = _date(it.get("due")) or as_of
        base = Flow(
            "ap",
            str(it.get("id", "")),
            name,
            "",
            "disbursements",
            0,
            ZERO,
            None,
            str(it.get("ref", "")),
        )
        handled, cut, oamt = apply_override("ap", it, base, amt)
        if handled:
            continue
        a = oamt if oamt is not None else amt
        if due >= as_of:
            base.category = "A/P current"
            base.date = due
            base.week = wk(due)
            base.amount = -a
            push(base, cut)
        else:
            base.category = "A/P past due"
            spread(base, -a, int(ap_r["overdue_from"]), int(ap_r["overdue_to"]), cut)

    # Model lines
    for ln in model.get("lines") or []:
        if ln.get("active") is False:
            continue
        amt = _d(ln.get("amount"))
        if amt == ZERO:
            continue
        cat = str(ln.get("category") or ln.get("cat") or ln.get("label") or "Other")
        name = str(ln.get("label") or cat)
        section = str(ln.get("section") or ("receipts" if amt > 0 else "disbursements"))
        sched = ln.get("sched") or {"type": "once", "date": as_of.isoformat()}
        typ = sched.get("type", "once")
        base_id = str(ln.get("id", name))
        if typ == "weeks":
            spread(
                Flow("line", base_id, name, cat, section, 0, ZERO),
                amt * (int(sched["to"]) - int(sched["from"]) + 1),
                int(sched["from"]),
                int(sched["to"]),
                None,
            )
            continue
        start = max(_date(sched.get("start")) or as_of, as_of)
        end = min(_date(ln.get("end")) or horizon, horizon)
        dates: list[date] = []
        lag = int(sched.get("lag_days") or 0)
        if typ == "once":
            dates = [max(_date(sched.get("date")) or as_of, as_of)]
        elif typ == "dates":
            dates = [d for d in (_date(x) for x in sched.get("dates", [])) if d]
        elif typ == "weekly":
            wd = int(sched.get("weekday", 5))  # 0=Sun ... 5=Fri, as in the source model
            py_wd = (wd - 1) % 7
            d = start + timedelta(days=(py_wd - start.weekday()) % 7)
            while d <= end:
                dates.append(d)
                d += timedelta(days=7)
        elif typ == "biweekly":
            d = _date(sched.get("anchor")) or start
            while d < start:
                d += timedelta(days=14)
            while d <= end:
                dates.append(d)
                d += timedelta(days=14)
        elif typ in ("monthly", "semimonthly", "quarterly"):
            for k in range(-2, 6):
                y, m = _add_months(as_of.year, as_of.month, k)
                last = calendar.monthrange(y, m)[1]
                if typ == "quarterly":
                    months = [int(x) for x in sched.get("months", [1, 4, 7, 10])]
                    if m not in months:
                        continue
                if typ == "semimonthly":
                    days = [15, last]
                else:
                    day = sched.get("day", "last")
                    days = [last if day == "last" else min(int(day), 28)]
                for dd in days:
                    dates.append(_weekday_back(date(y, m, dd) + timedelta(days=lag)))
        else:
            flags.append(f"Line {name}: unknown schedule {typ}")
            continue
        dates = sorted(
            d for d in dates if (typ in ("once", "dates") and d <= end) or start <= d <= end
        )
        cap = _d(ln.get("cap")) if ln.get("cap") not in (None, "") else None
        used = ZERO
        for d in dates:
            if d < as_of:
                if typ not in ("once", "dates"):
                    continue
                d = as_of
            pay = amt
            if cap is not None:
                room = cap - used
                if room <= ZERO:
                    break
                if abs(pay) > room:
                    pay = room * (1 if amt > 0 else -1)
                used += abs(pay)
            push(Flow("line", base_id, name, cat, section, wk(d), pay, d))

    # Grid
    n = weeks
    rec = [ZERO] * n
    dis = [ZERO] * n
    fin = [ZERO] * n
    cats: dict[str, dict[str, Any]] = {}
    for f in flows:
        sect = f.section
        if f.category in RECEIPT_ORDER:
            sect = "receipts"
        elif f.category in DISB_ORDER:
            sect = "disbursements"
        c = cats.setdefault(
            f.category, {"category": f.category, "section": sect, "w": [ZERO] * n, "items": {}}
        )
        c["w"][f.week] += f.amount
        key = f"{f.name}|{f.src}"
        it = c["items"].setdefault(key, {"name": f.name, "src": f.src, "w": [ZERO] * n, "refs": []})
        it["w"][f.week] += f.amount
        if f.ref and f.ref not in it["refs"]:
            it["refs"].append(f.ref)
        if sect == "receipts":
            rec[f.week] += f.amount
        elif sect == "financing":
            fin[f.week] += f.amount
        else:
            dis[f.week] += f.amount

    def order(c: dict[str, Any]) -> tuple[int, int, str]:
        sec = {"receipts": 0, "disbursements": 1, "financing": 2}.get(c["section"], 3)
        lst = RECEIPT_ORDER if sec == 0 else DISB_ORDER
        pos = lst.index(c["category"]) if c["category"] in lst else 99
        return sec, pos, c["category"]

    categories = []
    for c in sorted(cats.values(), key=order):
        categories.append(
            {
                "category": c["category"],
                "section": c["section"],
                "weeks": [str(v) for v in c["w"]],
                "total": str(sum(c["w"], ZERO)),
                "items": [
                    {
                        "name": i["name"],
                        "src": i["src"],
                        "refs": i["refs"],
                        "weeks": [str(v) for v in i["w"]],
                        "total": str(sum(i["w"], ZERO)),
                    }
                    for i in sorted(c["items"].values(), key=lambda i: -abs(sum(i["w"], ZERO)))
                ],
            }
        )

    beg0 = _d(s.get("beg_cash"))
    loc0 = _d(s.get("loc_balance"))
    loc_limit = _d(s.get("loc_limit"))
    beg: list[Decimal] = []
    end_: list[Decimal] = []
    locb: list[Decimal] = []
    loca: list[Decimal] = []
    cur = beg0
    lb = loc0
    loc_w = [ZERO] * n
    for c in cats.values():
        if c["section"] == "financing" and "loc" in c["category"].lower():
            for k in range(n):
                loc_w[k] += c["w"][k]
    for k in range(n):
        beg.append(cents(cur))
        cur = cur + rec[k] + dis[k] + fin[k]
        end_.append(cents(cur))
        lb = lb + loc_w[k]
        locb.append(cents(lb))
        loca.append(cents(max(ZERO, loc_limit - lb)) if loc_limit else ZERO)
    if not src.get("ar") and not src.get("ap"):
        flags.append("No open A/R or A/P loaded; the forecast uses model lines only.")
    return Forecast(
        as_of,
        ends,
        flows,
        excluded,
        beg,
        end_,
        [cents(v) for v in rec],
        [cents(v) for v in dis],
        [cents(v) for v in fin],
        categories,
        locb,
        loca,
        _d(s.get("min_cash")),
        flags,
    )
