"""Files attached to assistant messages: type checks, spreadsheet text, and the content blocks
sent to Claude.

The file type comes from the bytes, not the name or the browser's claim. Spreadsheets are
turned into CSV text per sheet because the model reads PDFs, images and text directly but
not Excel. File contents are client data: never log them.
"""

import base64
import csv
import io
import re
from typing import Any

from fastapi import HTTPException

from app.models import AssistantFile

MAX_FILE = 10 * 1024 * 1024  # bytes per file
MAX_THREAD = 30 * 1024 * 1024  # bytes per chat, all files together
MAX_PER_MESSAGE = 10
MAX_TEXT = 400_000  # characters of text kept from a spreadsheet or text file
TEXT_EXT = {".csv", ".tsv", ".txt", ".md", ".json"}
IMAGE_MAGIC = [
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def clean_name(name: str) -> str:
    name = re.sub(r"[\x00-\x1f/\\\\]+", " ", name or "").strip()[:200]
    return name or "file"


def _ext(name: str) -> str:
    i = name.rfind(".")
    return name[i:].lower() if i >= 0 else ""


def sniff(name: str, data: bytes) -> tuple[str, str, str]:
    """(kind, media_type, text_content). Raises 415 for anything else."""
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf", ""
    for magic, mt in IMAGE_MAGIC:
        if data.startswith(magic):
            return "image", mt, ""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image", "image/webp", ""
    ext = _ext(name)
    if data.startswith(b"PK\x03\x04") and ext in (".xlsx", ".xlsm"):
        return "text", XLSX, _xlsx_text(data)
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise HTTPException(415, "Old Excel (.xls) files can't be read. Save as .xlsx or CSV.")
    if ext in TEXT_EXT and b"\x00" not in data[:8192]:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        return "text", "text/plain", _cap(text)
    raise HTTPException(
        415, "Attach a PDF, an image (PNG, JPEG, GIF, WebP), an Excel .xlsx, or a CSV or text file."
    )


def _cap(text: str) -> str:
    if len(text) > MAX_TEXT:
        return text[:MAX_TEXT] + "\n[cut: file too long; only the start is included]"
    return text


def _xlsx_text(data: bytes) -> str:
    from openpyxl import load_workbook  # type: ignore[import-untyped]

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        raise HTTPException(415, "This Excel file could not be opened.") from e
    out = io.StringIO()
    try:
        for ws in wb.worksheets:
            out.write(f"## Sheet: {ws.title}\n")
            w = csv.writer(out, lineterminator="\n")
            for row in ws.iter_rows(values_only=True):
                if all(v is None or v == "" for v in row):
                    continue
                w.writerow(["" if v is None else v for v in row])
                if out.tell() > MAX_TEXT:
                    break
            out.write("\n")
            if out.tell() > MAX_TEXT:
                break
    finally:
        wb.close()
    text = out.getvalue()
    if not text.strip():
        raise HTTPException(415, "This Excel file has no values.")
    return _cap(text)


def file_out(f: AssistantFile) -> dict[str, Any]:
    return {"id": str(f.id), "name": f.name, "size": f.size, "kind": f.kind}


def blocks(f: AssistantFile) -> list[dict[str, Any]]:
    """The content blocks that carry one file to Claude."""
    label = {"type": "text", "text": f"Attached file: {f.name}"}
    if f.kind == "pdf":
        b64 = base64.b64encode(f.data).decode()
        doc = {
            "type": "document",
            "title": f.name,
            "source": {"type": "base64", "media_type": "application/pdf", "data": b64},
        }
        return [label, doc]
    if f.kind == "image":
        b64 = base64.b64encode(f.data).decode()
        return [
            label,
            {
                "type": "image",
                "source": {"type": "base64", "media_type": f.media_type, "data": b64},
            },
        ]
    doc = {
        "type": "document",
        "title": f.name,
        "source": {"type": "text", "media_type": "text/plain", "data": f.text_content},
    }
    return [label, doc]
