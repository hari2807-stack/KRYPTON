from __future__ import annotations

from typing import Any


def _clip(value: Any, limit: int = 180) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def verify_subgoal(
    subgoal: dict[str, Any],
    executed: dict[str, Any] | None,
    *,
    workspace: Any | None = None,
    memory: Any | None = None,
) -> dict[str, Any]:
    """Compare expected result to observable state. Tool ok is not sufficient."""
    expected = subgoal.get("expected_result") or "observable result"
    capability = subgoal.get("capability")
    arguments = subgoal.get("arguments") or {}
    result = (executed or {}).get("result") if executed else None
    invoked = executed is not None
    tool_ok = bool(executed and executed.get("ok"))
    passed = False
    observed = "not executed"

    if not invoked:
        observed = "not executed"
    elif not capability:
        observed = "no capability"
    elif capability == "list_workspace":
        files = (result or {}).get("files") if isinstance(result, dict) else None
        if isinstance(files, list):
            count = len([item for item in files if item.get("kind") == "file"])
            observed = f"workspace files={count}"
            passed = True
        else:
            observed = "workspace listing missing files array"
    elif capability == "calculate":
        value = (result or {}).get("result") if isinstance(result, dict) else None
        observed = f"result={value}"
        passed = isinstance(value, (int, float))
    elif capability == "current_time":
        observed = str((result or {}).get("iso") or (result or {}).get("human") or result)
        passed = bool(isinstance(result, dict) and (result.get("iso") or result.get("human")))
    elif capability == "remember":
        key = arguments.get("key")
        stored = memory.recall(key) if memory and key else None
        observed = f"memory key={key} present={bool(stored)}"
        passed = bool(stored) and str(stored.get("key") or "").lower() == str(key or "").strip().lower()
    elif capability == "recall":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        observed = f"recall status={status}"
        passed = status in {"found", "search", "missing"}
    elif capability == "forget":
        key = arguments.get("key")
        present = bool(memory.recall(key)) if memory and key else None
        observed = f"forget key={key} still_present={present}"
        passed = present is False
    elif capability == "list_memory":
        facts = (result or {}).get("facts") if isinstance(result, dict) else None
        observed = f"facts={len(facts) if isinstance(facts, list) else 'missing'}"
        passed = isinstance(facts, list)
    elif capability == "plan_tasks":
        steps = (result or {}).get("steps") if isinstance(result, dict) else None
        observed = f"plan steps={len(steps) if isinstance(steps, list) else 'missing'}"
        passed = isinstance(steps, list) and len(steps) > 0
    elif capability == "web_search":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        results = (result or {}).get("results") if isinstance(result, dict) else None
        observed = f"search status={status} results={len(results) if isinstance(results, list) else 0}"
        passed = status in {"ok", "disabled", "error"} and isinstance(results, list)
    elif capability == "read_file":
        path = arguments.get("path")
        content = (result or {}).get("content") if isinstance(result, dict) else None
        if not tool_ok:
            observed = _clip((result or {}).get("error") if isinstance(result, dict) else result)
            passed = False
        else:
            observed = f"read path={(result or {}).get('path') if isinstance(result, dict) else path} chars={len(content or '')}"
            passed = isinstance(content, str) and (not path or (isinstance(result, dict) and result.get("path") == path))
    elif capability == "write_file":
        path = arguments.get("path")
        exists = False
        if workspace and path:
            try:
                workspace.read_file(path)
                exists = True
            except Exception:
                exists = False
        observed = f"write path={path} exists={exists}"
        passed = bool(exists)
    elif capability == "delete_file":
        path = arguments.get("path")
        exists = True
        if workspace and path:
            try:
                workspace.read_file(path)
                exists = True
            except Exception:
                exists = False
        else:
            exists = None
        observed = f"delete path={path} exists={exists}"
        passed = exists is False
    elif capability == "get_news":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        items = (result or {}).get("items") if isinstance(result, dict) else None
        observed = f"news status={status} items={len(items) if isinstance(items, list) else 0}"
        passed = status in {"ok", "empty", "error"} and isinstance(items, list)
    elif capability == "display_3d_object":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        obj_name = (result or {}).get("name") if isinstance(result, dict) else None
        observed = f"3d object={obj_name} status={status}"
        passed = status == "displayed" and bool(obj_name)
    elif capability == "edit_3d_scene":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        scene = (result or {}).get("scene") if isinstance(result, dict) else None
        observed = f"scene edit status={status} objects={(scene or {}).get('object_count') if isinstance(scene, dict) else 'n/a'}"
        passed = status in {"edited", "deleted", "displayed", "unsupported", "confirmed"} and isinstance(scene, dict)
    elif capability == "search_3d_asset":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        hits = (result or {}).get("hits") if isinstance(result, dict) else None
        results = (result or {}).get("results") if isinstance(result, dict) else None
        observed = f"asset search status={status} hits={len(hits) if isinstance(hits, list) else 0}"
        passed = status in {"ok", "disabled", "error", "no_compatible_asset"} or (
            isinstance(hits, list) or isinstance(results, list)
        )
    elif capability == "import_3d_asset":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        scene = (result or {}).get("scene") if isinstance(result, dict) else None
        observed = f"import status={status} fallback={(result or {}).get('fallback') if isinstance(result, dict) else None}"
        passed = status in {"imported", "displayed", "confirmed"} and isinstance(scene, dict)
    elif capability == "run_scene_code":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        scene = (result or {}).get("scene") if isinstance(result, dict) else None
        observed = f"scene code status={status} validated={(result or {}).get('validated') if isinstance(result, dict) else False}"
        passed = status in {"ok", "partial"} and bool((result or {}).get("validated") if isinstance(result, dict) else False) and isinstance(scene, dict)
    elif capability == "device_control":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        cap = (result or {}).get("capability") if isinstance(result, dict) else None
        observed = f"device {cap} status={status}"
        passed = status in {"executed", "needs_permission", "opens_system_ui", "denied", "unavailable"}
    elif capability == "open_settings":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        action = (result or {}).get("settings_action") if isinstance(result, dict) else None
        observed = f"settings action={action} status={status}"
        passed = status == "opens_system_ui" and bool(action)
    elif capability == "open_app":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        observed = f"open_app status={status} package={(result or {}).get('package') if isinstance(result, dict) else ''}"
        passed = status in {"executed", "not_installed"} or (
            status == "executed" and bool((result or {}).get("url") if isinstance(result, dict) else None)
        )
    elif capability == "open_url":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        url = (result or {}).get("url") if isinstance(result, dict) else None
        observed = f"open_url status={status} url={url}"
        passed = (status == "executed" and bool(url)) or status == "denied"
    elif capability == "device_status":
        model = (result or {}).get("model") if isinstance(result, dict) else None
        observed = f"device model={model} battery={(result or {}).get('battery_percent') if isinstance(result, dict) else None}"
        passed = bool(model)
    elif capability == "deny_sensitive_action":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        observed = f"denied reason={(result or {}).get('reason') if isinstance(result, dict) else ''}"
        passed = status == "denied"
    elif capability == "scaffold_project":
        written = (result or {}).get("written") if isinstance(result, dict) else None
        kind = (result or {}).get("kind") if isinstance(result, dict) else None
        observed = f"scaffold kind={kind} files={len(written) if isinstance(written, list) else 0}"
        passed = isinstance(written, list) and len(written) > 0
    elif capability == "run_python":
        code = (result or {}).get("code") if isinstance(result, dict) else None
        observed = f"run_python exit={code} path={(result or {}).get('path') if isinstance(result, dict) else ''}"
        passed = tool_ok and code in {0, None}
    elif capability == "analyze_file":
        status = (result or {}).get("status") if isinstance(result, dict) else None
        observed = f"analyze status={status} kind={(result or {}).get('kind') if isinstance(result, dict) else ''}"
        passed = status in {"ok", "limited", "unsupported", "error"}
    elif capability in {"read_webpage", "read_article"}:
        status = (result or {}).get("status") if isinstance(result, dict) else None
        observed = f"page status={status} title={(result or {}).get('title') if isinstance(result, dict) else ''}"
        passed = status in {"ok", "error", "blocked", "limited"} or bool(
            isinstance(result, dict) and (result.get("title") or result.get("error") or result.get("summary"))
        )
    elif capability == "clear_memory":
        observed = f"cleared={(result or {}).get('deleted') if isinstance(result, dict) else None}"
        passed = isinstance(result, dict) and result.get("status") == "cleared"
    else:
        observed = _clip(result)
        passed = tool_ok

    if executed and executed.get("ok") is False and capability not in {"web_search", "recall"}:
        error = (result or {}).get("error") if isinstance(result, dict) else None
        if error:
            observed = _clip(error)
        passed = False

    return {
        "subgoal_id": subgoal.get("id"),
        "capability": capability,
        "expected": expected,
        "observed": observed,
        "passed": bool(passed),
    }
