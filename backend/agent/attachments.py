"""Extract usable content from chat attachments. Never pretend to read unseen bytes."""

from __future__ import annotations

import base64
import csv
import io
import json
import re
from typing import Any

ALLOWED_TYPES = {
    "text/plain": "txt",
    "text/csv": "csv",
    "application/json": "json",
    "application/pdf": "pdf",
    "image/png": "image",
    "image/jpeg": "image",
    "image/webp": "image",
    "image/gif": "image",
}


def infer_kind(name: str, mime: str) -> str:
    mime = (mime or "").split(";")[0].strip().lower()
    if mime in ALLOWED_TYPES:
        return ALLOWED_TYPES[mime]
    lower = (name or "").lower()
    for ext, kind in {
        ".txt": "txt",
        ".csv": "csv",
        ".json": "json",
        ".pdf": "pdf",
        ".md": "txt",
        ".png": "image",
        ".jpg": "image",
        ".jpeg": "image",
        ".webp": "image",
    }.items():
        if lower.endswith(ext):
            return kind
    return "txt"


def extract_pdf_text(data: bytes) -> str:
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.+?)\r?\nendstream", data, flags=re.S):
        block = match.group(1)
        try:
            text = block.decode("latin-1", errors="ignore")
        except Exception:
            continue
        readable = "".join(ch if 32 <= ord(ch) < 127 or ch in "\n\t" else " " for ch in text)
        readable = re.sub(r"\s+", " ", readable).strip()
        if len(readable) > 40:
            chunks.append(readable)
    strings = re.findall(rb"\(([^)]{4,200})\)", data)
    extra = []
    for raw in strings[:80]:
        try:
            extra.append(raw.decode("latin-1", errors="ignore"))
        except Exception:
            continue
    body = " ".join(chunks + extra)
    return re.sub(r"\s+", " ", body).strip()[:12000]


def from_client(item: dict[str, Any] | None) -> dict[str, Any]:
    item = item or {}
    name = str(item.get("name") or "attachment")
    mime = str(item.get("mime") or "text/plain")
    content = item.get("content")
    data: bytes | None = None
    raw_b64 = item.get("data")
    if isinstance(raw_b64, str) and raw_b64.strip():
        try:
            data = base64.b64decode(raw_b64)
        except Exception:
            data = None
    return process_attachment(name=name, mime=mime, content=content if isinstance(content, str) else None, data=data)


def process_attachment(name: str, mime: str, content: str | None = None, data: bytes | None = None) -> dict[str, Any]:
    kind = infer_kind(name, mime)
    payload: dict[str, Any] = {"name": name or "attachment", "kind": kind, "mime": mime, "ok": True}
    if kind == "image":
        payload["text"] = ""
        payload["message"] = (
            f"Attached image `{name}`. I received the file, but I cannot visually inspect pixels "
            "without a vision model. Ask about the filename, or attach TXT/PDF/CSV/JSON so I can read the content."
        )
        payload["visual"] = False
        return payload
    raw = content if content is not None else ""
    if data and not raw:
        if kind == "pdf":
            raw = extract_pdf_text(data)
        else:
            raw = data.decode("utf-8", errors="replace")
    if kind == "json":
        try:
            parsed = json.loads(raw)
            payload["text"] = json.dumps(parsed, indent=2)[:12000]
            payload["message"] = f"Read JSON `{name}`."
            return payload
        except Exception as exc:
            payload["ok"] = False
            payload["error"] = f"JSON is not valid: {exc}"
            payload["text"] = raw[:4000]
            return payload
    if kind == "csv":
        reader = csv.reader(io.StringIO(raw))
        rows = list(reader)[:80]
        payload["text"] = "\n".join([", ".join(row) for row in rows])[:12000]
        payload["rows"] = len(rows)
        payload["message"] = f"Read CSV `{name}` with {len(rows)} sampled rows."
        return payload
    if kind == "pdf":
        text = extract_pdf_text(data or raw.encode("utf-8", errors="ignore"))
        if len(text) < 40:
            payload["ok"] = False
            payload["error"] = "This PDF did not expose extractable text. I will not invent the contents."
            payload["text"] = ""
            return payload
        payload["text"] = text
        payload["message"] = f"Read PDF `{name}`."
        return payload
    payload["text"] = (raw or "")[:12000]
    payload["message"] = f"Read `{name}`."
    if not payload["text"].strip():
        payload["ok"] = False
        payload["error"] = "The file was empty."
    return payload
