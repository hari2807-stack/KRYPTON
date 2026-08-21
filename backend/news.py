from __future__ import annotations

import re
from typing import Any

import httpx


def _strip(text: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", clean).strip()


def fetch_research(query: str, timeout: float = 12.0) -> dict[str, Any]:
    query = (query or "artificial intelligence").strip() or "artificial intelligence"
    headers = {"User-Agent": "KRYPTON/2.0"}
    items: list[dict[str, str]] = []
    errors: list[str] = []
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            hn = client.get(
                "https://hn.algolia.com/api/v1/search",
                params={"query": query, "tags": "story", "hitsPerPage": 8},
            )
            hn.raise_for_status()
            for hit in hn.json().get("hits") or []:
                title = hit.get("title") or ""
                url = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
                if title:
                    items.append(
                        {
                            "title": title,
                            "url": url,
                            "source": "Hacker News",
                            "snippet": (hit.get("story_text") or "")[:240],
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
                            "title": title,
                            "url": urls[index] if index < len(urls) else "",
                            "source": "Wikipedia",
                            "snippet": snippets[index] if index < len(snippets) else "",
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
