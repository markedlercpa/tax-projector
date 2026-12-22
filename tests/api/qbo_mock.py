"""Mocked Intuit endpoints for tests (sandbox-shaped responses, synthetic numbers)."""

import json
from typing import Any
from urllib.parse import parse_qs

import httpx

ACCOUNTS = [
    {"Id": "1", "Name": "Checking", "AccountType": "Bank", "Active": True},
    {"Id": "2", "Name": "Sales", "AccountType": "Income", "Active": True},
    {"Id": "3", "Name": "Meals", "AccountType": "Expense", "Active": True},
    {"Id": "4", "Name": "Rent", "AccountType": "Expense", "Active": True},
    {"Id": "5", "Name": "Owner Equity", "AccountType": "Equity", "Active": True},
    {"Id": "6", "Name": "Old Supplies", "AccountType": "Expense", "Active": False},
]


def tb_report(sales: int, meals: int, rent: int, balanced: bool = True) -> dict[str, Any]:
    equity = 10000
    cash = sales + equity - meals - rent
    if not balanced:
        cash += 1
    rows = [
        ("1", "Checking", cash, None),
        ("2", "Sales", None, sales),
        ("3", "Meals", meals, None),
        ("4", "Rent", rent, None),
        ("5", "Owner Equity", None, equity),
    ]
    return {
        "Header": {"ReportName": "TrialBalance"},
        "Rows": {
            "Row": [
                *[
                    {
                        "ColData": [
                            {"value": n, "id": i},
                            {"value": f"{d:.2f}" if d is not None else ""},
                            {"value": f"{c:.2f}" if c is not None else ""},
                        ]
                    }
                    for i, n, d, c in rows
                ],
                {
                    "group": "GrandTotal",
                    "type": "Section",
                    "Summary": {"ColData": [{"value": "TOTAL"}, {"value": ""}, {"value": ""}]},
                },
            ]
        },
    }


def aging_report(ar: bool) -> dict[str, Any]:
    name_key = "cust_name" if ar else "vend_name"
    cols = ["tx_date", "txn_type", "doc_num", name_key, "due_date", "subt_open_bal"]
    rows = (
        [("2025-12-01", "Invoice", "1001", "Cust A", "2025-12-31", "7000.00"),
         ("2025-10-15", "Invoice", "1002", "Cust B", "2025-11-14", "3000.00")]
        if ar
        else [("2025-12-10", "Bill", "B-7", "Vendor A", "2026-01-09", "1500.00")]
    )  # fmt: skip
    return {
        "Header": {"ReportName": "AgedReceivableDetail" if ar else "AgedPayableDetail"},
        "Columns": {
            "Column": [{"ColTitle": c, "MetaData": [{"Name": "ColKey", "Value": c}]} for c in cols]
        },
        "Rows": {
            "Row": [
                {
                    "type": "Section",
                    "Header": {"ColData": [{"value": "Current"}]},
                    "Rows": {
                        "Row": [
                            {
                                "type": "Data",
                                "ColData": [
                                    {"value": r[0]},
                                    {"value": r[1], "id": str(100 + i)},
                                    {"value": r[2]},
                                    {"value": r[3]},
                                    {"value": r[4]},
                                    {"value": r[5]},
                                ],
                            }
                            for i, r in enumerate(rows)
                        ]
                    },
                }
            ]
        },
    }


class Intuit:
    def __init__(self) -> None:
        self.refresh_counter = 0
        self.revoked: list[str] = []
        self.reject_refresh = False
        self.balanced = True
        self.requests: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        self.requests.append(f"{req.method} {req.url.path}")
        if req.method != "GET" and "quickbooks.api.intuit.com" in url:
            return httpx.Response(405)  # read only: any write would fail loudly
        if url.startswith("https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"):
            form = parse_qs(req.content.decode())
            if form["grant_type"][0] == "refresh_token":
                if self.reject_refresh:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                self.refresh_counter += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"at-{self.refresh_counter}",
                    "refresh_token": f"rt-{self.refresh_counter}",
                    "expires_in": 3600,
                    "x_refresh_token_expires_in": 8726400,
                },
            )
        if url.startswith("https://developer.api.intuit.com/v2/oauth2/tokens/revoke"):
            self.revoked.append(json.loads(req.content)["token"])
            return httpx.Response(200)
        if "/companyinfo/" in url:
            return httpx.Response(
                200, json={"CompanyInfo": {"CompanyName": "Sandbox Company_US_1"}}
            )
        if "/query" in url:
            return httpx.Response(200, json={"QueryResponse": {"Account": ACCOUNTS}})
        if "/reports/AgedReceivableDetail" in url or "/reports/AgedPayableDetail" in url:
            ar = "Receivable" in url
            return httpx.Response(200, json=aging_report(ar))
        if "/reports/TrialBalance" in url:
            end = req.url.params["end_date"]
            if end.startswith("2025-12"):
                return httpx.Response(200, json=tb_report(120000, 6000, 24000, self.balanced))
            if end.startswith("2025-11"):
                return httpx.Response(200, json=tb_report(100000, 5000, 22000, self.balanced))
            return httpx.Response(200, json=tb_report(110000, 5500, 22000, self.balanced))
        return httpx.Response(404)

    def factory(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))
