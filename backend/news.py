from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any

import httpx


def _strip(text: str) -> str:
    clean = html.unescape(text or "")
    clean = re.sub(r"<[^>]+>", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def fetch_research(query: str, timeout: float = 12.0) -> dict[str, Any]:
    raw_query = (query or "").strip()
    general = raw_query.lower() in {
        "",
        "news",
        "latest",
        "latest news",
        "headlines",
        "top stories",
        "today",
        "current events",
    }
    query = raw_query or "top stories"
    headers = {"User-Agent": "KRYPTON/3.0"}
    items: list[dict[str, str]] = []
    errors: list[str] = []
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            params: dict[str, Any] = {"hitsPerPage": 8, "tags": "front_page" if general else "story"}
            if not general:
                params["query"] = query
            hn = client.get("https://hn.algolia.com/api/v1/search", params=params)
            hn.raise_for_status()
            for hit in hn.json().get("hits") or []:
                title = _strip(hit.get("title") or "")
                url = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
                if title:
                    created = hit.get("created_at") or datetime.fromtimestamp(hit.get("created_at_i") or 0, tz=timezone.utc).isoformat()
                    items.append(
                        {
                            "title": title,
                            "url": url,
                            "source": "Hacker News",
                            "category": "research",
                            "published_at": created,
                            "snippet": _strip(hit.get("story_text") or hit.get("comment_text") or "")[:280],
                        }
                    )
    except Exception as exc:
        errors.append(f"hn: {exc}")

    if len(items) < 3:
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
                wiki = client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "opensearch",
                        "search": query,
                        "limit": 5,
                        "namespace": 0,
                        "format": "json",
                    },
                )
                wiki.raise_for_status()
                data = wiki.json()
                titles = data[1] if len(data) > 1 else []
                snippets = data[2] if len(data) > 2 else []
                urls = data[3] if len(data) > 3 else []
                for index, title in enumerate(titles):
                    items.append(
                        {
                            "title": _strip(title),
                            "url": urls[index] if index < len(urls) else "",
                            "source": "Wikipedia",
                            "category": "reference",
                            "published_at": datetime.now(timezone.utc).isoformat(),
                            "snippet": _strip(snippets[index] if index < len(snippets) else "")[:280],
                        }
                    )
        except Exception as exc:
            errors.append(f"wiki: {exc}")

    return {
        "query": query,
        "items": items,
        "status": "ok" if items else "empty",
        "errors": errors,
    }


def fetch_article(url: str, timeout: float = 12.0) -> dict[str, Any]:
    from .agent.intel import fetch_webpage, summarize_text

    page = fetch_webpage(url, timeout=timeout)
    if page.get("status") != "ok":
        return page
    text = page.get("text") or ""
    page["summary"] = summarize_text(text, 720)
    page["kind"] = "article"
    return page
