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
    # Box 1 wages has no sourced CCH field yet: listed to key by hand.
    assert [n["field"] for n in rep["not_mapped"]] == ["Wages (box 1)"]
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
    assert ("Wages (box 1)", "Key by hand") in vals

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
    assert {r.cch_field for r in rows if r.exact_cents} == {"88"}
