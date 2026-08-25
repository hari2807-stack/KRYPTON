from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import httpx

TRUSTED_FEEDS: tuple[tuple[str, str, str], ...] = (
    ("BBC News", "https://feeds.bbci.co.uk/news/rss.xml", "world"),
    ("BBC Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml", "technology"),
    ("NPR", "https://feeds.npr.org/1001/rss.xml", "world"),
    ("NASA", "https://www.nasa.gov/rss/dyn/breaking_news.rss", "science"),
    ("The Guardian", "https://www.theguardian.com/world/rss", "world"),
    ("Reuters", "https://feeds.reuters.com/reuters/topNews", "world"),
    ("UK Government", "https://www.gov.uk/government/announcements.atom", "official"),
)

TRUSTED_HOSTS = {
    "bbc.co.uk",
    "bbc.com",
    "feeds.bbci.co.uk",
    "npr.org",
    "feeds.npr.org",
    "nasa.gov",
    "www.nasa.gov",
    "theguardian.com",
    "www.theguardian.com",
    "gov.uk",
    "www.gov.uk",
    "reuters.com",
    "www.reuters.com",
    "apnews.com",
    "ap.org",
}

_ATOM = "{http://www.w3.org/2005/Atom}"
_GENERAL = {
    "",
    "news",
    "latest",
    "latest news",
    "headlines",
    "top stories",
    "today",
    "current events",
}


def _strip(text: str) -> str:
    clean = html.unescape(text or "")
    clean = re.sub(r"<[^>]+>", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def _text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return _strip("".join(node.itertext()))


def _parse_date(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    try:
        return parsedate_to_datetime(text).astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        cleaned = text.replace("Z", "+00:00")
        return datetime.fromisoformat(cleaned).astimezone(timezone.utc).isoformat()
    except Exception:
        return text


def _host(url: str) -> str:
    host = (urlparse(url or "").netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def is_trusted_news_url(url: str) -> bool:
    host = _host(url)
    if not host:
        return False
    return any(host == allowed or host.endswith("." + allowed) for allowed in TRUSTED_HOSTS)


def _items_from_rss(xml_text: str, source: str, category: str) -> list[dict[str, str]]:
    root = ET.fromstring(xml_text)
    items: list[dict[str, str]] = []
    for item in root.findall("./channel/item"):
        title = _text(item.find("title"))
        link = _text(item.find("link"))
        if not title or not link:
            continue
        items.append(
            {
                "title": title,
                "url": link,
                "source": source,
                "category": category,
                "published_at": _parse_date(_text(item.find("pubDate"))),
                "snippet": _text(item.find("description"))[:280],
                "verified": "true" if is_trusted_news_url(link) else "feed",
            }
        )
    for entry in root.findall(f".//{_ATOM}entry") + root.findall("./entry"):
        title = _text(entry.find(f"{_ATOM}title")) or _text(entry.find("title"))
        link = ""
        for child in list(entry):
            if child.tag in {f"{_ATOM}link", "link"}:
                link = (child.get("href") or _text(child) or "").strip()
                if link:
                    break
        if not title or not link:
            continue
        summary = _text(entry.find(f"{_ATOM}summary")) or _text(entry.find("summary"))
        if not summary:
            summary = _text(entry.find(f"{_ATOM}content")) or _text(entry.find("content"))
        published = _text(entry.find(f"{_ATOM}updated")) or _text(entry.find(f"{_ATOM}published")) or _text(entry.find("updated"))
        items.append(
            {
                "title": title,
                "url": link,
                "source": source,
                "category": category,
                "published_at": _parse_date(published),
                "snippet": summary[:280],
                "verified": "true" if is_trusted_news_url(link) else "feed",
            }
        )
    return items


def _matches_topic(item: dict[str, str], query: str) -> bool:
    blob = f"{item.get('title', '')} {item.get('snippet', '')}".lower()
    stop = {"the", "and", "for", "latest", "news", "batao", "dikhao", "kholo", "show", "tell", "about"}
    tokens = [part for part in re.split(r"[^a-z0-9]+", query.lower()) if part and part not in stop]
    tokens = [token for token in tokens if len(token) > 2 or token in {"ai"}]
    if not tokens:
        return True
    return any(token in blob for token in tokens)


def fetch_research(query: str, timeout: float = 12.0) -> dict[str, Any]:
    raw_query = (query or "").strip()
    general = raw_query.lower() in _GENERAL
    query = raw_query or "top stories"
    headers = {"User-Agent": "KRYPTON/3.1 (trusted-news)"}
    items: list[dict[str, str]] = []
    errors: list[str] = []
    tech = any(token in query.lower() for token in ("ai", "artificial", "tech", "computer", "gemini", "openai"))
    feeds = list(TRUSTED_FEEDS)
    if not general and tech:
        feeds = [feeds[1], feeds[0], *feeds[2:]]
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            for source, url, category in feeds:
                try:
                    response = client.get(url)
                    response.raise_for_status()
                    items.extend(_items_from_rss(response.text, source, category))
                except Exception as exc:
                    errors.append(f"{source}: {exc}")
    except Exception as exc:
        errors.append(f"news: {exc}")

    if not general:
        filtered = [item for item in items if _matches_topic(item, query)]
        if filtered:
            items = filtered

    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in items:
        key = item.get("url") or item.get("title") or ""
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    unique.sort(key=lambda item: item.get("published_at") or "", reverse=True)
    unique = unique[:8]
    return {
        "query": query,
        "items": unique,
        "status": "ok" if unique else "empty",
        "errors": errors,
        "source_kind": "trusted-rss",
    }


def fetch_article(url: str, timeout: float = 12.0) -> dict[str, Any]:
    from .agent.intel import fetch_webpage, summarize_text

    page = fetch_webpage(url, timeout=timeout)
    if page.get("status") != "ok":
        return page
    text = page.get("text") or ""
    page["summary"] = summarize_text(text, 720)
    page["kind"] = "article"
    page["source_verified"] = is_trusted_news_url(url)
    return page
