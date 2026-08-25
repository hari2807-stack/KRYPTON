from __future__ import annotations

import re
from typing import Any

SECRET_KEYS = {
    "api_key",
    "authorization",
    "token",
    "password",
    "secret",
    "llm_api_key",
    "access_token",
    "private_key",
    "secret_key",
    "auth_token",
    "client_secret",
    "session_token",
    "bearer",
}

# Regex patterns for high-entropy / API key signatures
_SECRET_PATTERNS = [
    re.compile(r"\b(sk-[a-zA-Z0-9_\-]{16,})\b"),
    re.compile(r"\b(ghp_[a-zA-Z0-9]{20,})\b"),
    re.compile(r"\b(gho_[a-zA-Z0-9]{20,})\b"),
    re.compile(r"\b(glpat-[a-zA-Z0-9_\-]{20,})\b"),
    re.compile(r"\b(xox[baprs]-[a-zA-Z0-9\-]{10,})\b"),
    re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"\bBearer\s+[a-zA-Z0-9_\-\.]{16,}\b", re.IGNORECASE),
    re.compile(r"\b(AIza[0-9A-Za-z_\-]{20,})\b"),
]


def contains_secret(text: str) -> bool:
    """Check whether a text string contains likely secret/credential material."""
    if not text:
        return False
    lowered = text.lower()
    for key in SECRET_KEYS:
        # Check key-value assignment patterns like "api_key=...", "api_key: ..."
        if re.search(rf"\b{re.escape(key)}\b\s*[:=]\s*\S+", lowered):
            return True
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return True
    return False


def sanitize_secret_content(text: str) -> str:
    """Redact secret patterns within a text string."""
    if not text:
        return text
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[redacted]", cleaned)
    for key in SECRET_KEYS:
        cleaned = re.sub(
            rf"(\b{re.escape(key)}\b\s*[:=]\s*)(\S+)",
            r"\1[redacted]",
            cleaned,
            flags=re.IGNORECASE,
        )
    return cleaned


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in SECRET_KEYS):
                clean[key] = "[redacted]"
            else:
                clean[key] = redact(item)
        return clean
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        cleaned = sanitize_secret_content(value)
        if len(cleaned) > 400:
            return cleaned[:400] + "…"
        return cleaned
    return value


def summarize_tool(name: str, result: Any, ok: bool) -> str:
    if not ok:
        if isinstance(result, dict) and result.get("error"):
            return str(result["error"])[:180]
        return "failed"
    if not isinstance(result, dict):
        return str(result)[:180]
    if name == "calculate":
        return f"{result.get('expression')} = {result.get('result')}"
    if name == "current_time":
        return str(result.get("human") or result.get("iso") or "ok")
    if name == "remember":
        return f"stored {result.get('key')}"
    if name == "recall":
        return result.get("status") or "recall"
    if name == "list_workspace":
        files = [item.get("path") for item in result.get("files") or [] if item.get("kind") == "file"]
        return f"{len(files)} files"
    if name == "read_file":
        return f"read {result.get('path')} ({len(result.get('content') or '')} chars)"
    if name == "write_file":
        return f"wrote {result.get('path')}"
    if name == "delete_file":
        return f"deleted {result.get('deleted') or result.get('path')}"
    if name == "web_search":
        return result.get("status") or "search"
    if name == "plan_tasks":
        return f"planned {len(result.get('steps') or [])} steps"
    if name == "list_memory":
        return f"{len(result.get('facts') or [])} facts"
    if name == "get_news":
        return f"found {result.get('count', len(result.get('items') or []))} news items"
    if name == "display_3d_object":
        return f"displayed {result.get('name')} in 3D workspace"
    if name == "edit_3d_scene":
        return str(result.get("message") or result.get("op") or "scene edited")
    if name == "search_3d_asset":
        return result.get("message") or f"asset search {result.get('status')}"
    if name == "import_3d_asset":
        return str(result.get("message") or result.get("status") or "import")
    if name == "run_scene_code":
        return "scene code executed" if result.get("status") in {"ok", "partial"} else str(result.get("error") or result.get("status"))
    if name == "device_control":
        return str(result.get("message") or result.get("reason") or result.get("status") or "device")
    if name == "open_settings":
        return f"settings {result.get('settings_action') or result.get('panel') or 'opened'}"
    if name == "open_app":
        return f"app {result.get('app') or result.get('package') or result.get('status')}"
    if name == "open_url":
        return f"url {result.get('url') or result.get('status')}"
    if name == "device_status":
        return f"device {result.get('model')} battery={result.get('battery_percent')}"
    if name == "deny_sensitive_action":
        return "sensitive action refused"
    return "ok"


def make_event(event_type: str, **payload: Any) -> dict[str, Any]:
    body = {"type": event_type, **redact(payload)}
    return body
