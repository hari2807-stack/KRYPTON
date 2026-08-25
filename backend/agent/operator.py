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
    "read_webpage",
    "read_article",
    "analyze_file",
    "scaffold_project",
    "create_project",
    "build_project",
    "preview_project",
    "list_workspace",
    "list_files",
    "read_file",
    "get_news",
    "display_3d_object",
    "edit_3d_scene",
    "search_3d_asset",
    "run_scene_code",
    "device_status",
    "deny_sensitive_action",
}
LOW_RISK_TOOLS = {
    "remember",
    "device_control",
    "open_settings",
    "open_app",
    "open_url",
    "import_3d_asset",
    "run_python",
    "run_code",
    "run_command",
    "test_project",
}
MODIFY_TOOLS = {"forget", "write_file", "create_file", "edit_file", "clear_memory"}
DESTRUCTIVE_TOOLS = {"delete_file"}

RISK_RANK = {"READ_ONLY": 0, "LOW_RISK": 1, "MODIFY": 2, "DESTRUCTIVE": 3}

TOOL_ACTIVITY_LABELS = {
    "web_search": "SEARCHING",
    "get_news": "SEARCHING",
    "read_webpage": "READING",
    "read_article": "READING",
    "analyze_file": "READING",
    "read_file": "READING",
    "list_workspace": "READING",
    "list_files": "READING",
    "scaffold_project": "BUILDING",
    "create_project": "BUILDING",
    "build_project": "BUILDING",
    "write_file": "WRITING",
    "create_file": "WRITING",
    "edit_file": "WRITING",
    "run_python": "RUNNING",
    "run_code": "RUNNING",
    "run_command": "RUNNING",
    "test_project": "RUNNING",
    "preview_project": "PREVIEW",
    "display_3d_object": "GENERATING",
    "edit_3d_scene": "GENERATING",
    "import_3d_asset": "GENERATING",
    "run_scene_code": "GENERATING",
    "search_3d_asset": "SEARCHING",
    "open_app": "OPENING",
    "open_url": "OPENING",
    "open_settings": "OPENING",
    "calculate": "CALCULATING",
}


def activity_label_for(name: str) -> str:
    return TOOL_ACTIVITY_LABELS.get(name or "", "WORKING")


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
    if binary in {"git", "pytest", "python3", "python"}:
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


SAFE_WRITE_PREFIXES = ("projects/", "uploads/")
SAFE_WRITE_ROOT_EXTS = {".py", ".html", ".htm", ".css", ".js", ".ts", ".json", ".md", ".txt", ".svg"}
GATED_WRITE_PREFIXES = ("notes/",)


def is_safe_workspace_write(path: str) -> bool:
    rel = (path or "").strip().lstrip("/").replace("\\", "/")
    if not rel or ".." in rel.split("/"):
        return False
    lower = rel.lower()
    if lower.startswith(GATED_WRITE_PREFIXES) or lower == "notes":
        return False
    if lower.startswith(SAFE_WRITE_PREFIXES):
        return True
    if "/" not in rel:
        suffix = ""
        if "." in rel:
            suffix = "." + rel.rsplit(".", 1)[-1].lower()
        return suffix in SAFE_WRITE_ROOT_EXTS
    return False


def server_requires_approval(capability: str, tools: Any | None = None, arguments: dict[str, Any] | None = None) -> bool:
    """Server-derived gate. Planner/LLM cannot disable delete/destructive or notes writes."""
    name = capability or ""
    args = arguments or {}
    if name == "delete_file":
        return True
    if name in {"write_file", "create_file", "edit_file"}:
        path = str(args.get("path") or "")
        if path and is_safe_workspace_write(path):
            return False
        return True
    if name and classify_tool(name) == "DESTRUCTIVE":
        return True
    if tools is not None and name:
        try:
            spec = tools.get(name)
        except Exception:
            spec = None
        if spec is not None and getattr(spec, "requires_approval", False):
            if name in {"write_file", "create_file", "edit_file"}:
                path = str(args.get("path") or "")
                return not (path and is_safe_workspace_write(path))
            return True
    return False


def action_fingerprint(capability: str, arguments: dict[str, Any] | None = None) -> str:
    blob = json.dumps({"capability": capability, "arguments": arguments or {}}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def approval_required_for(steps: list[dict[str, Any]], tools: Any | None = None) -> bool:
    for step in steps or []:
        name = step.get("name") or step.get("capability") or ""
        if server_requires_approval(name, tools, step.get("arguments") if isinstance(step, dict) else None):
            return True
    return False


DEFAULT_POLICY = {
    "approval_mode": "server_gates",
    "permissions": {
        "auto_read_only": False,
        "allowed_tools": None,
        "denied_tools": [],
        "protected_paths": [],
    },
    "budget": {
        "max_steps": None,
        "max_writes": None,
        "max_duration_seconds": None,
        "max_tool_calls_per_minute": None,
    },
}


def is_tool_allowed(name: str, policy: dict[str, Any] | None) -> tuple[bool, str]:
    """Check if tool execution is allowed under policy permissions."""
    if not name:
        return True, ""
    policy = policy or DEFAULT_POLICY
    permissions = (policy.get("permissions") or {}) if isinstance(policy, dict) else {}
    denied = permissions.get("denied_tools") or []
    if isinstance(denied, (list, set, tuple)) and name in denied:
        return False, f"Tool `{name}` is denied by operator policy"
    allowed = permissions.get("allowed_tools")
    if allowed is not None and isinstance(allowed, (list, set, tuple)) and name not in allowed:
        return False, f"Tool `{name}` is not in allowed_tools policy"
    return True, ""


def is_path_protected(path: str | None, policy: dict[str, Any] | None) -> tuple[bool, str]:
    """Check if file modification path is protected under policy permissions."""
    if not path:
        return False, ""
    policy = policy or DEFAULT_POLICY
    permissions = (policy.get("permissions") or {}) if isinstance(policy, dict) else {}
    protected = permissions.get("protected_paths") or []
    if not isinstance(protected, (list, set, tuple)):
        return False, ""
    norm_path = str(path).strip().lstrip("./").lstrip("/")
    for pattern in protected:
        pattern_str = str(pattern).strip().lstrip("./").lstrip("/")
        if not pattern_str:
            continue
        if pattern_str.endswith("/"):
            if norm_path == pattern_str.rstrip("/") or norm_path.startswith(pattern_str):
                return True, f"Path `{path}` is protected by operator policy ({pattern})"
        else:
            if norm_path == pattern_str or norm_path.startswith(pattern_str + "/"):
                return True, f"Path `{path}` is protected by operator policy ({pattern})"
    return False, ""


def merge_policy(base: dict[str, Any] | None, patch: dict[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {
        "approval_mode": "server_gates",
        "permissions": {
            "auto_read_only": False,
            "allowed_tools": None,
            "denied_tools": [],
            "protected_paths": [],
        },
        "budget": {
            "max_steps": None,
            "max_writes": None,
            "max_duration_seconds": None,
            "max_tool_calls_per_minute": None,
        },
    }
    if base:
        if "approval_mode" in base and base["approval_mode"]:
            merged["approval_mode"] = str(base["approval_mode"])
        if "permissions" in base and isinstance(base["permissions"], dict):
            merged["permissions"].update(base["permissions"])
            if "allowed_tools" in base["permissions"]:
                val = base["permissions"]["allowed_tools"]
                merged["permissions"]["allowed_tools"] = list(val) if val is not None else None
            if "denied_tools" in base["permissions"]:
                val = base["permissions"]["denied_tools"]
                merged["permissions"]["denied_tools"] = list(val) if val is not None else []
            if "protected_paths" in base["permissions"]:
                val = base["permissions"]["protected_paths"]
                merged["permissions"]["protected_paths"] = list(val) if val is not None else []
        if "budget" in base and isinstance(base["budget"], dict):
            merged["budget"].update(base["budget"])
    if patch:
        if "approval_mode" in patch and patch["approval_mode"] is not None:
            merged["approval_mode"] = str(patch["approval_mode"])
        if "permissions" in patch and isinstance(patch["permissions"], dict):
            merged["permissions"].update(patch["permissions"])
            if "allowed_tools" in patch["permissions"]:
                val = patch["permissions"]["allowed_tools"]
                base_allowed = base.get("permissions", {}).get("allowed_tools") if base else None
                if val is not None and base_allowed is not None:
                    merged["permissions"]["allowed_tools"] = [tool for tool in val if tool in base_allowed]
                elif val is not None:
                    merged["permissions"]["allowed_tools"] = list(val)
                else:
                    merged["permissions"]["allowed_tools"] = base_allowed
            if "denied_tools" in patch["permissions"]:
                val = patch["permissions"]["denied_tools"]
                base_denied = base.get("permissions", {}).get("denied_tools", []) if base else []
                merged["permissions"]["denied_tools"] = list(dict.fromkeys(list(base_denied) + list(val or [])))
            if "protected_paths" in patch["permissions"]:
                val = patch["permissions"]["protected_paths"]
                base_protected = base.get("permissions", {}).get("protected_paths", []) if base else []
                merged["permissions"]["protected_paths"] = list(dict.fromkeys(list(base_protected) + list(val or [])))
        if "budget" in patch and isinstance(patch["budget"], dict):
            for k, v in patch["budget"].items():
                if v is not None:
                    merged["budget"][k] = v
                elif k not in merged["budget"] or merged["budget"][k] is None:
                    merged["budget"][k] = None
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

    stored_policy = merge_policy(DEFAULT_POLICY, policy)
    if subgoals is None:
        subgoals = subgoals_from_steps(steps, tools, intent=intent, policy=stored_policy)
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
