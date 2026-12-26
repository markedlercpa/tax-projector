"""CCH Axcess .dat import file built from the 1040 document list. Synthetic data only:
the recall header carries a made-up client ID and an obviously fake SSN."""

from typing import Any

import pytest

FAKE_SSN = "000-00-0000"


def _recall(year: int, ret_type: str = "I", body: list[str] | None = None) -> bytes:
    lines = [f"**BEGIN,{year}:{ret_type}:SAMPLE01:1,{FAKE_SSN},0,1"]
    lines += body or [
        "\\@180 \\ IRS-W2",
        "\\:1",
        "\\&1",
        ".85 MD",
        ".87 100000",
        ".87M 95,000.",
        ".88 4000.00",
        "\\:2",
        "\\&1",
        ".85 VA",
        ".87 20000",
        "\\*",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-16-le")


@pytest.fixture
def ret(make_user: Any) -> dict[str, Any]:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Dat Test Family"}).json()
    base = f"/t/{t['id']}"
    tp = m.post(
        f"{base}/taxpayers", {"display_name": "Owner Dat", "filing_status": "single", "state": "MD"}
    ).json()
    rid = m.post(
        f"{base}/returns", {"subject_kind": "taxpayer", "subject_id": tp["id"], "tax_year": 2026}
    ).json()["id"]
    return {"m": m, "base": base, "rid": rid, "path": f"{base}/returns/{rid}"}


def _put(m: Any, path: str, data: bytes, name: str = "Prior.dat") -> Any:
    return m.client.put(
        f"{path}/prior-year-dat", params={"name": name}, content=data, headers=m.h()
    )


def test_dat_file_from_document_list(ret: dict[str, Any]) -> None:
    m, path = ret["m"], ret["path"]
    wp = m.get(path).json()
    w2 = next(i for i in wp["items"] if i["item_key"] == "w2")
    kinds = {f["key"]: f["kind"] for f in w2["fields"]}
    assert kinds["state_code"] == "text" and kinds["state_wages"] == "amount"
    r = m.patch(
        f"{path}/items/{w2['id']}",
        {
            "payer": "Sample Employer",
            "data": {
                "w2_wages": "120,000.40",
                "state_code": " MD ",
                "state_wages": "120000.50",
                "state_withholding": "5,123.45",
                "elective_deferrals": "23000",
            },
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["state_code"] == "MD"
    # Text fields do not feed the pre-calculation; amounts still do.
    wp = m.get(path).json()
    assert "state_code" not in wp["inputs"]
    assert wp["precalc"]["lines"]["wages"] == "120000.40"

    # No recall file yet: no header, so no file.
    rep = m.get(f"{path}/cch").json()
    assert rep["ready"] is False and "Upload last year's CCH export" in rep["flags"][0]
    assert m.get(f"{path}/cch.dat").status_code == 409

    assert _put(m, path, b"not a dat").status_code == 422
    assert _put(m, path, _recall(2025, "S")).status_code == 422
    up = _put(m, path, _recall(2025))
    assert up.status_code == 200, up.text
    rep = up.json()
    assert rep["prior_year"]["year"] == "2025" and rep["prior_year"]["client_id"] == "SAMPLE01"
    assert FAKE_SSN not in up.text  # the SSN never comes back
    assert rep["ready"] is True
    # Box 12 needs a code letter Gameplan does not capture: listed to key by hand.
    assert [n["field"] for n in rep["not_mapped"]] == ["Elective deferrals (box 12 D/E)"]
    levels = {(a["level"], a["detail"].split(":")[0]) for a in rep["alerts"]}
    assert ("MISSING", "2 last year, 1 this year") in levels
    assert ("CHANGED", "#1 .87") in levels  # 100,000 to 120,001 is over 10%

    dl = m.get(f"{path}/cch.dat")
    assert dl.status_code == 200
    assert "Owner Dat 2026 CCH Import.dat" in dl.headers["content-disposition"]
    raw = dl.content
    assert not raw.startswith(b"\xff\xfe")
    text = raw.decode("utf-16-le")
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")
    assert text.split("\r\n") == [
        f"**BEGIN,2026:I:SAMPLE01:1,{FAKE_SSN},0,1",
        "\\@180 \\ IRS-W2",
        "\\:1",
        "\\&1",
        ".41 Sample Employer",
        ".54 120000",
        ".85 MD",
        ".87 120001",  # whole dollars, half up
        ".88 5123.45",  # exact cents
        "\\*",
        "",
    ]
    assert not any(line.endswith("M") for line in text.split("\r\n") if line.startswith(".87"))

    # The Excel input listing shows where each amount goes in CCH.
    import io

    from openpyxl import load_workbook

    x = m.get(f"{path}/export")
    ws = load_workbook(io.BytesIO(x.content))["Input Listing"]
    vals = {(row[2], row[4]) for row in ws.iter_rows(min_row=5, values_only=True) if row[0]}
    assert ("State wages (box 16)", "180 IRS-W2 .87") in vals
    assert ("Wages (box 1)", "180 IRS-W2 .54") in vals
    assert ("Elective deferrals (box 12 D/E)", "Key by hand") in vals

    assert m.delete(f"{path}/prior-year-dat").status_code == 204
    assert m.get(f"{path}/cch").json()["prior_year"] is None


def test_wrong_year_and_text_limits(ret: dict[str, Any]) -> None:
    m, path = ret["m"], ret["path"]
    w2 = next(i for i in m.get(path).json()["items"] if i["item_key"] == "w2")
    assert (
        m.patch(f"{path}/items/{w2['id']}", {"data": {"state_code": "X" * 101}}).status_code == 422
    )
    assert m.patch(f"{path}/items/{w2['id']}", {"data": {"state_wages": "abc"}}).status_code == 422
    rep = _put(m, path, _recall(2023)).json()
    assert "The prior-year export is for 2023, not 2025." in rep["flags"]


def test_cch_routes_hide_foreign_tenants(ret: dict[str, Any], make_user: Any) -> None:
    out = make_user("Manager")
    path = ret["path"]
    assert out.get(f"{path}/cch").status_code == 404
    assert out.get(f"{path}/cch.dat").status_code == 404
    assert _put(out, path, _recall(2025)).status_code == 404
    assert out.delete(f"{path}/prior-year-dat").status_code == 404
    other = out.post("/tenants", {"name": "Outsider Dat"}).json()
    assert out.get(f"/t/{other['id']}/returns/{ret['rid']}/cch").status_code == 404


def test_field_map_rows_cite_a_source() -> None:
    from app.services import cch

    rows = cch.field_map("I")
    assert rows and all(r.source for r in rows)
    assert {(r.form_id, r.cch_field) for r in rows if r.exact_cents} == {
        ("180", "88"),
        ("206", "41"),
    }
    assert all("CCH Field Mappings" in r.source for r in rows)


def test_more_forms_k1_and_combined_totals(ret: dict[str, Any]) -> None:
    m, path = ret["m"], ret["path"]
    items = {i["item_key"]: i for i in m.get(path).json()["items"]}

    def put(key: str, payer: str, data: dict[str, str]) -> None:
        r = m.patch(f"{path}/items/{items[key]['id']}", {"payer": payer, "data": data})
        assert r.status_code == 200, r.text

    put(
        "mortgage",
        "Sample Lender",
        {"mortgage_interest": "12,345.67", "real_estate_taxes": "8000.4"},
    )
    put("charity", "", {"charitable_cash": "1000.40"})
    extra = m.post(f"{path}/items", {"item_key": "charity", "name": "Second gift", "payer": ""})
    assert extra.status_code == 201, extra.text
    r = m.patch(f"{path}/items/{extra.json()['id']}", {"data": {"charitable_cash": "500.30"}})
    assert r.status_code == 200
    k1 = m.post(f"{path}/items", {"item_key": "k1", "name": "Schedule K-1", "payer": "Sample LP"})
    kid = k1.json()["id"]
    m.patch(
        f"{path}/items/{kid}", {"data": {"ordinary_income": "10000", "guaranteed_payments": "5000"}}
    )

    _put(m, path, _recall(2025, body=["\\*"]))
    rep = m.get(f"{path}/cch").json()
    assert any("choose the K-1 form" in f for f in rep["flags"])
    m.patch(
        f"{path}/items/{kid}",
        {"data": {"form": "1065", "ordinary_income": "10000", "guaranteed_payments": "5000"}},
    )

    text = m.get(f"{path}/cch.dat").content.decode("utf-16-le")
    blocks = text.split("\\@")[1:]
    by_form = {b.split(" ", 1)[0]: b for b in blocks}
    assert ".41 12345.67" in by_form["206"] and ".59 8000" in by_form["206"]
    assert ".34 Sample Lender" in by_form["206"]
    # Schedule A contributions are one total entry.
    assert by_form["135"].count("\\:") == 1 and ".30 1501" in by_form["135"]
    assert ".46 Sample LP" in by_form["185"] and ".93 10000" in by_form["185"]
    assert ".99 5000" in by_form["185"]
    order = [b.split(" ", 1)[0] for b in blocks]
    assert order == sorted(order, key=int)
    rep = m.get(f"{path}/cch").json()
    assert any("holds totals" in f for f in rep["flags"])
