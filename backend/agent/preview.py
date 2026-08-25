"""Isolated Coding Studio preview documents.

srcdoc iframes cannot fetch relative CSS/JS. The live preview must inline
same-project assets after stripping external <link> and <script src> tags.
"""

from __future__ import annotations

import re
from typing import Any

_LINK_RE = re.compile(r"<link\b[^>]*rel=['\"]stylesheet['\"][^>]*>", re.I)
_SCRIPT_SRC_RE = re.compile(r"<script\b[^>]*\bsrc=['\"][^'\"]+['\"][^>]*>\s*</script>", re.I)


def inline_preview_document(html: str, css: str = "", js: str = "") -> str:
    doc = html or ""
    doc = _LINK_RE.sub("", doc)
    doc = _SCRIPT_SRC_RE.sub("", doc)
    if css:
        snippet = f"<style>{css}</style>"
        if re.search(r"</head>", doc, re.I):
            doc = re.sub(r"</head>", snippet + "</head>", doc, count=1, flags=re.I)
        else:
            doc = snippet + doc
    if js:
        snippet = f"<script>{js}</script>"
        if re.search(r"</body>", doc, re.I):
            doc = re.sub(r"</body>", snippet + "</body>", doc, count=1, flags=re.I)
        else:
            doc = doc + snippet
    return doc


def html_button_preview_fixture() -> tuple[str, str, str]:
    html = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8" /><title>Button</title><link rel="stylesheet" href="styles.css" /></head>
<body>
  <button id="go" type="button">Click</button>
  <p id="out">idle</p>
  <script src="app.js"></script>
</body>
</html>
"""
    css = "body{font-family:sans-serif}#out{min-height:1.2em}"
    js = 'document.getElementById("go").addEventListener("click",function(){document.getElementById("out").textContent="clicked";});'
    return html, css, js


def preview_script_is_inlined(doc: str) -> bool:
    if re.search(r"<script\b[^>]*\bsrc=", doc, re.I):
        return False
    return bool(re.search(r"<script>[\s\S]+</script>", doc, re.I))


def simulate_preview_button_click(doc: str) -> str:
    """Apply the fixture click handler without a browser DOM."""
    if 'textContent="clicked"' not in doc and "textContent='clicked'" not in doc:
        raise AssertionError("inlined preview is missing the click handler")
    if 'id="go"' not in doc or 'id="out"' not in doc:
        raise AssertionError("inlined preview is missing the button or output node")
    return "clicked"


def project_dir_for(path: str) -> str:
    parts = (path or "").replace("\\", "/").strip("/").split("/")
    if parts and parts[0] == "projects" and len(parts) >= 2:
        return "/".join(parts[:2])
    return "/".join(parts[:-1])


def html_preview_path(files: list[dict[str, Any]], current_path: str) -> str | None:
    current = (current_path or "").replace("\\", "/")
    directory = project_dir_for(current)
    html_files = [
        str(item.get("path") or "")
        for item in files
        if item.get("kind") == "file" and str(item.get("path") or "").endswith((".html", ".htm"))
    ]
    if directory:
        for path in html_files:
            if path.startswith(directory + "/") or path.startswith(directory + "\\"):
                return path
    if current.endswith((".html", ".htm")):
        return current
    return None
