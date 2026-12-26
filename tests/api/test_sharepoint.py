"""SharePoint copies of tax documents and binders, against a fake Graph drive. Synthetic only."""

import dataclasses
import io
import json
import re
from typing import Any

import httpx
import pytest


def _pdf(pages: int = 1) -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=612, height=792)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


class FakeDrive:
    """Just enough of Graph: root, children, folder create, simple and session upload."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {
            "root": {"id": "root", "name": "root", "folder": {}}
        }
        self.parent: dict[str, str] = {}
        self.data: dict[str, bytes] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.n = 0
        self.token_calls = 0

    def add(self, parent: str, name: str, folder: bool = True, data: bytes = b"") -> str:
        self.n += 1
        iid = f"i{self.n}"
        self.items[iid] = {"id": iid, "name": name, "webUrl": f"https://sp.example.test/{iid}"}
        if folder:
            self.items[iid]["folder"] = {}
        self.parent[iid] = parent
        self.data[iid] = data
        return iid

    def kids(self, pid: str) -> list[dict[str, Any]]:
        return [self.items[i] for i, p in self.parent.items() if p == pid]

    def path_of(self, iid: str) -> str:
        parts = []
        while iid != "root":
            parts.append(self.items[iid]["name"])
            iid = self.parent[iid]
        return "/".join(reversed(parts))

    def free(self, pid: str, name: str) -> str:
        names = {k["name"] for k in self.kids(pid)}
        if name not in names:
            return name
        stem, _dot, ext = name.rpartition(".")
        i = 1
        while f"{stem} {i}.{ext}" in names:
            i += 1
        return f"{stem} {i}.{ext}"

    def handler(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "login.microsoftonline.com" in url:
            self.token_calls += 1
            return httpx.Response(200, json={"access_token": "fake", "expires_in": 3600})
        if url.startswith("https://upload.example.test/"):
            sid = url.rsplit("/", 1)[1]
            s = self.sessions[sid]
            m = re.match(r"bytes (\d+)-(\d+)/(\d+)", req.headers["Content-Range"])
            assert m and int(m.group(1)) == len(s["buf"])
            s["buf"] += req.content
            if len(s["buf"]) < int(m.group(3)):
                return httpx.Response(202, json={})
            iid = self.add(s["parent"], self.free(s["parent"], s["name"]), False, bytes(s["buf"]))
            return httpx.Response(201, json=self.items[iid])
        assert req.headers.get("Authorization") == "Bearer fake"
        path = req.url.path.split("/drives/drive1", 1)[1]
        if path == "/root":
            return httpx.Response(200, json=self.items["root"])
        m = re.match(r"/items/([^/:]+)/children$", path)
        if m and req.method == "GET":
            return httpx.Response(200, json={"value": self.kids(m.group(1))})
        if m and req.method == "POST":
            body = json.loads(req.content)
            if any(k["name"] == body["name"] for k in self.kids(m.group(1))):
                return httpx.Response(409, json={"error": {"code": "nameAlreadyExists"}})
            iid = self.add(m.group(1), body["name"])
            return httpx.Response(201, json=self.items[iid])
        m = re.match(r"/items/([^/:]+):/(.+):/(content|createUploadSession)$", path)
        if m:
            pid, name = m.group(1), m.group(2)
            if m.group(3) == "content":
                iid = self.add(pid, self.free(pid, name), False, req.content)
                return httpx.Response(201, json=self.items[iid])
            sid = f"s{len(self.sessions) + 1}"
            self.sessions[sid] = {"parent": pid, "name": name, "buf": bytearray()}
            return httpx.Response(200, json={"uploadUrl": f"https://upload.example.test/{sid}"})
        return httpx.Response(404, json={"error": {"code": "itemNotFound"}})


@pytest.fixture
def drive(monkeypatch: pytest.MonkeyPatch) -> Any:
    from app import config
    from app.services import sharepoint

    fake = FakeDrive()
    clients = fake.add("root", "Clients")
    fake.add(clients, "Sample Family ")  # trailing space, as some real folders have
    monkeypatch.setattr(sharepoint, "transport", httpx.MockTransport(fake.handler))
    sharepoint._token.clear()
    before = config.get_settings()
    config.set_settings(
        dataclasses.replace(
            before,
            entra_tenant_id=before.entra_tenant_id or "tenant-test",
            graph_client_id="client-test",
            graph_client_secret="secret-test",
            sharepoint_drive_id="drive1",
        )
    )
    yield fake
    config.set_settings(before)
    sharepoint._token.clear()


def test_documents_and_binder_copy_to_client_tax_folder(
    make_user: Any, drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Sample Family"}).json()
    base = f"/t/{t['id']}"
    tp = m.post(
        f"{base}/taxpayers",
        {"display_name": "Owner Sample", "filing_status": "single", "state": "MD"},
    ).json()
    rid = m.post(
        f"{base}/returns", {"subject_kind": "taxpayer", "subject_id": tp["id"], "tax_year": 2026}
    ).json()["id"]

    # Before a folder is set: no copy, and a sync request says why.
    up = m.client.post(
        f"{base}/returns/{rid}/documents",
        params={"name": "W-2 Sample.pdf"},
        content=_pdf(),
        headers=m.h(),
    )
    assert up.status_code == 201 and up.json()["sharepoint"]["status"] == ""
    assert m.post(f"{base}/returns/{rid}/sharepoint-sync").status_code == 409

    bad = m.patch(base, {"sharepoint_folder": "../Other"})
    assert bad.status_code == 422
    r = m.patch(base, {"sharepoint_folder": " Clients / Sample Family "})
    assert r.status_code == 200 and r.json()["sharepoint_folder"] == "Clients/Sample Family"
    chk = m.get(f"{base}/sharepoint").json()
    assert chk["configured"] and chk["found"] is True

    # Catch up the earlier upload.
    assert m.post(f"{base}/returns/{rid}/sharepoint-sync").json() == {"queued": 1}
    # New uploads copy on arrival, including a large one through an upload session.
    big = _pdf(1) + b"%" + b"0" * (5 * 1024 * 1024)
    up2 = m.client.post(
        f"{base}/returns/{rid}/documents",
        params={"name": "W-2 Sample.pdf"},
        content=big,
        headers=m.h(),
    )
    assert up2.status_code == 201, up2.text

    from app import pdf

    monkeypatch.setattr(pdf, "html_to_pdf", lambda html: _pdf(2))
    assert m.post(f"{base}/returns/{rid}/binders").status_code == 202

    files = {
        drive.path_of(i): drive.data[i]
        for i, it in drive.items.items()
        if "folder" not in it and i != "root"
    }
    folder = "Clients/Sample Family /2026/Tax/Source Docs & Workpapers"
    assert set(files) == {
        f"{folder}/W-2 Sample.pdf",
        f"{folder}/W-2 Sample 1.pdf",
        f"{folder}/Owner Sample 2026 Prep Binder v1.pdf",
    }
    assert files[f"{folder}/W-2 Sample 1.pdf"] == big
    assert drive.token_calls == 1  # token cached

    wp = m.get(f"{base}/returns/{rid}").json()
    docs = wp["unfiled_documents"]
    assert {d["sharepoint"]["status"] for d in docs} == {"synced"}
    assert all(d["sharepoint"]["url"].startswith("https://sp.example.test/") for d in docs)
    b = m.get(f"{base}/returns/{rid}/binders").json()[0]
    assert b["sharepoint"]["status"] == "synced"

    # Deleting in Gameplan leaves the SharePoint copy (SharePoint is the system of record).
    assert m.delete(f"{base}/returns/{rid}/documents/{docs[0]['id']}").status_code == 204
    assert len([i for i in drive.items.values() if "folder" not in i]) == 3


def test_missing_client_folder_fails_cleanly(make_user: Any, drive: FakeDrive) -> None:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Other Family"}).json()
    base = f"/t/{t['id']}"
    tp = m.post(
        f"{base}/taxpayers", {"display_name": "Owner Two", "filing_status": "single", "state": "VA"}
    ).json()
    rid = m.post(
        f"{base}/returns", {"subject_kind": "taxpayer", "subject_id": tp["id"], "tax_year": 2026}
    ).json()["id"]
    m.patch(base, {"sharepoint_folder": "Clients/Nobody"})
    assert m.get(f"{base}/sharepoint").json()["found"] is False
    up = m.client.post(
        f"{base}/returns/{rid}/documents",
        params={"name": "1099.pdf"},
        content=_pdf(),
        headers=m.h(),
    )
    assert up.status_code == 201
    d = m.get(f"{base}/returns/{rid}").json()["unfiled_documents"][0]
    assert d["sharepoint"]["status"] == "failed"
    assert "Folder not found in SharePoint: Nobody" in d["sharepoint"]["error"]
    # Nothing was created outside the client's folder.
    assert (
        drive.path_of(next(i for i, it in drive.items.items() if it["name"] == "Clients"))
        == "Clients"
    )
    assert len(drive.items) == 3


def test_sharepoint_routes_hide_foreign_tenants(make_user: Any, drive: FakeDrive) -> None:
    m = make_user("Manager")
    t = m.post("/tenants", {"name": "Owned Family"}).json()
    tp = m.post(
        f"/t/{t['id']}/taxpayers",
        {"display_name": "Owner Three", "filing_status": "single", "state": "MD"},
    ).json()
    rid = m.post(
        f"/t/{t['id']}/returns",
        {"subject_kind": "taxpayer", "subject_id": tp["id"], "tax_year": 2026},
    ).json()["id"]
    out = make_user("Manager")
    assert out.get(f"/t/{t['id']}/sharepoint").status_code == 404
    assert out.post(f"/t/{t['id']}/returns/{rid}/sharepoint-sync").status_code == 404
    other = out.post("/tenants", {"name": "Outsider Family"}).json()
    assert out.post(f"/t/{other['id']}/returns/{rid}/sharepoint-sync").status_code == 404
