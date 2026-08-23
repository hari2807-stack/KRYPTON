from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .events import redact
from .operator import classify_tool, operator_state_for

MAX_SUGGESTIONS = 12


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _file_count(ctx: Any) -> int:
    try:
        tree = ctx.workspace.list_tree()
    except Exception:
        return 0
    return len([item for item in tree if item.get("kind") == "file"])


def _failed_runs(ctx: Any, limit: int = 8) -> list[dict[str, Any]]:
    items = []
    for item in ctx.memory.list_executions(limit=limit):
        status = item.get("status")
        failed = None
        full = ctx.memory.get_execution(item["id"]) if item.get("id") else None
        if full:
            for step in reversed(full.get("steps") or []):
                if step.get("name") and step.get("ok") is False:
                    failed = {
                        "name": step.get("name"),
                        "arguments": redact(step.get("arguments") or {}),
                    }
                    break
        if status in {"error", "failed"} or failed:
            items.append(
                {
                    "id": item.get("id"),
                    "status": status,
                    "intent": item.get("intent"),
                    "failed_tool": failed,
                    "operator_state": item.get("operator_state") or operator_state_for(status or "error"),
                }
            )
        if len(items) >= 5:
            break
    return items


def build_suggestions(ctx: Any) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    approvals = ctx.memory.list_pending_approvals(limit=8)
    for item in approvals:
        items.append(
            {
                "id": f"approval-{item.get('id')}",
                "kind": "resume_approval",
                "title": "Pending approval",
                "detail": f"{item.get('tool') or 'change'} {(item.get('pending') or {}).get('path') or ''}".strip(),
                "action": "approve",
                "href": "#command",
                "execution_id": item.get("id"),
            }
        )

    for item in _failed_runs(ctx):
        if item.get("id") and any(
            existing.get("execution_id") == item["id"] and existing["kind"] == "resume_approval" for existing in items
        ):
            continue
        failed = item.get("failed_tool") or {}
        items.append(
            {
                "id": f"failed-{item.get('id')}",
                "kind": "retry_failed",
                "title": "Failed run",
                "detail": failed.get("name") or item.get("intent") or item.get("status") or "failed",
                "action": "retry",
                "href": "#command",
                "execution_id": item.get("id"),
            }
        )

    for job in ctx.memory.list_jobs(limit=8):
        if job.get("status") not in {"recorded", "waiting"}:
            continue
        items.append(
            {
                "id": f"job-{job.get('id')}",
                "kind": "start_job",
                "title": "Recorded job",
                "detail": f"{job.get('kind')} · {job.get('title')}",
                "action": "start_job",
                "href": "#command",
                "job_id": job.get("id"),
            }
        )

    files = _file_count(ctx)
    if files == 0:
        items.append(
            {
                "id": "workspace-empty",
                "kind": "workspace_empty",
                "title": "Workspace empty",
                "detail": "No files in the sandbox workspace.",
                "action": "inspect_workspace",
                "href": "#workspace",
            }
        )
    else:
        items.append(
            {
                "id": "workspace-present",
                "kind": "workspace_present",
                "title": "Workspace files",
                "detail": f"{files} files on disk.",
                "action": "inspect_workspace",
                "href": "#workspace",
            }
        )

    actionable = {item["kind"] for item in items} & {"resume_approval", "retry_failed", "start_job"}
    if not actionable:
        items.append(
            {
                "id": "idle",
                "kind": "idle",
                "title": "Operator idle",
                "detail": "No pending approvals, failed runs, or startable jobs.",
                "action": "none",
                "href": "#command",
            }
        )

    tools = [spec.name for spec in ctx.tools.list()] if getattr(ctx, "tools", None) else []
    return {
        "generated_at": _utc_now(),
        "items": items[:MAX_SUGGESTIONS],
        "capabilities": tools,
        "operator_state": (ctx.memory.operator_presence() or {}).get("operator_state") or "IDLE",
        "risk_note": {name: classify_tool(name) for name in tools},
    }
