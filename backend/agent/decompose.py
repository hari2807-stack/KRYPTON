from __future__ import annotations

from typing import Any

from .operator import classify_tool, server_requires_approval

SUBGOAL_FIELDS = (
    "id",
    "title",
    "intent",
    "capability",
    "arguments",
    "depends_on",
    "risk",
    "requires_approval",
    "rationale",
    "expected_result",
    "status",
)

EXPECTED_RESULTS = {
    "calculate": "numeric result field for the expression",
    "current_time": "utc time object with iso and human fields",
    "remember": "stored fact with matching key",
    "recall": "found fact or search list from memory",
    "forget": "deleted or missing status for key",
    "list_memory": "facts list from persistent memory",
    "plan_tasks": "steps list for the goal",
    "web_search": "results list or explicit disabled/error status",
    "list_workspace": "files array of workspace entries",
    "read_file": "file content string at the requested path",
    "write_file": "workspace file exists at the written path",
    "delete_file": "path no longer present in the workspace tree",
    "get_news": "news articles or search items for query",
    "display_3d_object": "3D object displayed status with model name",
    "edit_3d_scene": "scene object actually changed with observable snapshot",
    "search_3d_asset": "search results or explicit disabled/error plus procedural fallback",
    "import_3d_asset": "imported GLB/GLTF or honest procedural fallback",
    "run_scene_code": "validated scene DSL executed against the 3D workspace",
    "device_control": "executed device change, permission request, or official Settings intent",
    "open_settings": "official Android settings action",
    "open_app": "launched package or browser fallback",
    "open_url": "http(s) VIEW intent without autonomous browsing",
    "device_status": "permitted device information snapshot",
    "deny_sensitive_action": "explicit refusal of a sensitive device action",
}

TITLES = {
    "calculate": "Evaluate expression",
    "current_time": "Read current time",
    "remember": "Store persistent fact",
    "recall": "Recall persistent fact",
    "forget": "Forget persistent fact",
    "list_memory": "List persistent memory",
    "plan_tasks": "Plan tasks",
    "web_search": "Search the web",
    "list_workspace": "List workspace files",
    "read_file": "Read workspace file",
    "write_file": "Write workspace file",
    "delete_file": "Delete workspace file",
    "get_news": "Fetch latest news headlines",
    "display_3d_object": "Display 3D object in workspace",
    "edit_3d_scene": "Edit holographic 3D scene",
    "search_3d_asset": "Search for a GLB/GLTF 3D asset",
    "import_3d_asset": "Import a 3D asset or procedural fallback",
    "run_scene_code": "Run 3D scene code in the workspace",
    "device_control": "Control Android device capability",
    "open_settings": "Open Android settings panel",
    "open_app": "Open installed Android app",
    "open_url": "Open website in device browser",
    "device_status": "Read Android device status",
    "deny_sensitive_action": "Refuse sensitive device action",
}


class PlanError(ValueError):
    """Raised when a subgoal DAG cannot be executed."""


def registered_capabilities(tools: Any | None) -> set[str]:
    if tools is None:
        return set()
    if hasattr(tools, "list"):
        return {spec.name for spec in tools.list()}
    return set()


def make_subgoal(
    *,
    subgoal_id: str,
    capability: str | None,
    arguments: dict[str, Any] | None = None,
    intent: str = "tools",
    depends_on: list[str] | None = None,
    tools: Any | None = None,
    title: str | None = None,
    rationale: str | None = None,
    expected_result: str | None = None,
    status: str | None = None,
    requires_approval: bool | None = None,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    names = registered_capabilities(tools)
    capability_name = capability or ""
    registered = bool(capability_name) and capability_name in names
    risk = classify_tool(capability_name) if capability_name else "READ_ONLY"
    gated = server_requires_approval(capability_name, tools, arguments) if capability_name else False
    if requires_approval is False and gated:
        requires_approval = True
    elif gated:
        requires_approval = True
    else:
        requires_approval = bool(requires_approval) if requires_approval is not None else False
    if capability_name and not registered:
        status = "blocked"
        rationale = rationale or f"capability `{capability_name}` is not registered"
    elif capability_name and policy:
        from .operator import is_path_protected, is_tool_allowed
        allowed, reason = is_tool_allowed(capability_name, policy)
        if not allowed:
            status = "blocked"
            rationale = reason
        elif capability_name in {"write_file", "delete_file"} and arguments:
            protected, p_reason = is_path_protected(arguments.get("path"), policy)
            if protected:
                status = "blocked"
                rationale = p_reason
            else:
                status = status or "pending"
                rationale = rationale or f"Selected registered capability `{capability_name}` for this intent."
        else:
            status = status or "pending"
            rationale = rationale or f"Selected registered capability `{capability_name}` for this intent."
    else:
        status = status or "pending"
        rationale = rationale or (
            f"Selected registered capability `{capability_name}` for this intent."
            if capability_name
            else "No capability required."
        )
    return {
        "id": subgoal_id,
        "title": title or TITLES.get(capability_name) or (capability_name or "No-op"),
        "intent": intent,
        "capability": capability_name or None,
        "arguments": dict(arguments or {}),
        "depends_on": list(depends_on or []),
        "risk": risk,
        "requires_approval": requires_approval,
        "rationale": rationale,
        "expected_result": expected_result or EXPECTED_RESULTS.get(capability_name) or "observable tool output",
        "status": status,
    }


def subgoals_from_steps(
    steps: list[dict[str, Any]],
    tools: Any | None,
    *,
    intent: str = "tools",
    start: int = 1,
    chain: bool = True,
    depends_on: list[str] | None = None,
    policy: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    subgoals: list[dict[str, Any]] = []
    previous_id: str | None = None
    index = start
    for step in steps or []:
        subgoal_id = str(step.get("subgoal_id") or f"sg_{index}")
        if "depends_on" in step:
            deps = list(step.get("depends_on") or [])
        else:
            deps = list(depends_on or [])
            if chain and previous_id and not deps:
                deps = [previous_id]
        subgoals.append(
            make_subgoal(
                subgoal_id=subgoal_id,
                capability=step.get("name") or step.get("capability"),
                arguments=step.get("arguments") or {},
                intent=intent,
                depends_on=deps,
                tools=tools,
                title=step.get("title"),
                rationale=step.get("rationale"),
                expected_result=step.get("expected_result"),
                requires_approval=step.get("requires_approval"),
                policy=policy,
            )
        )
        previous_id = subgoal_id
        index += 1
    return subgoals


def topological_order(subgoals: list[dict[str, Any]]) -> list[str]:
    ids = [item["id"] for item in subgoals]
    index = {item: pos for pos, item in enumerate(ids)}
    indeg = {item: 0 for item in ids}
    children: dict[str, list[str]] = {item: [] for item in ids}
    for item in subgoals:
        for dep in item.get("depends_on") or []:
            if dep not in indeg:
                raise PlanError(f"unknown dependency `{dep}`")
            children[dep].append(item["id"])
            indeg[item["id"]] += 1
    ready = [item for item in ids if indeg[item] == 0]
    order: list[str] = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for child in children[node]:
            indeg[child] -= 1
            if indeg[child] == 0:
                ready.append(child)
                ready.sort(key=lambda value: index[value])
    if len(order) != len(ids):
        raise PlanError("cyclic subgoal dependencies")
    return order


def schema_complete(subgoal: dict[str, Any]) -> bool:
    return all(field in subgoal for field in SUBGOAL_FIELDS)
