"""Fetch readable article text without inventing inaccessible content."""

from __future__ import annotations

import html as html_lib
import re
from typing import Any

import httpx


def _strip(text: str) -> str:
    clean = html_lib.unescape(text or "")
    clean = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", clean)
    clean = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", clean)
    clean = re.sub(r"(?is)<noscript[^>]*>.*?</noscript>", " ", clean)
    clean = re.sub(r"<[^>]+>", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def fetch_article(url: str, timeout: float = 12.0) -> dict[str, Any]:
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        return {"ok": False, "status": "invalid", "error": "A public http(s) URL is required.", "url": url}
    headers = {"User-Agent": "KRYPTON/22.0 article-reader"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            response = client.get(url)
            response.raise_for_status()
            ctype = (response.headers.get("content-type") or "").lower()
            if "text/html" not in ctype and "text/plain" not in ctype and "xml" not in ctype:
                return {
                    "ok": False,
                    "status": "unsupported",
                    "error": f"This URL is not readable HTML ({ctype or 'unknown type'}).",
                    "url": str(response.url),
                }
            raw = response.text or ""
    except Exception as exc:
        return {"ok": False, "status": "unreachable", "error": f"Could not retrieve the article: {exc}", "url": url}

    title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    title = _strip(title_match.group(1) if title_match else "") or url
    paragraphs = [_strip(chunk) for chunk in re.findall(r"(?is)<p[^>]*>(.*?)</p>", raw)]
    paragraphs = [p for p in paragraphs if len(p) > 60]
    body = " ".join(paragraphs)[:8000]
    if len(body) < 120:
        body = _strip(raw)[:4000]
    if len(body) < 80:
        return {
            "ok": False,
            "status": "empty",
            "error": "The page did not expose readable article text. I will not invent the content.",
            "url": url,
            "title": title,
        }
    summary = conversational_summary(title, body)
    return {
        "ok": True,
        "status": "ok",
        "url": url,
        "title": title,
        "text": body[:6000],
        "summary": summary,
        "chars": len(body),
    }


def conversational_summary(title: str, body: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", body)
    keep = [s.strip() for s in sentences if 40 < len(s) < 280][:4]
    if not keep:
        keep = [body[:280].rstrip() + "…"]
    joined = " ".join(keep)
    return f"Okay, this article — {title} — is basically saying: {joined}"
