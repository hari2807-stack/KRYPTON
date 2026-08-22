from __future__ import annotations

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


def approval_required_for(steps: list[dict[str, Any]], tools: Any | None = None) -> bool:
    for step in steps or []:
        name = step.get("name") or ""
        if name in {"write_file", "delete_file"}:
            return True
        if tools is not None:
            try:
                spec = tools.get(name)
            except Exception:
                spec = None
            if spec is not None and getattr(spec, "requires_approval", False):
                return True
    return False


def build_task_model(
    *,
    intent: str,
    goal: str,
    steps: list[dict[str, Any]],
    constraints: list[str] | None = None,
    tools: Any | None = None,
    execution_state: str = "IDLE",
) -> dict[str, Any]:
    required = []
    seen = set()
    for step in steps or []:
        name = step.get("name")
        if name and name not in seen:
            seen.add(name)
            required.append(name)
    risk = classify_plan(steps)
    approval = approval_required_for(steps, tools)
    constraint_list = list(constraints or [])
    if approval and "approval_required" not in constraint_list:
        constraint_list.append("approval_required")
    if risk == "DESTRUCTIVE" and "destructive_action" not in constraint_list:
        constraint_list.append("destructive_action")
    return {
        "intent": intent,
        "goal": goal,
        "constraints": constraint_list,
        "required_tools": required,
        "planned_steps": [
            {"name": step.get("name"), "arguments": step.get("arguments") or {}} for step in (steps or [])
        ],
        "risk_level": risk,
        "approval_required": approval,
        "execution_state": execution_state,
    }
