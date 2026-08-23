from __future__ import annotations

import hashlib
import json
import shlex
from typing import Any

from ..workspace import ALLOWED_BINARIES


OPERATOR_STATES = [
    "IDLE",
    "UNDERSTANDING",
    "PLANNING",
    "EXECUTING",
    "WAITING_FOR_APPROVAL",
    "OBSERVING",
    "VERIFYING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]

STATUS_TO_OPERATOR_STATE = {
    "queued": "IDLE",
    "planning": "PLANNING",
    "executing": "EXECUTING",
    "verifying": "VERIFYING",
    "awaiting_approval": "WAITING_FOR_APPROVAL",
    "cancelling": "CANCELLED",
    "cancelled": "CANCELLED",
    "complete": "COMPLETED",
    "error": "FAILED",
    "failed": "FAILED",
}

READ_ONLY_TOOLS = {
    "calculate",
    "current_time",
    "recall",
    "list_memory",
    "plan_tasks",
    "web_search",
    "list_workspace",
    "read_file",
}
LOW_RISK_TOOLS = {"remember"}
MODIFY_TOOLS = {"forget", "write_file"}
DESTRUCTIVE_TOOLS = {"delete_file"}

RISK_RANK = {"READ_ONLY": 0, "LOW_RISK": 1, "MODIFY": 2, "DESTRUCTIVE": 3}


def operator_state_for(status: str, override: str | None = None) -> str:
    if override and override in OPERATOR_STATES:
        return override
    return STATUS_TO_OPERATOR_STATE.get(status or "queued", "EXECUTING")


def classify_tool(name: str) -> str:
    if name in DESTRUCTIVE_TOOLS:
        return "DESTRUCTIVE"
    if name in MODIFY_TOOLS:
        return "MODIFY"
    if name in LOW_RISK_TOOLS:
        return "LOW_RISK"
    if name in READ_ONLY_TOOLS:
        return "READ_ONLY"
    return "LOW_RISK"


def classify_terminal(command: str) -> str:
    parts = shlex.split(command or "")
    binary = parts[0] if parts else ""
    if binary not in ALLOWED_BINARIES:
        return "DESTRUCTIVE"
    if binary in {"ls", "pwd", "cat", "head", "wc"}:
        return "READ_ONLY"
    if binary in {"git", "pytest", "python3"}:
        return "LOW_RISK"
    return "MODIFY"


def classify_plan(steps: list[dict[str, Any]]) -> str:
    level = "READ_ONLY"
    for step in steps or []:
        name = step.get("name") or ""
        risk = classify_tool(name)
        if RISK_RANK[risk] > RISK_RANK[level]:
            level = risk
    return level if steps else "READ_ONLY"


def server_requires_approval(capability: str, tools: Any | None = None) -> bool:
    """Server-derived gate. Planner/LLM cannot disable write/delete/destructive."""
    name = capability or ""
    if name in {"write_file", "delete_file"}:
        return True
    if name and classify_tool(name) == "DESTRUCTIVE":
        return True
    if tools is not None and name:
        try:
            spec = tools.get(name)
        except Exception:
            spec = None
        if spec is not None and getattr(spec, "requires_approval", False):
            return True
    return False


def action_fingerprint(capability: str, arguments: dict[str, Any] | None = None) -> str:
    blob = json.dumps({"capability": capability, "arguments": arguments or {}}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def approval_required_for(steps: list[dict[str, Any]], tools: Any | None = None) -> bool:
    for step in steps or []:
        name = step.get("name") or step.get("capability") or ""
        if server_requires_approval(name, tools):
            return True
    return False


DEFAULT_POLICY = {
    "approval_mode": "server_gates",
    "permissions": {"auto_read_only": False},
    "budget": {"max_steps": None, "max_writes": None},
}


def merge_policy(base: dict[str, Any] | None, patch: dict[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {
        "approval_mode": "server_gates",
        "permissions": {"auto_read_only": False},
        "budget": {"max_steps": None, "max_writes": None},
    }
    if base:
        if "approval_mode" in base and base["approval_mode"]:
            merged["approval_mode"] = str(base["approval_mode"])
        if "permissions" in base and isinstance(base["permissions"], dict):
            merged["permissions"].update(base["permissions"])
        if "budget" in base and isinstance(base["budget"], dict):
            merged["budget"].update(base["budget"])
    if patch:
        if "approval_mode" in patch and patch["approval_mode"] is not None:
            merged["approval_mode"] = str(patch["approval_mode"])
        if "permissions" in patch and isinstance(patch["permissions"], dict):
            merged["permissions"].update(patch["permissions"])
        if "budget" in patch and isinstance(patch["budget"], dict):
            merged["budget"].update(patch["budget"])
    return merged


def context_digest(context: dict[str, Any] | None) -> dict[str, Any]:
    context = context or {}
    return {
        "session_messages": len(context.get("session") or []),
        "memories": len(context.get("memories") or []),
        "recent_executions": len(context.get("recent_executions") or []),
        "failed_runs": len(context.get("failed_runs") or []),
        "pending_approvals": len(context.get("pending_approvals") or []),
        "jobs": len(context.get("jobs") or []),
        "workspace_files": (context.get("workspace") or {}).get("file_count") or 0,
        "capabilities": list(context.get("capabilities") or context.get("tools") or []),
    }


def build_task_model(
    *,
    intent: str,
    goal: str,
    steps: list[dict[str, Any]],
    constraints: list[str] | None = None,
    tools: Any | None = None,
    execution_state: str = "IDLE",
    subgoals: list[dict[str, Any]] | None = None,
    context: dict[str, Any] | None = None,
    policy: dict[str, Any] | None = None,
    verification: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from .decompose import subgoals_from_steps

    if subgoals is None:
        subgoals = subgoals_from_steps(steps, tools, intent=intent)
    required = []
    seen = set()
    for item in subgoals or []:
        name = item.get("capability")
        if name and name not in seen:
            seen.add(name)
            required.append(name)
    if not required:
        for step in steps or []:
            name = step.get("name")
            if name and name not in seen:
                seen.add(name)
                required.append(name)
    planned_steps = [
        {
            "name": item.get("capability"),
            "arguments": item.get("arguments") or {},
            "subgoal_id": item.get("id"),
        }
        for item in (subgoals or [])
        if item.get("capability")
    ]
    if not planned_steps:
        planned_steps = [{"name": step.get("name"), "arguments": step.get("arguments") or {}} for step in (steps or [])]
    risk = classify_plan([{"name": item.get("capability")} for item in (subgoals or [])] or steps)
    approval = any(bool(item.get("requires_approval")) for item in (subgoals or [])) or approval_required_for(steps, tools)
    constraint_list = list(constraints or [])
    if approval and "approval_required" not in constraint_list:
        constraint_list.append("approval_required")
    if risk == "DESTRUCTIVE" and "destructive_action" not in constraint_list:
        constraint_list.append("destructive_action")
    capabilities = []
    if tools is not None and hasattr(tools, "list"):
        capabilities = [spec.name for spec in tools.list()]
    elif context:
        capabilities = list(context.get("capabilities") or context.get("tools") or [])
    stored_policy = merge_policy(DEFAULT_POLICY, policy)
    return {
        "intent": intent,
        "goal": goal,
        "constraints": constraint_list,
        "required_tools": required,
        "planned_steps": planned_steps,
        "subgoals": subgoals or [],
        "risk_level": risk,
        "approval_required": approval,
        "execution_state": execution_state,
        "context_digest": context_digest(context),
        "verification": verification or {"items": [], "last": None},
        "capabilities": capabilities,
        "policy": stored_policy,
    }
