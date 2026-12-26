"""Copy tax documents and prep binders to the client's SharePoint folder (Microsoft Graph).

App-only access (client credentials). The app needs Files.ReadWrite.All or
Sites.ReadWrite.All on the firm's client files library. Configuration comes from the
environment: GRAPH_CLIENT_ID, GRAPH_CLIENT_SECRET, SHAREPOINT_DRIVE_ID, and the Entra
tenant (ENTRA_TENANT_ID). Tokens and secrets are never logged.

Files land in `{client folder}/{tax year}/Tax/Source Docs & Workpapers/`, the firm folder
protocol's place for tax source documents and workpapers. The client folder must already
exist; the year, Tax and Source Docs & Workpapers folders are created when missing.
Gameplan never deletes or overwrites a SharePoint file: a name already in use gets a new name.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.config import get_settings

GRAPH = "https://graph.microsoft.com/v1.0"
TAX_SUBFOLDER = "Source Docs & Workpapers"
SIMPLE_MAX = 4 * 1024 * 1024
CHUNK = 10 * 320 * 1024  # upload session chunks must be multiples of 320 KiB

# Tests replace this with an httpx.MockTransport.
transport: httpx.BaseTransport | None = None


class SharePointError(Exception):
    """A failure to show the user (no secrets in the message)."""


@dataclass
class Uploaded:
    item_id: str
    web_url: str
    name: str


def configured() -> bool:
    s = get_settings()
    return bool(s.graph_client_id and s.graph_client_secret and s.sharepoint_drive_id)


def clean_folder(path: str) -> str:
    parts = [p.strip() for p in path.replace("\\", "/").split("/") if p.strip()]
    return "/".join(parts)


_token: dict[str, Any] = {}


class Graph:
    def __init__(self) -> None:
        s = get_settings()
        if not configured():
            raise SharePointError("SharePoint is not set up for Gameplan")
        self.drive = s.sharepoint_drive_id
        self.http = httpx.Client(timeout=60, transport=transport)

    def close(self) -> None:
        self.http.close()

    def _access_token(self) -> str:
        if _token.get("value") and time.time() < _token.get("expires", 0) - 120:
            return str(_token["value"])
        s = get_settings()
        r = self.http.post(
            f"https://login.microsoftonline.com/{s.entra_tenant_id}/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": s.graph_client_id,
                "client_secret": s.graph_client_secret,
                "scope": "https://graph.microsoft.com/.default",
            },
        )
        if r.status_code != 200:
            raise SharePointError(f"Microsoft sign-in for SharePoint failed ({r.status_code})")
        body = r.json()
        _token["value"] = body["access_token"]
        _token["expires"] = time.time() + int(body.get("expires_in", 3600))
        return str(_token["value"])

    def _req(self, method: str, url: str, **kw: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._access_token()}"} | kw.pop("headers", {})
        for attempt in range(4):
            r = self.http.request(method, url, headers=headers, **kw)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(int(r.headers.get("Retry-After", 2**attempt)), 30))
                continue
            return r
        return r

    def _ok(self, r: httpx.Response, what: str) -> dict[str, Any]:
        if r.status_code >= 400:
            code = ""
            try:
                code = r.json().get("error", {}).get("code", "")
            except ValueError:
                pass
            raise SharePointError(f"{what} failed ({r.status_code} {code})".strip())
        return r.json() if r.content else {}

    def children(self, item_id: str) -> list[dict[str, Any]]:
        url: str | None = f"{GRAPH}/drives/{self.drive}/items/{item_id}/children?$top=200"
        out: list[dict[str, Any]] = []
        while url:
            body = self._ok(self._req("GET", url), "Reading a SharePoint folder")
            out.extend(body.get("value", []))
            url = body.get("@odata.nextLink")
        return out

    def child_folder(self, parent: str, name: str) -> dict[str, Any] | None:
        # Match on the trimmed name: some client folders carry trailing spaces,
        # which break path addressing.
        want = name.strip().casefold()
        for c in self.children(parent):
            if "folder" in c and c.get("name", "").strip().casefold() == want:
                return c
        return None

    def resolve(self, path: str) -> dict[str, Any]:
        node = self._ok(self._req("GET", f"{GRAPH}/drives/{self.drive}/root"), "Opening SharePoint")
        for seg in clean_folder(path).split("/") if path else []:
            nxt = self.child_folder(node["id"], seg)
            if nxt is None:
                raise SharePointError(f"Folder not found in SharePoint: {seg}")
            node = nxt
        return node

    def ensure(self, parent: str, name: str) -> dict[str, Any]:
        found = self.child_folder(parent, name)
        if found is not None:
            return found
        r = self._req(
            "POST",
            f"{GRAPH}/drives/{self.drive}/items/{parent}/children",
            json={"name": name, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"},
        )
        if r.status_code == 409:
            again = self.child_folder(parent, name)
            if again is not None:
                return again
        return self._ok(r, f"Creating the {name} folder")

    def tax_folder(self, client_folder: str, tax_year: int) -> dict[str, Any]:
        node = self.resolve(client_folder)
        for seg in (str(tax_year), "Tax", TAX_SUBFOLDER):
            node = self.ensure(node["id"], seg)
        return node

    def upload(self, folder_id: str, name: str, data: bytes) -> Uploaded:
        target = f"{GRAPH}/drives/{self.drive}/items/{folder_id}:/{quote(name)}:"
        if len(data) <= SIMPLE_MAX:
            r = self._req(
                "PUT",
                f"{target}/content?@microsoft.graph.conflictBehavior=rename",
                content=data,
                headers={"Content-Type": "application/octet-stream"},
            )
            body = self._ok(r, "Uploading to SharePoint")
        else:
            sess = self._ok(
                self._req(
                    "POST",
                    f"{target}/createUploadSession",
                    json={"item": {"@microsoft.graph.conflictBehavior": "rename"}},
                ),
                "Starting the SharePoint upload",
            )
            url = sess["uploadUrl"]
            body = {}
            for start in range(0, len(data), CHUNK):
                part = data[start : start + CHUNK]
                end = start + len(part) - 1
                # The upload URL is pre-authorized: no Authorization header.
                r = self.http.put(
                    url,
                    content=part,
                    headers={"Content-Range": f"bytes {start}-{end}/{len(data)}"},
                )
                if r.status_code >= 400:
                    raise SharePointError(f"Uploading to SharePoint failed ({r.status_code})")
                if r.status_code in (200, 201):
                    body = r.json()
        return Uploaded(body.get("id", ""), body.get("webUrl", ""), body.get("name", name))


def check_folder(path: str) -> dict[str, Any]:
    g = Graph()
    try:
        node = g.resolve(path)
        return {"ok": True, "name": node.get("name", "").strip(), "web_url": node.get("webUrl", "")}
    finally:
        g.close()


def upload_file(client_folder: str, tax_year: int, name: str, data: bytes) -> Uploaded:
    g = Graph()
    try:
        folder = g.tax_folder(client_folder, tax_year)
        return g.upload(folder["id"], name, data)
    finally:
        g.close()
