"""Framework-free HTTP API used by FastAPI (desktop) and the in-process Android host.

This module must import only the KRYPTON agent stack plus stdlib/httpx so the
APK can run without FastAPI or pydantic native wheels.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

from . import __version__
from .agent import AgentContext, KryptonAgent
from .agent.dispatch import classify_modality
from .agent.events import redact
from .agent.api_config import (
    CLOUD_CONNECTED,
    CLOUD_FAILED,
    CLOUD_LOCAL_MODE,
    CLOUD_MODEL_ERROR,
    CLOUD_NOT_CONFIGURED,
    CLOUD_RATE_LIMITED,
    INVALID_BASE_URL,
    cloud_ai_state,
    friendly_provider_message,
    infer_provider,
    sanitize_llm_base_url,
    state_for_error_kind,
    state_label,
    validate_llm_base_url,
)
from .agent.llm import LLMClient
from .agent.operator import DEFAULT_POLICY, OPERATOR_STATES, merge_policy
from .agent.providers import local_inference_status
from .agent.resilience import SUBSYSTEMS
from .agent.runs import ACTIVE_STATUSES
from .agent.suggestions import build_suggestions
from .config import Settings, load_settings
from .news import fetch_research
from .agent.routing import file_kind, is_internal_path, looks_like_prompt_path
from .workspace import WorkspaceError


def frontend_dir() -> Path:
    raw = os.environ.get("KRYPTON_FRONTEND_DIR", "").strip()
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parent.parent / "frontend"


def job_dispatch_message(title: str, notes: str = "") -> str:
    """Build the operator message for a user-started job. Does not execute it."""
    text = (title or "").strip()
    extra = (notes or "").strip()
    if extra and "not executed autonomously" not in extra.lower() and "recorded only" not in extra.lower():
        text = f"{text}\n{extra}".strip()
    lowered = text.lower()
    for prefix in ("remind me to ", "remind me "):
        if lowered.startswith(prefix):
            text = text[len(prefix) :].strip()
            break
    return text or "continue recorded job"


class ApiError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class KryptonApi:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self.ctx = AgentContext(self.settings)
        self.agent = KryptonAgent(self.ctx)
        self.embedded = os.environ.get("KRYPTON_EMBEDDED", "").strip().lower() in {"1", "true", "yes"}
        self._news_seen = self.ctx.news_seen

    def _remembered_cloud_state(self) -> str | None:
        try:
            return str(self.ctx.settings_file.load().get("cloud_last_state") or "") or None
        except Exception:
            return None

    def _cloud_state(self, **kwargs: Any) -> str:
        return cloud_ai_state(self.settings, last_state=self._remembered_cloud_state(), **kwargs)

    def android_health_flags(self) -> dict[str, Any]:
        controller = getattr(self.ctx, "android", None)
        return {
            "android_control": True,
            "android_bound": bool(getattr(controller, "android_bound", False)),
            "android_runtime": getattr(controller, "runtime", "simulator") if controller is not None else "unavailable",
            "apk_foundation": True,
            "embedded_runtime": self.embedded,
        }

    def _display_model(self) -> str:
        settings = self.settings
        if not settings.llm_configured:
            return "krypton-local-reasoner"
        from .agent.gemini import canonicalize_gemini_model, is_gemini_settings

        if is_gemini_settings(settings):
            return canonicalize_gemini_model(settings.llm_model)
        return settings.llm_model or "krypton-local-reasoner"

    def health(self) -> dict[str, Any]:
        settings = self.settings
        ctx = self.ctx
        return {
            "status": "ok",
            "version": __version__,
            "llm_configured": settings.llm_configured,
            "cloud_state": self._cloud_state(),
            "cloud_state_label": state_label(self._cloud_state()),
            "model": self._display_model(),
            "search_enabled": settings.search_enabled,
            "tools": [tool.name for tool in ctx.tools.list()],
            "streaming": "sse",
            "run_states": ["queued", "running", "cancelling", "cancelled", "completed", "failed"],
            "operator_states": OPERATOR_STATES,
            "jobs": True,
            "policy": True,
            "policy_audit": True,
            "rate_limiting": True,
            "checkpoints": True,
            "tool_health": True,
            "diagnostics": True,
            "multimodal_dispatch": True,
            "operational_resilience": True,
            **self.android_health_flags(),
            "local_inference": False,
            "local_first": True,
            "creator_workspace": True,
            "jarvis_pipeline": True,
            "modules": [
                "command",
                "chat",
                "workspace",
                "code",
                "signal",
                "pulse",
                "memory",
                "plans",
                "systems",
                "settings",
            ],
        }

    def public_config(self) -> dict[str, Any]:
        settings = self.settings
        return {
            "name": "KRYPTON",
            "version": __version__,
            "mode": "llm" if settings.llm_configured else "local",
            "model": self._display_model(),
            "search_enabled": settings.search_enabled,
            **self.android_health_flags(),
            "local_inference": local_inference_status(settings),
            "creator_workspace": True,
        }

    def system_status(self) -> dict[str, Any]:
        ctx = self.ctx
        settings = self.settings
        facts = ctx.memory.search_facts("", limit=100)
        sessions = ctx.memory.list_sessions()
        tasks = ctx.memory.list_tasks()
        files = ctx.workspace.list_tree()
        activity = ctx.memory.list_activity(limit=8)
        open_tasks = [item for item in tasks if item["status"] == "open"]
        return {
            "version": __version__,
            "mode": "llm" if settings.llm_configured else "local",
            "model": self._display_model(),
            "search_enabled": settings.search_enabled,
            "current_session": sessions[0] if sessions else None,
            "active_task": open_tasks[0] if open_tasks else None,
            "recent_activity": activity,
            "counts": {
                "facts": len(facts),
                "sessions": len(sessions),
                "tasks": len(tasks),
                "open_tasks": len(open_tasks),
                "files": len([item for item in files if item["kind"] == "file"]),
                "tools": len(ctx.tools.list()),
                "policy_audit": len(getattr(ctx, "policy_audit", [])),
            },
            "tools": [tool.name for tool in ctx.tools.list()],
            "operator": ctx.memory.operator_presence(),
            "policy": getattr(ctx, "policy", DEFAULT_POLICY),
            "pending_approvals": ctx.memory.list_pending_approvals(limit=8),
            "jobs": ctx.memory.list_jobs(limit=8),
            "scene": ctx.scene.digest() if getattr(ctx, "scene", None) is not None else {},
            "ai_mode": "cloud" if settings.llm_configured else "local",
        }

    def get_policy(self) -> dict[str, Any]:
        return {"policy": getattr(self.ctx, "policy", DEFAULT_POLICY)}

    def get_policy_audit(self, limit: int = 50) -> dict[str, Any]:
        audit = getattr(self.ctx, "policy_audit", [])
        return {"audit": list(reversed(audit[-max(1, min(limit, 200)) :]))}

    def update_policy(self, patch: dict[str, Any] | None) -> dict[str, Any]:
        ctx = self.ctx
        ctx.policy = merge_policy(getattr(ctx, "policy", DEFAULT_POLICY), patch or {})
        if hasattr(ctx, "record_policy_audit"):
            ctx.record_policy_audit("policy_updated", {"patch": patch or {}, "policy": ctx.policy})
        ctx.memory.log_activity("policy", "Updated operator policy", str(ctx.policy)[:200], ok=True)
        return {"policy": ctx.policy}

    def list_tools(self) -> dict[str, Any]:
        return {
            "tools": [
                {"name": tool.name, "description": tool.description, "parameters": tool.parameters}
                for tool in self.ctx.tools.list()
            ]
        }

    def tools_health(self, name: str | None = None) -> dict[str, Any]:
        try:
            return {"tools": self.ctx.tools.get_health(name=name)}
        except Exception as exc:
            raise ApiError(404, str(exc)) from exc

    def reset_tool_circuit(self, name: str) -> dict[str, Any]:
        try:
            metric = self.ctx.tools.reset_health(name)
            self.ctx.resilience.sync_from_tools(self.ctx.tools)
            self.ctx.memory.log_activity("tool", f"Reset circuit breaker for {name}", ok=True)
            return {"status": "ok", "tool": metric}
        except Exception as exc:
            raise ApiError(404, str(exc)) from exc

    def list_sessions(self) -> dict[str, Any]:
        return {"sessions": self.ctx.memory.list_sessions()}

    def create_session(self, title: str | None = None) -> dict[str, Any]:
        return {"session": self.ctx.memory.create_session(title or "New session")}

    def session_messages(self, session_id: str) -> dict[str, Any]:
        session = self.ctx.memory.get_session(session_id)
        if not session:
            raise ApiError(404, "Session not found")
        return {"session": session, "messages": self.ctx.memory.get_messages(session_id)}

    def delete_session(self, session_id: str) -> dict[str, Any]:
        deleted = self.ctx.memory.delete_session(session_id)
        if not deleted:
            raise ApiError(404, "Session not found")
        return {"deleted": session_id}

    def list_memory(self, q: str = "", session_id: str | None = None, scope: str | None = None, category: str | None = None) -> dict[str, Any]:
        ctx = self.ctx
        layers = ctx.memory.memory_layers(session_id=session_id, workspace_files=ctx.workspace.list_tree())
        facts = ctx.memory.search_facts(q, scope=scope, category=category, limit=100)
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_retrieved", {"query": q, "scope": scope, "category": category, "count": len(facts)}, session_id=session_id)
        return {"facts": facts, "layers": layers}

    def get_memory_audit(self, limit: int = 50) -> dict[str, Any]:
        audit = getattr(self.ctx, "memory_audit", [])
        return {"audit": list(reversed(audit[-max(1, min(limit, 200)) :]))}

    def get_memory(self, key: str) -> dict[str, Any]:
        fact = self.ctx.memory.recall(key)
        if not fact:
            raise ApiError(404, "Fact not found")
        if hasattr(self.ctx, "record_memory_audit"):
            self.ctx.record_memory_audit("memory_retrieved", {"key": key, "found": True})
        return {"fact": fact}

    def add_memory(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            fact = self.ctx.memory.remember(
                key=body["key"],
                value=body["value"],
                category=body.get("category", "general"),
                source=body.get("source", "user"),
                importance=float(body.get("importance", 0.5)),
                confidence=float(body.get("confidence", 1.0)),
                scope=body.get("scope", "user"),
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        if hasattr(self.ctx, "record_memory_audit"):
            self.ctx.record_memory_audit("memory_created", {"key": fact["key"], "category": fact.get("category"), "scope": fact.get("scope")})
        self.ctx.memory.log_activity("memory", f"Stored {fact['key']}", f"scope={fact.get('scope', 'user')}", ok=True)
        return {"fact": fact}

    def update_memory(self, key: str, body: dict[str, Any]) -> dict[str, Any]:
        existing = self.ctx.memory.recall(key)
        if not existing:
            raise ApiError(404, "Fact not found")
        val = body["value"] if body.get("value") is not None else existing.get("value", "")
        cat = body["category"] if body.get("category") is not None else existing.get("category", "general")
        src = body["source"] if body.get("source") is not None else existing.get("source", "user")
        imp = body["importance"] if body.get("importance") is not None else existing.get("importance", 0.5)
        conf = body["confidence"] if body.get("confidence") is not None else existing.get("confidence", 1.0)
        sc = body["scope"] if body.get("scope") is not None else existing.get("scope", "user")
        try:
            updated = self.ctx.memory.remember(key=key, value=val, category=cat, source=src, importance=imp, confidence=conf, scope=sc)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        if hasattr(self.ctx, "record_memory_audit"):
            self.ctx.record_memory_audit("memory_updated", {"key": key, "category": cat, "scope": sc})
        self.ctx.memory.log_activity("memory", f"Updated {key}", f"scope={sc}", ok=True)
        return {"fact": updated}

    def delete_memory(self, key: str) -> dict[str, Any]:
        deleted = self.ctx.memory.delete_fact(key)
        if not deleted:
            raise ApiError(404, "Fact not found")
        if hasattr(self.ctx, "record_memory_audit"):
            self.ctx.record_memory_audit("memory_deleted", {"key": key, "deleted": True})
        self.ctx.memory.log_activity("memory", f"Deleted {key}", ok=True)
        return {"deleted": key}

    def operator(self) -> dict[str, Any]:
        ctx = self.ctx
        presence = ctx.memory.operator_presence()
        suggestions = build_suggestions(ctx)
        presence["suggestions_count"] = len(suggestions.get("items") or [])
        execution_id = presence.get("execution_id")
        if execution_id:
            execution = ctx.memory.get_execution(execution_id)
            operator = (execution or {}).get("operator") or {}
            presence["plan"] = operator.get("planned_steps") or (execution or {}).get("plan") or []
            presence["subgoals"] = [
                {
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "intent": item.get("intent"),
                    "capability": item.get("capability"),
                    "arguments": redact(
                        {key: ("[omitted]" if key == "content" else value) for key, value in (item.get("arguments") or {}).items()}
                    ),
                    "risk": item.get("risk"),
                    "status": item.get("status"),
                    "depends_on": item.get("depends_on") or [],
                    "requires_approval": item.get("requires_approval"),
                    "rationale": item.get("rationale"),
                    "expected_result": item.get("expected_result"),
                }
                for item in (operator.get("subgoals") or [])
            ]
            presence["verification"] = operator.get("verification")
            presence["context_digest"] = operator.get("context_digest")
            presence["capabilities"] = operator.get("capabilities") or [tool.name for tool in ctx.tools.list()]
            presence["policy"] = operator.get("policy") or getattr(ctx, "policy", DEFAULT_POLICY)
        else:
            presence["capabilities"] = [tool.name for tool in ctx.tools.list()]
            presence["policy"] = getattr(ctx, "policy", DEFAULT_POLICY)
        return presence

    def suggestions(self) -> dict[str, Any]:
        return build_suggestions(self.ctx)

    def approval_queue(self) -> dict[str, Any]:
        return {"approvals": self.ctx.memory.list_pending_approvals()}

    def list_jobs(self, limit: int = 40) -> dict[str, Any]:
        return {"jobs": self.ctx.memory.list_jobs(limit=max(1, min(limit, 200)))}

    def create_job(self, body: dict[str, Any]) -> dict[str, Any]:
        job = self.ctx.memory.save_job(
            {
                "kind": body.get("kind") or "remind",
                "title": body.get("title") or "",
                "notes": body.get("notes") or "",
                "session_id": body.get("session_id"),
                "execution_id": body.get("execution_id"),
                "status": "recorded",
            }
        )
        self.ctx.memory.log_activity("job", f"Recorded {job['kind']}", job["title"], ok=True)
        return {"job": job}

    def patch_job(self, job_id: str, body: dict[str, Any]) -> dict[str, Any]:
        existing = self.ctx.memory.get_job(job_id)
        if not existing:
            raise ApiError(404, "Job not found")
        if body.get("status") is not None:
            existing["status"] = body["status"]
        if body.get("notes") is not None:
            existing["notes"] = body["notes"]
        if body.get("execution_id") is not None:
            existing["execution_id"] = body["execution_id"]
            if existing["status"] == "recorded":
                existing["status"] = "linked"
        job = self.ctx.memory.save_job(existing)
        return {"job": job}

    def start_job(self, job_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        existing = self.ctx.memory.get_job(job_id)
        if not existing:
            raise ApiError(404, "Job not found")
        if existing.get("status") == "cancelled":
            raise ApiError(409, "Job is cancelled")
        linked_id = existing.get("execution_id")
        if existing.get("status") == "linked" and linked_id:
            current = self.ctx.memory.get_execution(linked_id)
            if current and current.get("status") in ACTIVE_STATUSES:
                raise ApiError(409, "Job already has an active execution")
        body = body or {}
        session_id = body.get("session_id") or existing.get("session_id")
        message = job_dispatch_message(existing.get("title") or "", existing.get("notes") or "")
        result = self.agent.dispatcher.dispatch(message, source="job", session_id=session_id, modality="job")
        new_execution = result.get("execution") or {}
        existing["execution_id"] = new_execution.get("id")
        existing["status"] = "linked"
        existing["session_id"] = (result.get("session") or {}).get("id") or existing.get("session_id")
        job = self.ctx.memory.save_job(existing)
        self.ctx.memory.log_activity("job", f"Started {job['kind']}", job["title"], ok=True)
        return {"job": job, **{k: v for k, v in result.items() if k != "job"}}

    def list_tasks(self) -> dict[str, Any]:
        return {"tasks": self.ctx.memory.list_tasks()}

    def create_task(self, body: dict[str, Any]) -> dict[str, Any]:
        task = self.ctx.memory.add_task(body.get("title") or "", body.get("notes") or "", priority=body.get("priority") or "normal")
        self.ctx.memory.log_activity("task", f"Created {task['title']}", task["priority"], ok=True)
        return {"task": task}

    def patch_task(self, task_id: str, body: dict[str, Any]) -> dict[str, Any]:
        task = self.ctx.memory.update_task(task_id, status=body.get("status"), notes=body.get("notes"), priority=body.get("priority"))
        if not task:
            raise ApiError(404, "Task not found")
        self.ctx.memory.log_activity("task", f"Updated {task['title']}", task["status"], ok=True)
        return {"task": task}

    def remove_task(self, task_id: str) -> dict[str, Any]:
        if not self.ctx.memory.delete_task(task_id):
            raise ApiError(404, "Task not found")
        return {"deleted": task_id}

    def list_activity(self) -> dict[str, Any]:
        return {"activity": self.ctx.memory.list_activity()}

    def workspace_files(self) -> dict[str, Any]:
        files = self.ctx.workspace.list_tree()
        for item in files:
            path = str(item.get("path") or "")
            item["internal"] = is_internal_path(path)
            item["category"] = file_kind(path) if item.get("kind") == "file" else "dir"
        return {"root": str(self.ctx.workspace.root), "files": files}

    def workspace_read(self, path: str) -> dict[str, Any]:
        try:
            kind = file_kind(path)
            if kind in {"image", "pdf"}:
                import base64

                blob = self.ctx.workspace.read_bytes(path)
                return {
                    "path": path,
                    "kind": kind,
                    "encoding": "base64",
                    "content_base64": base64.b64encode(blob["bytes"]).decode("ascii"),
                    "size": blob["size"],
                    "content": "",
                }
            data = self.ctx.workspace.read_file(path)
            data["kind"] = kind
            return data
        except WorkspaceError as exc:
            raise ApiError(400, str(exc)) from exc

    def workspace_write(self, path: str, content: str = "") -> dict[str, Any]:
        try:
            if looks_like_prompt_path(path):
                raise WorkspaceError("Use a real filename such as calculator.py, not the chat prompt.")
            written = self.ctx.workspace.write_file(path, content)
            self.ctx.memory.log_activity("workspace", f"Wrote {path}", ok=True)
            return written
        except WorkspaceError as exc:
            raise ApiError(400, str(exc)) from exc

    def workspace_mkdir(self, path: str) -> dict[str, Any]:
        try:
            created = self.ctx.workspace.mkdir(path)
            self.ctx.memory.log_activity("workspace", f"Created folder {path}", ok=True)
            return created
        except WorkspaceError as exc:
            raise ApiError(400, str(exc)) from exc

    def workspace_delete(self, path: str) -> dict[str, Any]:
        try:
            deleted = self.ctx.workspace.delete_path(path)
            self.ctx.memory.log_activity("workspace", f"Deleted {path}", ok=True)
            return deleted
        except WorkspaceError as exc:
            raise ApiError(400, str(exc)) from exc

    def workspace_terminal(self, command: str, timeout: float | None = None) -> dict[str, Any]:
        try:
            result = self.ctx.workspace.run(command, timeout=float(timeout) if timeout is not None else 8.0)
            self.ctx.memory.log_activity("terminal", command, result.get("stderr") or result.get("stdout") or "", ok=result["code"] == 0)
            return result
        except WorkspaceError as exc:
            raise ApiError(400, str(exc)) from exc

    def news(self, q: str = "top stories", refresh: bool = False) -> dict[str, Any]:
        from .news import article_identity, fetch_research

        query = (q or "").strip() or "top stories"
        seen = getattr(self.ctx, "news_seen", None)
        if seen is None:
            from collections import deque

            seen = deque(maxlen=48)
            self.ctx.news_seen = seen
        self._news_seen = seen
        exclude = list(seen) if refresh else None
        data = fetch_research(query, timeout=self.settings.request_timeout_seconds, exclude_seen=exclude)
        if data.get("errors"):
            self.ctx.resilience.record_failure("news", "; ".join(str(item) for item in data["errors"][:3]))
        elif data.get("items"):
            self.ctx.resilience.record_success("news")
            for item in data["items"]:
                key = article_identity(item)
                if key:
                    seen.append(key)
        self.ctx.telemetry.record("news_fetch", query=query, status=data.get("status"), count=len(data.get("items") or []), refresh=bool(refresh))
        if not data.get("items") and data.get("errors"):
            data["status"] = data.get("status") if data.get("status") not in {"ok", ""} else "unavailable"
            data["message"] = data.get("message") or "Live news unavailable. Trusted feeds could not be reached."
        if data.get("status") == "unavailable":
            data["message"] = data.get("message") or "Live news unavailable."
        return data

    def get_settings(self) -> dict[str, Any]:
        settings = self.settings
        saved = self.ctx.settings_file.load()
        key = settings.llm_api_key.strip()
        cleaned_url, _err = validate_llm_base_url(settings.llm_base_url)
        display_url = cleaned_url or sanitize_llm_base_url(settings.llm_base_url) or settings.llm_base_url
        from .agent.gemini import is_gemini_settings, normalize_gemini_base

        if is_gemini_settings(settings) and display_url:
            display_url = normalize_gemini_base(display_url)
        state = self._cloud_state()
        return {
            "version": __version__,
            "llm_configured": settings.llm_configured,
            "cloud_state": state,
            "cloud_state_label": state_label(state),
            "llm_api_key_set": bool(key),
            "llm_api_key_preview": ("••••" + key[-4:]) if len(key) >= 4 else ("set" if key else ""),
            "llm_base_url": display_url,
            "llm_model": settings.llm_model,
            "search_enabled": settings.search_enabled,
            "appearance": saved.get("appearance", "command-dark"),
            "reduce_motion": bool(saved.get("reduce_motion", False)),
            "reveal_tool_details": bool(saved.get("reveal_tool_details", False)),
            "local_only": bool(saved.get("local_only", True)),
            "llm_provider": saved.get("llm_provider") or settings.llm_provider,
            "llm_temperature": float(saved.get("llm_temperature", getattr(settings, "llm_temperature", 0.6))),
            "cloud_ai_enabled": bool(saved.get("cloud_ai_enabled", getattr(settings, "cloud_ai_enabled", True))),
            "developer_mode": bool(saved.get("developer_mode", False)),
            "voice_language": saved.get("voice_language", "auto"),
            "hand_tracking": bool(saved.get("hand_tracking", False)),
            "web_access": bool(saved.get("web_access", settings.search_enabled)),
            "provider": (
                "gemini"
                if "generativelanguage.googleapis.com" in str(settings.llm_base_url)
                or str(settings.llm_provider).lower() in {"gemini", "google", "google-gemini"}
                else ("openai-compatible" if settings.llm_configured else "krypton-local-reasoner")
            ),
            "local_inference": local_inference_status(settings),
            **self.android_health_flags(),
        }

    def _apply_llm_endpoint(self, *, provider: str | None, base_url: str | None, model: str | None, api_key: str | None = None) -> None:
        settings = self.settings
        if api_key is not None:
            settings.llm_api_key = str(api_key).strip()
        if base_url is not None:
            cleaned, error = validate_llm_base_url(base_url)
            if error:
                raise ApiError(400, error)
            if cleaned:
                settings.llm_base_url = cleaned
        else:
            cleaned = sanitize_llm_base_url(settings.llm_base_url)
            if cleaned:
                settings.llm_base_url = cleaned
        if model is not None and str(model).strip():
            settings.llm_model = str(model).strip()
        inferred = infer_provider(provider if provider is not None else settings.llm_provider, settings.llm_base_url, settings.llm_model)
        settings.llm_provider = inferred
        from .agent.gemini import is_gemini_settings, normalize_gemini_settings

        if is_gemini_settings(settings):
            normalize_gemini_settings(settings)

    def update_settings(self, body: dict[str, Any]) -> dict[str, Any]:
        settings = self.settings
        saved = self.ctx.settings_file.load()
        if body.get("llm_api_key") is not None:
            key = str(body["llm_api_key"]).strip()
            settings.llm_api_key = key
            if key:
                saved["llm_api_key"] = key
            else:
                saved.pop("llm_api_key", None)
        self._apply_llm_endpoint(
            provider=body.get("llm_provider"),
            base_url=body.get("llm_base_url"),
            model=body.get("llm_model"),
        )
        saved["llm_base_url"] = settings.llm_base_url
        saved["llm_model"] = settings.llm_model
        saved["llm_provider"] = settings.llm_provider
        if body.get("search_enabled") is not None:
            settings.search_enabled = bool(body["search_enabled"])
            saved["search_enabled"] = settings.search_enabled
        if body.get("appearance") is not None:
            saved["appearance"] = body["appearance"]
        if body.get("reduce_motion") is not None:
            saved["reduce_motion"] = body["reduce_motion"]
        if body.get("reveal_tool_details") is not None:
            saved["reveal_tool_details"] = body["reveal_tool_details"]
        if body.get("local_only") is not None:
            saved["local_only"] = body["local_only"]
        if body.get("llm_temperature") is not None:
            try:
                settings.llm_temperature = float(body["llm_temperature"])
                saved["llm_temperature"] = settings.llm_temperature
            except (TypeError, ValueError):
                pass
        if body.get("cloud_ai_enabled") is not None:
            settings.cloud_ai_enabled = bool(body["cloud_ai_enabled"])
            saved["cloud_ai_enabled"] = settings.cloud_ai_enabled
        if body.get("developer_mode") is not None:
            saved["developer_mode"] = bool(body["developer_mode"])
        if body.get("voice_language") is not None:
            saved["voice_language"] = str(body["voice_language"])
        if body.get("hand_tracking") is not None:
            saved["hand_tracking"] = bool(body["hand_tracking"])
        if body.get("web_access") is not None:
            saved["web_access"] = bool(body["web_access"])
            settings.search_enabled = bool(body["web_access"]) if body.get("search_enabled") is None else settings.search_enabled
        from .agent.gemini import is_gemini_settings, normalize_gemini_settings

        if is_gemini_settings(settings):
            normalize_gemini_settings(settings)
            saved["llm_provider"] = settings.llm_provider
            saved["llm_base_url"] = settings.llm_base_url
            saved["llm_model"] = settings.llm_model
        self.ctx.settings_file.save(saved)
        self.agent.llm = LLMClient(settings)
        self.ctx.memory.log_activity("settings", "Updated model configuration", ok=True)
        return self.get_settings()

    def test_provider(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        settings = self.settings
        body = body or {}
        if str(body.get("skip") or "").lower() in {"1", "true", "local"} or str(body.get("llm_provider") or "").strip() == "local-reasoner":
            settings.cloud_ai_enabled = False
            settings.llm_provider = "local-reasoner"
            saved = self.ctx.settings_file.load()
            saved["cloud_ai_enabled"] = False
            saved["llm_provider"] = "local-reasoner"
            saved["local_only"] = True
            saved["cloud_last_state"] = CLOUD_LOCAL_MODE
            self.ctx.settings_file.save(saved)
            self.agent.llm = LLMClient(settings)
            return {
                "ok": True,
                "mode": "local",
                "state": CLOUD_LOCAL_MODE,
                "message": "Using local KRYPTON. You can add a cloud API later in Settings.",
            }
        applied = False
        if body.get("llm_api_key"):
            applied = True
        if body.get("llm_base_url"):
            applied = True
        if body.get("llm_model"):
            applied = True
        if body.get("llm_provider"):
            applied = True
        if applied:
            try:
                self._apply_llm_endpoint(
                    provider=body.get("llm_provider"),
                    base_url=body.get("llm_base_url"),
                    model=body.get("llm_model"),
                    api_key=body.get("llm_api_key"),
                )
            except ApiError as exc:
                message = str(exc.detail or INVALID_BASE_URL)
                return {
                    "ok": False,
                    "cloud": False,
                    "mode": "error",
                    "state": CLOUD_MODEL_ERROR,
                    "kind": "invalid_url",
                    "message": message,
                    "status": message,
                    "detail": "",
                    "provider": settings.llm_provider,
                    "model": settings.llm_model,
                    "base_url": settings.llm_base_url,
                    "latency_ms": 0,
                }
            settings.cloud_ai_enabled = True
            if settings.llm_provider == "local-reasoner":
                settings.llm_provider = "auto"
        from .agent.gemini import is_gemini_settings, normalize_gemini_settings, strip_model_prefix
        from .agent.providers import infer_llm_error_kind

        requested_model = settings.llm_model
        if is_gemini_settings(settings):
            normalize_gemini_settings(settings)
        if applied or is_gemini_settings(settings):
            self.agent.llm = LLMClient(settings)
        if not settings.llm_configured:
            return {
                "ok": False,
                "mode": "local",
                "state": CLOUD_NOT_CONFIGURED,
                "message": "Cloud AI is not configured. Enter your provider, API key and model to activate it.",
            }
        try:
            result = self.agent.llm.chat(
                [{"role": "user", "content": "Reply with the single word pong."}],
                [],
            )
            sample = redact((result.get("content") or "").strip()[:120])
            tools_ok = False
            stream_ok = bool(result.get("streamed"))
            try:
                streamed = self.agent.llm.chat_stream(
                    [{"role": "user", "content": "Reply with the single word pong."}],
                    [],
                    on_delta=None,
                )
                stream_ok = True
                if streamed.get("content"):
                    sample = redact((streamed.get("content") or "").strip()[:120])
            except Exception:
                stream_ok = False
            try:
                probed = self.agent.llm.chat(
                    [{"role": "user", "content": "Call no tools. Reply pong."}],
                    self.ctx.tools.schemas()[:1],
                )
                tools_ok = True
                if probed.get("tool_calls"):
                    tools_ok = True
            except Exception:
                tools_ok = False
            saved = self.ctx.settings_file.load()
            saved["llm_api_key"] = settings.llm_api_key
            saved["llm_base_url"] = settings.llm_base_url
            saved["llm_model"] = settings.llm_model
            saved["llm_provider"] = settings.llm_provider
            saved["cloud_ai_enabled"] = True
            saved["local_only"] = False
            saved["cloud_last_state"] = CLOUD_CONNECTED
            self.ctx.settings_file.save(saved)
            self.agent.llm = LLMClient(settings)
            working = settings.llm_model
            message = "✓ CLOUD AI CONNECTED"
            if requested_model and strip_model_prefix(requested_model) != working:
                message = f"✓ CLOUD AI CONNECTED using {working}."
            return {
                "ok": True,
                "cloud": True,
                "mode": "cloud",
                "state": CLOUD_CONNECTED,
                "message": message,
                "status": message,
                "provider": result.get("provider") or settings.llm_provider or "openai-compatible",
                "model": working,
                "base_url": settings.llm_base_url,
                "sample": sample,
                "streaming": stream_ok,
                "tools": tools_ok,
                "auth": "ok",
                "tried_models": result.get("tried_models") or [working],
            }
        except Exception as exc:
            kind = getattr(exc, "kind", None)
            status = getattr(exc, "status_code", None)
            if not kind:
                kind, _retry = infer_llm_error_kind(str(exc), status)
            detail = redact(str(exc))[:400]
            state = state_for_error_kind(kind)
            message = friendly_provider_message(kind, status)
            # Never drop a saved key for quota / network / model / server errors.
            # Auth failures disable cloud use but keep the stored key for Test Again.
            if kind == "auth":
                settings.cloud_ai_enabled = False
            saved = self.ctx.settings_file.load()
            if settings.llm_api_key:
                saved["llm_api_key"] = settings.llm_api_key
            saved["llm_base_url"] = settings.llm_base_url
            saved["llm_model"] = settings.llm_model
            saved["llm_provider"] = settings.llm_provider
            saved["cloud_ai_enabled"] = settings.cloud_ai_enabled
            saved["cloud_last_state"] = state
            self.ctx.settings_file.save(saved)
            self.agent.llm = LLMClient(settings)
            return {
                "ok": False,
                "cloud": False,
                "mode": "error",
                "state": state,
                "kind": kind,
                "message": message,
                "status": message,
                "detail": detail,
                "http_status": status,
                "provider": settings.llm_provider,
                "model": settings.llm_model,
                "base_url": settings.llm_base_url,
            }

    def ingest_attachment(self, body: dict[str, Any]) -> dict[str, Any]:
        import base64

        from .agent.intel import analyze_bytes

        filename = str(body.get("filename") or "attachment.txt")
        mime = str(body.get("mime") or "")
        raw_b64 = str(body.get("content_base64") or "")
        text = str(body.get("content") or "")
        try:
            payload = base64.b64decode(raw_b64) if raw_b64 else text.encode("utf-8")
        except Exception as exc:
            raise ApiError(400, f"Invalid attachment encoding: {exc}") from exc
        if len(payload) > 12 * 1024 * 1024:
            raise ApiError(413, "Attachment is larger than 12 MB.")
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename) or "attachment.txt"
        path = f"uploads/{int(time.time() * 1000)}_{safe_name}"
        try:
            if mime.startswith("image/") or safe_name.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf")):
                dest = self.ctx.workspace.resolve(path)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(payload)
                stored = {"path": path, "bytes": len(payload)}
            else:
                stored = self.ctx.workspace.write_file(path, payload.decode("utf-8", errors="replace"))
        except Exception as exc:
            raise ApiError(400, str(exc)) from exc
        analysis = analyze_bytes(safe_name, payload, mime)
        analysis["path"] = path
        analysis["attachment_id"] = path
        analysis["stored"] = stored
        try:
            self.ctx.memory.remember("last_attachment_path", path, category="session", source="system", scope="session")
        except Exception:
            pass
        self.ctx.memory.log_activity("attachment", f"Attached {safe_name}", analysis.get("kind") or "", ok=True)
        return analysis

    def android_status(self) -> dict[str, Any]:
        controller = getattr(self.ctx, "android", None)
        if controller is None:
            raise ApiError(404, "Android control is not available")
        payload = controller.snapshot()
        payload["catalog"] = controller.catalog()
        payload["local_inference"] = local_inference_status(self.settings)
        return payload

    def android_permissions(self, permission: str, granted: bool = True) -> dict[str, Any]:
        controller = getattr(self.ctx, "android", None)
        if controller is None:
            raise ApiError(404, "Android control is not available")
        result = controller.set_permission(permission, granted)
        self.ctx.memory.log_activity("android", f"Permission {permission}={'granted' if granted else 'revoked'}", ok=True)
        return result

    def scene_status(self) -> dict[str, Any]:
        scene = getattr(self.ctx, "scene", None)
        if scene is None:
            raise ApiError(404, "3D workspace is not available")
        payload = scene.snapshot()
        payload["digest"] = scene.digest()
        return payload

    def scene_select(self, target: str) -> dict[str, Any]:
        scene = getattr(self.ctx, "scene", None)
        if scene is None:
            raise ApiError(404, "3D workspace is not available")
        result = scene.edit("select", target=target)
        if result.get("status") in {"missing", "error"}:
            raise ApiError(404, result.get("error") or "Object not found")
        scene.remember_into(getattr(self.ctx, "memory", None))
        payload = scene.snapshot()
        payload["digest"] = scene.digest()
        payload["select"] = result
        return payload

    def scene_edit(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        scene = getattr(self.ctx, "scene", None)
        if scene is None:
            raise ApiError(404, "3D workspace is not available")
        payload = body or {}
        op = str(payload.get("op") or "").strip()
        if not op:
            raise ApiError(400, "Scene operation is required")
        kwargs = {key: value for key, value in payload.items() if key != "op" and value not in (None, "")}
        result = scene.edit(op, **kwargs)
        if result.get("status") in {"missing", "error"}:
            raise ApiError(400, result.get("error") or "Scene edit failed")
        scene.remember_into(getattr(self.ctx, "memory", None))
        snap = scene.snapshot()
        snap["digest"] = scene.digest()
        snap["edit"] = result
        return snap

    def chat(self, message: str, session_id: str | None = None, policy: dict[str, Any] | None = None, source: str | None = None, modality: str | None = None, attachment_path: str | None = None) -> dict[str, Any]:
        text = (message or "").strip()
        if not text:
            raise ApiError(400, "Message is required")
        if attachment_path:
            self.ctx.memory.remember("last_attachment_path", str(attachment_path).strip(), category="session", source="system", scope="session")
        try:
            return self.agent.dispatcher.dispatch(
                text,
                source=source or "typed",
                session_id=session_id,
                policy=policy,
                modality=modality,
            )
        except Exception as exc:
            raise ApiError(500, str(exc)) from exc

    def unified_dispatch(self, message: str, session_id: str | None = None, policy: dict[str, Any] | None = None, source: str | None = None, modality: str | None = None) -> dict[str, Any]:
        text = (message or "").strip()
        if not text:
            raise ApiError(400, "Message is required")
        classified = modality or classify_modality(text, source or "typed")
        return self.agent.dispatcher.dispatch(
            text,
            source=source or "typed",
            session_id=session_id,
            policy=policy,
            modality=classified,
        )

    def list_dispatches(self, limit: int = 20) -> dict[str, Any]:
        return {"dispatches": self.agent.dispatcher.recent(limit=max(1, min(limit, 100)))}

    def diagnostics(self) -> dict[str, Any]:
        ctx = self.ctx
        ctx.resilience.touch()
        ctx.resilience.sync_from_tools(ctx.tools)
        resilience = ctx.resilience.snapshot()
        telemetry = ctx.telemetry.snapshot()
        try:
            tools = ctx.tools.get_health()
        except Exception:
            tools = {}
        return {
            "version": __version__,
            "status": resilience.get("status") or "healthy",
            "degraded_mode": resilience.get("degraded_mode", False),
            "heartbeat": resilience.get("heartbeat") or {},
            "subsystems": resilience.get("subsystems") or {},
            "tools": tools,
            "telemetry": telemetry,
            "policy_audit_count": len(getattr(ctx, "policy_audit", [])),
            "memory_audit_count": len(getattr(ctx, "memory_audit", [])),
        }

    def resilience_status(self) -> dict[str, Any]:
        self.ctx.resilience.sync_from_tools(self.ctx.tools)
        return self.ctx.resilience.snapshot()

    def reset_subsystem(self, subsystem: str) -> dict[str, Any]:
        if subsystem not in SUBSYSTEMS:
            raise ApiError(404, f"Unknown subsystem: {subsystem}")
        metric = self.ctx.resilience.reset(subsystem)
        self.ctx.memory.log_activity("resilience", f"Reset subsystem {subsystem}", ok=True)
        self.ctx.telemetry.record("subsystem_reset", subsystem=subsystem)
        return {"status": "ok", "subsystem": metric}

    def export_checkpoint(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        body = body or {}
        ctx = self.ctx
        checkpoint: dict[str, Any] = {"version": __version__, "exported_at": time.time()}
        if body.get("include_policy", True):
            checkpoint["policy"] = getattr(ctx, "policy", DEFAULT_POLICY)
            checkpoint["policy_audit"] = getattr(ctx, "policy_audit", [])
        if body.get("include_memory", True):
            checkpoint["facts"] = ctx.memory.search_facts("", limit=1000)
            checkpoint["tasks"] = ctx.memory.list_tasks()
        if body.get("include_sessions", True):
            sess_list = []
            for session in ctx.memory.list_sessions():
                sess_list.append({"session": session, "messages": ctx.memory.get_messages(session["id"], limit=200)})
            checkpoint["sessions"] = sess_list
        if body.get("include_workspace", True):
            file_data = []
            for item in ctx.workspace.list_tree():
                if item["kind"] == "file":
                    try:
                        read_res = ctx.workspace.read_file(item["path"])
                        file_data.append({"path": item["path"], "content": read_res.get("content", "")})
                    except Exception:
                        pass
                elif item["kind"] == "dir":
                    file_data.append({"path": item["path"], "kind": "dir"})
            checkpoint["workspace"] = file_data
        ctx.memory.log_activity("checkpoint", "Exported system checkpoint", ok=True)
        return {"checkpoint": checkpoint}

    def import_checkpoint(self, body: dict[str, Any]) -> dict[str, Any]:
        ctx = self.ctx
        cp = body.get("checkpoint") or {}
        if not isinstance(cp, dict):
            raise ApiError(400, "Invalid checkpoint format")
        restored: dict[str, Any] = {}
        if body.get("restore_policy", True) and "policy" in cp and isinstance(cp["policy"], dict):
            ctx.policy = merge_policy(DEFAULT_POLICY, cp["policy"])
            if "policy_audit" in cp and isinstance(cp["policy_audit"], list):
                ctx.policy_audit = list(cp["policy_audit"][-200:])
            restored["policy"] = True
        if body.get("restore_memory", True) and "facts" in cp and isinstance(cp["facts"], list):
            for fact in cp["facts"]:
                if isinstance(fact, dict) and fact.get("key") and fact.get("value"):
                    ctx.memory.remember(fact["key"], fact["value"], fact.get("category", "general"))
            restored["facts"] = len(cp["facts"])
        if body.get("restore_memory", True) and "tasks" in cp and isinstance(cp["tasks"], list):
            for task in cp["tasks"]:
                if isinstance(task, dict) and task.get("title"):
                    ctx.memory.add_task(task["title"], task.get("notes", ""), task.get("status", "open"), task.get("priority", "normal"))
            restored["tasks"] = len(cp["tasks"])
        if body.get("restore_sessions", True) and "sessions" in cp and isinstance(cp["sessions"], list):
            sess_count = 0
            for item in cp["sessions"]:
                if isinstance(item, dict) and "session" in item:
                    s_info = item["session"]
                    session = ctx.memory.get_or_create_session(s_info.get("id"))
                    for msg in item.get("messages") or []:
                        if isinstance(msg, dict) and msg.get("role") and msg.get("content"):
                            ctx.memory.add_message(session["id"], msg["role"], msg["content"], msg.get("meta"))
                    sess_count += 1
            restored["sessions"] = sess_count
        if body.get("restore_workspace", True) and "workspace" in cp and isinstance(cp["workspace"], list):
            ws_count = 0
            for file_entry in cp["workspace"]:
                if isinstance(file_entry, dict) and file_entry.get("path"):
                    if file_entry.get("kind") == "dir":
                        try:
                            ctx.workspace.mkdir(file_entry["path"])
                        except Exception:
                            pass
                    elif "content" in file_entry:
                        try:
                            ctx.workspace.write_file(file_entry["path"], file_entry["content"])
                            ws_count += 1
                        except Exception:
                            pass
            restored["workspace_files"] = ws_count
        ctx.memory.log_activity("checkpoint", "Imported system checkpoint", ok=True)
        return {"status": "ok", "restored": restored}

    def list_executions(self, limit: int = 40) -> dict[str, Any]:
        return {"executions": self.ctx.memory.list_executions(limit=max(1, min(limit, 200)))}

    def get_execution(self, execution_id: str) -> dict[str, Any]:
        execution = self.ctx.memory.get_execution(execution_id)
        if not execution:
            raise ApiError(404, "Execution not found")
        return {"execution": execution}

    def execution_events(self, execution_id: str, after: int = 0, limit: int | None = None) -> dict[str, Any]:
        execution = self.ctx.memory.get_execution(execution_id)
        if not execution:
            raise ApiError(404, "Execution not found")
        return {"execution_id": execution_id, "events": self.ctx.memory.list_events(execution_id, after=after, limit=limit)}

    def session_execution(self, session_id: str) -> dict[str, Any]:
        return {"execution": self.ctx.memory.latest_execution(session_id)}

    def resolve_execution(self, execution_id: str, approved: bool = True) -> dict[str, Any]:
        try:
            return self.agent.resolve_approval(execution_id, approved)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc

    def cancel_execution(self, execution_id: str) -> dict[str, Any]:
        try:
            return self.agent.cancel(execution_id)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc

    def retry_execution(self, execution_id: str, step_index: int | None = None, tool: str | None = None) -> dict[str, Any]:
        try:
            return self.agent.retry_step(execution_id, step_index=step_index, tool=tool)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
