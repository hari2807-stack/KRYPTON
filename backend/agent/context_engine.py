from __future__ import annotations

import re
from typing import Any

from .events import SECRET_KEYS, redact
from .operator import classify_tool, server_requires_approval

MAX_MESSAGES = 6
MAX_MESSAGE_CHARS = 240
MAX_MEMORIES = 5
MAX_EXECUTIONS = 5
MAX_WORKSPACE_FILES = 16
MAX_CONTEXT_CHARS = 4000
MAX_JOBS = 8
MAX_APPROVALS = 8
MAX_FAILED_RUNS = 5


def _clip(text: str, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _looks_secret(key: str, value: str) -> bool:
    from .events import contains_secret
    if contains_secret(key) or contains_secret(value):
        return True
    lowered = f"{key} {value}".lower()
    return any(part in lowered for part in SECRET_KEYS)


def _message_terms(message: str) -> list[str]:
    terms = [item for item in re.findall(r"[a-zA-Z][a-zA-Z0-9_\-]{2,}", message or "") if item.lower() not in {"the", "and", "for", "what", "check", "tell", "with"}]
    return terms[:6]


def _continuation_target(message: str, recent: list[dict[str, Any]]) -> dict[str, Any] | None:
    lower = (message or "").lower()
    if not re.search(r"\b(continue|retry|try again|resume|keep going|that task)\b", lower):
        return None
    for item in recent:
        status = item.get("status")
        if status in {"awaiting_approval", "error"} or item.get("failed_tool"):
            return item
        if status == "complete" and item.get("failed_tool"):
            return item
    return recent[0] if recent else None


def build_operator_context(
    ctx: Any,
    session_id: str | None,
    user_message: str,
    exclude_execution_id: str | None = None,
) -> dict[str, Any]:
    """Bounded operator context. Never dumps the full store."""
    session_messages = []
    if session_id:
        for item in ctx.memory.get_messages(session_id, limit=MAX_MESSAGES):
            session_messages.append(
                {
                    "role": item.get("role"),
                    "content": _clip(str(item.get("content") or ""), MAX_MESSAGE_CHARS),
                }
            )

    memories = []
    terms = _message_terms(user_message)
    query = " ".join(terms[:3])
    facts = ctx.memory.search_facts(query, limit=MAX_MEMORIES) if query else ctx.memory.search_facts("", limit=3)
    for fact in facts[:MAX_MEMORIES]:
        key = str(fact.get("key") or "")
        value = str(fact.get("value") or "")
        if _looks_secret(key, value):
            continue
        memories.append(
            {
                "id": fact.get("id"),
                "key": key,
                "value": _clip(value, 120),
                "category": fact.get("category") or "general",
                "source": fact.get("source") or "user",
                "importance": fact.get("importance", 0.5),
                "confidence": fact.get("confidence", 1.0),
                "scope": fact.get("scope") or "user",
            }
        )

    listed = ctx.memory.list_executions(limit=MAX_EXECUTIONS + 3)
    if session_id:
        listed = [item for item in listed if item.get("session_id") == session_id] or listed[:MAX_EXECUTIONS]
    recent_executions = []
    for item in listed[: MAX_EXECUTIONS + 2]:
        if exclude_execution_id and item.get("id") == exclude_execution_id:
            continue
        if len(recent_executions) >= MAX_EXECUTIONS:
            break
        failed_tool = None
        full = ctx.memory.get_execution(item["id"]) if item.get("id") else None
        if full:
            for step in reversed(full.get("steps") or []):
                if step.get("name") and step.get("ok") is False:
                    failed_tool = {
                        "name": step.get("name"),
                        "arguments": redact(step.get("arguments") or {}),
                    }
                    break
        recent_executions.append(
            {
                "id": item.get("id"),
                "run_seq": item.get("run_seq"),
                "status": item.get("status"),
                "run_state": item.get("run_state"),
                "operator_state": item.get("operator_state"),
                "intent": _clip(str(item.get("intent") or ""), 80),
                "failed_tool": failed_tool,
            }
        )

    latest = ctx.memory.latest_execution(session_id) if session_id else None
    run_state = (latest or {}).get("run_state") or "idle"
    operator_state = (latest or {}).get("operator_state") or "IDLE"

    workspace_items = []
    try:
        tree = ctx.workspace.list_tree()
    except Exception:
        tree = []
    files = [item for item in tree if item.get("kind") == "file"]
    files_sorted = sorted(files, key=lambda item: item.get("mtime") or 0, reverse=True)
    for item in files_sorted[:MAX_WORKSPACE_FILES]:
        workspace_items.append({"path": item.get("path"), "size": item.get("size") or 0})

    tools = [spec.name for spec in ctx.tools.list()]
    capabilities = [
        {
            "name": spec.name,
            "risk": classify_tool(spec.name),
            "requires_approval": bool(getattr(spec, "requires_approval", False) or server_requires_approval(spec.name, ctx.tools)),
        }
        for spec in ctx.tools.list()
    ]
    continuation = _continuation_target(user_message, recent_executions)

    failed_runs = []
    for item in recent_executions:
        if item.get("failed_tool") or item.get("status") in {"error", "failed"}:
            failed_runs.append(
                {
                    "id": item.get("id"),
                    "status": item.get("status"),
                    "intent": item.get("intent"),
                    "failed_tool": item.get("failed_tool"),
                }
            )
            if len(failed_runs) >= MAX_FAILED_RUNS:
                break

    pending_approvals = []
    try:
        for item in ctx.memory.list_pending_approvals(limit=MAX_APPROVALS):
            pending_approvals.append(
                {
                    "id": item.get("id"),
                    "tool": item.get("tool"),
                    "path": (item.get("pending") or {}).get("path"),
                    "run_seq": item.get("run_seq"),
                }
            )
    except Exception:
        pending_approvals = []

    jobs = []
    try:
        for item in ctx.memory.list_jobs(limit=MAX_JOBS):
            jobs.append(
                {
                    "id": item.get("id"),
                    "kind": item.get("kind"),
                    "title": _clip(str(item.get("title") or ""), 80),
                    "status": item.get("status"),
                }
            )
    except Exception:
        jobs = []

    context = {
        "request": _clip(user_message, 500),
        "session": session_messages,
        "memories": memories,
        "recent_executions": recent_executions,
        "failed_runs": failed_runs,
        "pending_approvals": pending_approvals,
        "jobs": jobs,
        "workspace": {"file_count": len(files), "files": workspace_items},
        "scene": getattr(ctx, "scene").digest() if getattr(ctx, "scene", None) is not None else {},
        "tools": tools,
        "capabilities": [item["name"] for item in capabilities],
        "capability_details": capabilities,
        "run_state": run_state,
        "operator_state": operator_state,
        "continuation": continuation,
        "memory_layers": {
            "short_term": "session",
            "persistent": "facts",
            "execution_history": "executions",
            "workspace_facts": "workspace",
        },
    }
    encoded = str(context)
    context["bounded"] = True
    context["approx_chars"] = min(len(encoded), MAX_CONTEXT_CHARS)
    return context


def compact_context_for_llm(context: dict[str, Any]) -> str:
    lines = [
        "Operator context (bounded, not a full dump):",
        f"Request: {context.get('request')}",
        f"Capabilities: {', '.join(context.get('capabilities') or context.get('tools') or [])}",
        f"Workspace files ({(context.get('workspace') or {}).get('file_count') or 0}): "
        + ", ".join(item.get("path") or "" for item in ((context.get("workspace") or {}).get("files") or [])[:8]),
    ]
    scene = context.get("scene") or {}
    if scene:
        lines.append(
            f"3D scene: {scene.get('object_count') or 0} objects, selected={scene.get('selected_name') or 'none'} kind={scene.get('selected_kind') or '-'}"
        )
    memories = context.get("memories") or []
    if memories:
        lines.append("Persistent memory: " + "; ".join(f"{item['key']}={item['value']}" for item in memories[:4]))
    recent = context.get("recent_executions") or []
    if recent:
        lines.append(
            "Recent runs: "
            + "; ".join(
                f"#{item.get('run_seq') or '?'} {item.get('status')} {item.get('intent')}"
                for item in recent[:4]
            )
        )
    if context.get("failed_runs"):
        lines.append("Failed runs: " + ", ".join(str(item.get("id")) for item in (context.get("failed_runs") or [])[:3]))
    if context.get("pending_approvals"):
        lines.append(f"Pending approvals: {len(context.get('pending_approvals') or [])}")
    if context.get("jobs"):
        lines.append("Jobs: " + "; ".join(f"{item.get('kind')}:{item.get('status')}" for item in (context.get("jobs") or [])[:4]))
    if context.get("continuation"):
        cont = context["continuation"]
        lines.append(
            f"Possible continuation of {cont.get('id')} status={cont.get('status')} failed={cont.get('failed_tool')}"
        )
    lines.append("Distinguish known facts, inferences, and executed tools. Never invent tool results.")
    return _clip("\n".join(lines), 1500)


def context_event_payload(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_messages": len(context.get("session") or []),
        "memories": len(context.get("memories") or []),
        "recent_executions": len(context.get("recent_executions") or []),
        "workspace_files": (context.get("workspace") or {}).get("file_count") or 0,
        "tools": len(context.get("tools") or []),
        "capabilities": len(context.get("capabilities") or []),
        "failed_runs": len(context.get("failed_runs") or []),
        "pending_approvals": len(context.get("pending_approvals") or []),
        "jobs": len(context.get("jobs") or []),
        "scene_objects": (context.get("scene") or {}).get("object_count") or 0,
        "run_state": context.get("run_state"),
        "continuation": bool(context.get("continuation")),
        "bounded": True,
    }
