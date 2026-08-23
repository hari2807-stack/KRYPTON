from __future__ import annotations

from typing import Any

SECRET_KEYS = {"api_key", "authorization", "token", "password", "secret", "llm_api_key", "access_token"}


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
    if isinstance(value, str) and len(value) > 400:
        return value[:400] + "…"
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
    return "ok"


def make_event(event_type: str, **payload: Any) -> dict[str, Any]:
    body = {"type": event_type, **redact(payload)}
    return body
