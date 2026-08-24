from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .agent import AgentContext, KryptonAgent
from .agent.llm import LLMClient
from .agent.operator import DEFAULT_POLICY, OPERATOR_STATES, merge_policy
from .agent.runs import ACTIVE_STATUSES
from .agent.stream import sse_response
from .agent.suggestions import build_suggestions
from .agent.dispatch import classify_modality
from .agent.events import redact
from .agent.providers import local_inference_status
from .agent.resilience import SUBSYSTEMS
from .config import Settings, load_settings
from .news import fetch_research
from .workspace import WorkspaceError
from .http_api import frontend_dir, job_dispatch_message as _shared_job_dispatch_message

FRONTEND_DIR = frontend_dir()


class ChatRequest(BaseModel):
    message: str = ""
    session_id: str | None = None
    policy: dict[str, Any] | None = None
    source: str | None = None
    modality: str | None = None
    attachments: list[dict[str, Any]] | None = None


class DispatchRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None
    policy: dict[str, Any] | None = None
    source: str | None = "typed"
    modality: str | None = None


class PolicyUpdateRequest(BaseModel):
    approval_mode: str | None = None
    permissions: dict[str, Any] | None = None
    budget: dict[str, Any] | None = None


class CheckpointExportRequest(BaseModel):
    include_workspace: bool = True
    include_memory: bool = True
    include_sessions: bool = True
    include_policy: bool = True


class CheckpointImportRequest(BaseModel):
    checkpoint: dict[str, Any] = Field(...)
    restore_workspace: bool = True
    restore_memory: bool = True
    restore_sessions: bool = True
    restore_policy: bool = True


class ApprovalRequest(BaseModel):
    approved: bool = True


class RetryRequest(BaseModel):
    step_index: int | None = None
    tool: str | None = None


class SessionRequest(BaseModel):
    title: str = "New session"


class RememberRequest(BaseModel):
    key: str = Field(min_length=1)
    value: str = Field(min_length=1)
    category: str = "general"
    source: str = "user"
    importance: float = 0.5
    confidence: float = 1.0
    scope: str = "user"


class MemoryUpdateRequest(BaseModel):
    value: str | None = None
    category: str | None = None
    source: str | None = None
    importance: float | None = None
    confidence: float | None = None
    scope: str | None = None


class MkdirRequest(BaseModel):
    path: str = Field(min_length=1)


class TaskCreateRequest(BaseModel):
    title: str = Field(min_length=1)
    notes: str = ""
    priority: str = "normal"


class TaskUpdateRequest(BaseModel):
    status: str | None = None
    notes: str | None = None
    priority: str | None = None


class JobCreateRequest(BaseModel):
    kind: str = "remind"
    title: str = Field(min_length=1)
    notes: str = ""
    session_id: str | None = None
    execution_id: str | None = None


class JobUpdateRequest(BaseModel):
    status: str | None = None
    notes: str | None = None
    execution_id: str | None = None


class JobStartRequest(BaseModel):
    session_id: str | None = None


class AndroidPermissionRequest(BaseModel):
    permission: str = Field(min_length=1)
    granted: bool = True


class SceneSelectRequest(BaseModel):
    target: str = Field(min_length=1)


job_dispatch_message = _shared_job_dispatch_message


class SettingsUpdateRequest(BaseModel):
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    search_enabled: bool | None = None
    appearance: str | None = None
    reduce_motion: bool | None = None
    reveal_tool_details: bool | None = None
    local_only: bool | None = None
    llm_provider: str | None = None


class FileWriteRequest(BaseModel):
    path: str = Field(min_length=1)
    content: str = ""


class TerminalRequest(BaseModel):
    command: str = Field(default="", max_length=400)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    ctx = AgentContext(settings)
    agent = KryptonAgent(ctx)

    app = FastAPI(title="KRYPTON", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def no_store_frontend(request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.startswith("/assets"):
            response.headers["Cache-Control"] = "no-store, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response
    app.state.settings = settings
    app.state.ctx = ctx
    app.state.agent = agent

    def android_health_flags() -> dict[str, Any]:
        controller = getattr(ctx, "android", None)
        return {
            "android_control": True,
            "android_bound": bool(getattr(controller, "android_bound", False)),
            "android_runtime": getattr(controller, "runtime", "simulator") if controller is not None else "unavailable",
            "apk_foundation": True,
        }

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "llm_configured": settings.llm_configured,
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
            **android_health_flags(),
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
                "files",
                "plans",
                "systems",
                "settings",
                "developer",
            ],
        }

    @app.get("/api/config")
    def public_config() -> dict[str, Any]:
        return {
            "name": "KRYPTON",
            "version": __version__,
            "mode": "llm" if settings.llm_configured else "local",
            "model": settings.llm_model if settings.llm_configured else "krypton-local-reasoner",
            "search_enabled": settings.search_enabled,
            **android_health_flags(),
            "local_inference": local_inference_status(settings),
            "creator_workspace": True,
        }

    @app.get("/api/status")
    def system_status() -> dict[str, Any]:
        facts = ctx.memory.search_facts("", limit=100)
        sessions = ctx.memory.list_sessions()
        tasks = ctx.memory.list_tasks()
        files = ctx.workspace.list_tree()
        activity = ctx.memory.list_activity(limit=8)
        open_tasks = [item for item in tasks if item["status"] == "open"]
        return {
            "version": __version__,
            "mode": "llm" if settings.llm_configured else "local",
            "model": settings.llm_model if settings.llm_configured else "krypton-local-reasoner",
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
            "vitals": {
                "battery": None,
                "network": "Connected",
                "device": "KRyPTON",
                "memory": None,
                "cpu": None,
                "ai": "Connected" if settings.llm_configured else "Local",
            },
        }

    @app.get("/api/policy")
    def get_policy() -> dict[str, Any]:
        return {"policy": getattr(ctx, "policy", DEFAULT_POLICY)}

    @app.get("/api/policy/audit")
    def get_policy_audit(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        audit = getattr(ctx, "policy_audit", [])
        return {"audit": list(reversed(audit[-limit:]))}

    @app.put("/api/policy")
    @app.patch("/api/policy")
    def update_policy(body: PolicyUpdateRequest) -> dict[str, Any]:
        patch = body.model_dump(exclude_unset=True)
        ctx.policy = merge_policy(getattr(ctx, "policy", DEFAULT_POLICY), patch)
        if hasattr(ctx, "record_policy_audit"):
            ctx.record_policy_audit("policy_updated", {"patch": patch, "policy": ctx.policy})
        ctx.memory.log_activity("policy", "Updated operator policy", str(ctx.policy)[:200], ok=True)
        return {"policy": ctx.policy}

    @app.get("/api/tools")
    def list_tools() -> dict[str, Any]:
        return {
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                }
                for tool in ctx.tools.list()
            ]
        }

    @app.get("/api/tools/health")
    def tools_health(name: str | None = None) -> dict[str, Any]:
        try:
            return {"tools": ctx.tools.get_health(name=name)}
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/tools/{name}/reset")
    def reset_tool_circuit(name: str) -> dict[str, Any]:
        try:
            metric = ctx.tools.reset_health(name)
            ctx.resilience.sync_from_tools(ctx.tools)
            ctx.memory.log_activity("tool", f"Reset circuit breaker for {name}", ok=True)
            return {"status": "ok", "tool": metric}
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/sessions")
    def list_sessions() -> dict[str, Any]:
        return {"sessions": ctx.memory.list_sessions()}

    @app.post("/api/sessions")
    def create_session(body: SessionRequest | None = None) -> dict[str, Any]:
        title = body.title if body else "New session"
        return {"session": ctx.memory.create_session(title)}

    @app.get("/api/sessions/{session_id}/messages")
    def session_messages(session_id: str) -> dict[str, Any]:
        session = ctx.memory.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"session": session, "messages": ctx.memory.get_messages(session_id)}

    @app.delete("/api/sessions/{session_id}")
    def delete_session(session_id: str) -> dict[str, Any]:
        deleted = ctx.memory.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"deleted": session_id}

    @app.patch("/api/sessions/{session_id}")
    def rename_session(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        session = ctx.memory.rename_session(session_id, str(body.get("title") or ""))
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        return {"session": session}

    @app.get("/api/memory")
    def list_memory(
        q: str = "",
        session_id: str | None = None,
        scope: str | None = None,
        category: str | None = None,
    ) -> dict[str, Any]:
        layers = ctx.memory.memory_layers(session_id=session_id, workspace_files=ctx.workspace.list_tree())
        facts = ctx.memory.search_facts(q, scope=scope, category=category, limit=100)
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_retrieved", {"query": q, "scope": scope, "category": category, "count": len(facts)}, session_id=session_id)
        return {"facts": facts, "layers": layers}

    @app.get("/api/memory/audit")
    def get_memory_audit(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        audit = getattr(ctx, "memory_audit", [])
        return {"audit": list(reversed(audit[-limit:]))}

    @app.get("/api/memory/{key}")
    def get_memory(key: str) -> dict[str, Any]:
        fact = ctx.memory.recall(key)
        if not fact:
            raise HTTPException(status_code=404, detail="Fact not found")
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_retrieved", {"key": key, "found": True})
        return {"fact": fact}

    @app.post("/api/memory")
    def add_memory(body: RememberRequest) -> dict[str, Any]:
        try:
            fact = ctx.memory.remember(
                key=body.key,
                value=body.value,
                category=body.category,
                source=body.source,
                importance=body.importance,
                confidence=body.confidence,
                scope=body.scope,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_created", {"key": fact["key"], "category": fact.get("category"), "scope": fact.get("scope")})
        ctx.memory.log_activity("memory", f"Stored {fact['key']}", f"scope={fact.get('scope', 'user')}", ok=True)
        return {"fact": fact}

    @app.patch("/api/memory/{key}")
    def update_memory(key: str, body: MemoryUpdateRequest) -> dict[str, Any]:
        existing = ctx.memory.recall(key)
        if not existing:
            raise HTTPException(status_code=404, detail="Fact not found")
        val = body.value if body.value is not None else existing.get("value", "")
        cat = body.category if body.category is not None else existing.get("category", "general")
        src = body.source if body.source is not None else existing.get("source", "user")
        imp = body.importance if body.importance is not None else existing.get("importance", 0.5)
        conf = body.confidence if body.confidence is not None else existing.get("confidence", 1.0)
        sc = body.scope if body.scope is not None else existing.get("scope", "user")
        try:
            updated = ctx.memory.remember(
                key=key,
                value=val,
                category=cat,
                source=src,
                importance=imp,
                confidence=conf,
                scope=sc,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_updated", {"key": key, "category": cat, "scope": sc})
        ctx.memory.log_activity("memory", f"Updated {key}", f"scope={sc}", ok=True)
        return {"fact": updated}

    @app.delete("/api/memory/{key}")
    def delete_memory(key: str) -> dict[str, Any]:
        deleted = ctx.memory.delete_fact(key)
        if not deleted:
            raise HTTPException(status_code=404, detail="Fact not found")
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_deleted", {"key": key, "deleted": True})
        ctx.memory.log_activity("memory", f"Deleted {key}", ok=True)
        return {"deleted": key}

    @app.get("/api/operator")
    def operator() -> dict[str, Any]:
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

    @app.get("/api/suggestions")
    def suggestions() -> dict[str, Any]:
        return build_suggestions(ctx)

    @app.get("/api/approvals")
    def approval_queue() -> dict[str, Any]:
        return {"approvals": ctx.memory.list_pending_approvals()}

    @app.get("/api/jobs")
    def list_jobs(limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
        return {"jobs": ctx.memory.list_jobs(limit=limit)}

    @app.post("/api/jobs")
    def create_job(body: JobCreateRequest) -> dict[str, Any]:
        job = ctx.memory.save_job(
            {
                "kind": body.kind,
                "title": body.title,
                "notes": body.notes,
                "session_id": body.session_id,
                "execution_id": body.execution_id,
                "status": "recorded",
            }
        )
        ctx.memory.log_activity("job", f"Recorded {job['kind']}", job["title"], ok=True)
        return {"job": job}

    @app.patch("/api/jobs/{job_id}")
    def patch_job(job_id: str, body: JobUpdateRequest) -> dict[str, Any]:
        existing = ctx.memory.get_job(job_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Job not found")
        if body.status is not None:
            existing["status"] = body.status
        if body.notes is not None:
            existing["notes"] = body.notes
        if body.execution_id is not None:
            existing["execution_id"] = body.execution_id
            if existing["status"] == "recorded":
                existing["status"] = "linked"
        job = ctx.memory.save_job(existing)
        return {"job": job}

    @app.post("/api/jobs/{job_id}/start")
    def start_job(job_id: str, body: JobStartRequest | None = None) -> dict[str, Any]:
        existing = ctx.memory.get_job(job_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Job not found")
        if existing.get("status") == "cancelled":
            raise HTTPException(status_code=409, detail="Job is cancelled")
        linked_id = existing.get("execution_id")
        if existing.get("status") == "linked" and linked_id:
            current = ctx.memory.get_execution(linked_id)
            if current and current.get("status") in ACTIVE_STATUSES:
                raise HTTPException(status_code=409, detail="Job already has an active execution")
        body = body or JobStartRequest()
        session_id = body.session_id or existing.get("session_id")
        message = job_dispatch_message(existing.get("title") or "", existing.get("notes") or "")
        result = agent.dispatcher.dispatch(message, source="job", session_id=session_id, modality="job")
        new_execution = result.get("execution") or {}
        existing["execution_id"] = new_execution.get("id")
        existing["status"] = "linked"
        existing["session_id"] = (result.get("session") or {}).get("id") or existing.get("session_id")
        job = ctx.memory.save_job(existing)
        ctx.memory.log_activity("job", f"Started {job['kind']}", job["title"], ok=True)
        return {"job": job, **{k: v for k, v in result.items() if k != "job"}}

    @app.get("/api/tasks")
    def list_tasks() -> dict[str, Any]:
        return {"tasks": ctx.memory.list_tasks()}

    @app.post("/api/tasks")
    def create_task(body: TaskCreateRequest) -> dict[str, Any]:
        task = ctx.memory.add_task(body.title, body.notes, priority=body.priority)
        ctx.memory.log_activity("task", f"Created {task['title']}", task["priority"], ok=True)
        return {"task": task}

    @app.patch("/api/tasks/{task_id}")
    def patch_task(task_id: str, body: TaskUpdateRequest) -> dict[str, Any]:
        task = ctx.memory.update_task(task_id, status=body.status, notes=body.notes, priority=body.priority)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        ctx.memory.log_activity("task", f"Updated {task['title']}", task["status"], ok=True)
        return {"task": task}

    @app.delete("/api/tasks/{task_id}")
    def remove_task(task_id: str) -> dict[str, Any]:
        if not ctx.memory.delete_task(task_id):
            raise HTTPException(status_code=404, detail="Task not found")
        return {"deleted": task_id}

    @app.get("/api/activity")
    def list_activity() -> dict[str, Any]:
        return {"activity": ctx.memory.list_activity()}

    @app.get("/api/workspace/files")
    def workspace_files() -> dict[str, Any]:
        return {"root": str(ctx.workspace.root), "files": ctx.workspace.list_tree()}

    @app.get("/api/workspace/file")
    def workspace_read(path: str = Query(min_length=1)) -> dict[str, Any]:
        try:
            return ctx.workspace.read_file(path)
        except WorkspaceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/workspace/file")
    def workspace_write(body: FileWriteRequest) -> dict[str, Any]:
        try:
            written = ctx.workspace.write_file(body.path, body.content)
            ctx.memory.log_activity("workspace", f"Wrote {body.path}", ok=True)
            return written
        except WorkspaceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/workspace/mkdir")
    def workspace_mkdir(body: MkdirRequest) -> dict[str, Any]:
        try:
            created = ctx.workspace.mkdir(body.path)
            ctx.memory.log_activity("workspace", f"Created folder {body.path}", ok=True)
            return created
        except WorkspaceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/workspace/file")
    def workspace_delete(path: str = Query(min_length=1)) -> dict[str, Any]:
        try:
            deleted = ctx.workspace.delete_path(path)
            ctx.memory.log_activity("workspace", f"Deleted {path}", ok=True)
            return deleted
        except WorkspaceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/workspace/terminal")
    def workspace_terminal(body: TerminalRequest) -> dict[str, Any]:
        try:
            result = ctx.workspace.run(body.command)
            ctx.memory.log_activity("terminal", body.command, result.get("stderr") or result.get("stdout") or "", ok=result["code"] == 0)
            return result
        except WorkspaceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/news")
    def news(q: str = "artificial intelligence") -> dict[str, Any]:
        data = fetch_research(q, timeout=settings.request_timeout_seconds)
        if data.get("errors"):
            ctx.resilience.record_failure("news", "; ".join(str(item) for item in data["errors"][:3]))
        elif data.get("items"):
            ctx.resilience.record_success("news")
        ctx.telemetry.record("news_fetch", query=q, status=data.get("status"), count=len(data.get("items") or []))
        ctx._last_news = data
        return data

    @app.post("/api/news/read")
    def news_read(body: dict[str, Any]) -> dict[str, Any]:
        from .agent.articles import fetch_article

        url = str(body.get("url") or "")
        index = body.get("index")
        if not url and index is not None:
            items = (getattr(ctx, "_last_news", None) or {}).get("items") or []
            try:
                url = str(items[int(index)].get("url") or "")
            except Exception:
                url = ""
        if not url:
            raise HTTPException(status_code=400, detail="Article URL is required")
        return fetch_article(url, timeout=settings.request_timeout_seconds)

    @app.post("/api/attachments")
    def attachments(body: dict[str, Any]) -> dict[str, Any]:
        from .agent.attachments import process_attachment

        return process_attachment(name=str(body.get("name") or "attachment"), mime=str(body.get("mime") or "text/plain"), content=body.get("content"))

    @app.get("/api/workspace/preview")
    def workspace_preview(path: str) -> dict[str, Any]:
        try:
            data = ctx.workspace.read_file(path)
        except WorkspaceError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"path": data["path"], "content": data["content"], "html": path.endswith(".html")}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        saved = ctx.settings_file.load()
        key = settings.llm_api_key.strip()
        return {
            "llm_configured": settings.llm_configured,
            "llm_api_key_set": bool(key),
            "llm_api_key_preview": ("••••" + key[-4:]) if len(key) >= 4 else ("set" if key else ""),
            "llm_base_url": settings.llm_base_url,
            "llm_model": settings.llm_model,
            "search_enabled": settings.search_enabled,
            "appearance": saved.get("appearance", "command-dark"),
            "reduce_motion": bool(saved.get("reduce_motion", False)),
            "reveal_tool_details": bool(saved.get("reveal_tool_details", True)),
            "local_only": bool(saved.get("local_only", True)),
            "llm_provider": saved.get("llm_provider") or settings.llm_provider,
            "provider": "openai-compatible" if settings.llm_configured else "krypton-local-reasoner",
            "local_inference": local_inference_status(settings),
            **android_health_flags(),
        }

    @app.put("/api/settings")
    def update_settings(body: SettingsUpdateRequest) -> dict[str, Any]:
        saved = ctx.settings_file.load()
        if body.llm_api_key is not None:
            key = body.llm_api_key.strip()
            settings.llm_api_key = key
            if key:
                saved["llm_api_key"] = key
            else:
                saved.pop("llm_api_key", None)
        if body.llm_base_url is not None:
            settings.llm_base_url = body.llm_base_url.strip() or settings.llm_base_url
            saved["llm_base_url"] = settings.llm_base_url
        if body.llm_model is not None:
            settings.llm_model = body.llm_model.strip() or settings.llm_model
            saved["llm_model"] = settings.llm_model
        if body.search_enabled is not None:
            settings.search_enabled = body.search_enabled
            saved["search_enabled"] = body.search_enabled
        if body.appearance is not None:
            saved["appearance"] = body.appearance
        if body.reduce_motion is not None:
            saved["reduce_motion"] = body.reduce_motion
        if body.reveal_tool_details is not None:
            saved["reveal_tool_details"] = body.reveal_tool_details
        if body.local_only is not None:
            saved["local_only"] = body.local_only
        if body.llm_provider is not None:
            settings.llm_provider = body.llm_provider.strip() or settings.llm_provider
            saved["llm_provider"] = settings.llm_provider
        ctx.settings_file.save(saved)
        agent.llm = LLMClient(settings)
        ctx.memory.log_activity("settings", "Updated model configuration", ok=True)
        return get_settings()

    @app.get("/api/android")
    def android_status() -> dict[str, Any]:
        controller = getattr(ctx, "android", None)
        if controller is None:
            raise HTTPException(status_code=404, detail="Android control is not available")
        payload = controller.snapshot()
        payload["catalog"] = controller.catalog()
        payload["local_inference"] = local_inference_status(settings)
        return payload

    @app.post("/api/android/permissions")
    def android_permissions(body: AndroidPermissionRequest) -> dict[str, Any]:
        controller = getattr(ctx, "android", None)
        if controller is None:
            raise HTTPException(status_code=404, detail="Android control is not available")
        result = controller.set_permission(body.permission, body.granted)
        ctx.memory.log_activity("android", f"Permission {body.permission}={'granted' if body.granted else 'revoked'}", ok=True)
        return result

    @app.get("/api/scene")
    def scene_status() -> dict[str, Any]:
        scene = getattr(ctx, "scene", None)
        if scene is None:
            raise HTTPException(status_code=404, detail="3D workspace is not available")
        payload = scene.snapshot()
        payload["digest"] = scene.digest()
        return payload

    @app.post("/api/scene/select")
    def scene_select(body: SceneSelectRequest) -> dict[str, Any]:
        scene = getattr(ctx, "scene", None)
        if scene is None:
            raise HTTPException(status_code=404, detail="3D workspace is not available")
        result = scene.edit("select", target=body.target)
        if result.get("status") in {"missing", "error"}:
            raise HTTPException(status_code=404, detail=result.get("error") or "Object not found")
        scene.remember_into(getattr(ctx, "memory", None))
        payload = scene.snapshot()
        payload["digest"] = scene.digest()
        payload["select"] = result
        return payload

    @app.post("/api/scene/clear")
    def scene_clear() -> dict[str, Any]:
        scene = getattr(ctx, "scene", None)
        if scene is None:
            raise HTTPException(status_code=404, detail="3D workspace is not available")
        result = scene.edit("clear")
        scene.remember_into(getattr(ctx, "memory", None))
        payload = scene.snapshot()
        payload["digest"] = scene.digest()
        payload["clear"] = result
        return payload

    @app.post("/api/chat")
    def chat(body: ChatRequest) -> dict[str, Any]:
        from .http_api import KryptonApi

        helper = KryptonApi.__new__(KryptonApi)
        helper.settings = settings
        helper.ctx = ctx
        helper.agent = agent
        helper.embedded = False
        try:
            return helper.chat(
                body.message,
                session_id=body.session_id,
                policy=body.policy,
                source=body.source,
                modality=body.modality,
                attachments=body.attachments,
            )
        except Exception as exc:
            from .http_api import ApiError

            if isinstance(exc, ApiError):
                raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/chat/stream")
    def chat_stream(body: ChatRequest):
        from .http_api import ApiError, KryptonApi

        helper = KryptonApi.__new__(KryptonApi)
        helper.settings = settings
        helper.ctx = ctx
        helper.agent = agent
        helper.embedded = False
        text = (body.message or "").strip()
        extras = []
        for item in body.attachments or []:
            from .agent.attachments import from_client

            parsed = from_client(item)
            if parsed.get("text"):
                extras.append(f"[Attached {parsed.get('name')}]\n{parsed.get('text')[:6000]}")
            elif parsed.get("message"):
                extras.append(parsed["message"])
        if extras:
            text = (text + "\n\n" + "\n\n".join(extras)).strip()
        if not text:
            raise HTTPException(status_code=400, detail="Message is required")
        return sse_response(
            lambda emit: agent.dispatcher.dispatch(
                text,
                source=body.source or "typed",
                session_id=body.session_id,
                policy=body.policy,
                modality=body.modality,
                on_event=emit,
            )
        )

    @app.post("/api/dispatch")
    def unified_dispatch(body: DispatchRequest) -> dict[str, Any]:
        message = body.message.strip()
        if not message:
            raise HTTPException(status_code=400, detail="Message is required")
        classified = body.modality or classify_modality(message, body.source or "typed")
        return agent.dispatcher.dispatch(
            message,
            source=body.source or "typed",
            session_id=body.session_id,
            policy=body.policy,
            modality=classified,
        )

    @app.get("/api/dispatch")
    def list_dispatches(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        return {"dispatches": agent.dispatcher.recent(limit=limit)}

    @app.get("/api/diagnostics")
    def diagnostics() -> dict[str, Any]:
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

    @app.get("/api/resilience")
    def resilience_status() -> dict[str, Any]:
        ctx.resilience.sync_from_tools(ctx.tools)
        return ctx.resilience.snapshot()

    @app.post("/api/resilience/{subsystem}/reset")
    def reset_subsystem(subsystem: str) -> dict[str, Any]:
        if subsystem not in SUBSYSTEMS:
            raise HTTPException(status_code=404, detail=f"Unknown subsystem: {subsystem}")
        metric = ctx.resilience.reset(subsystem)
        ctx.memory.log_activity("resilience", f"Reset subsystem {subsystem}", ok=True)
        ctx.telemetry.record("subsystem_reset", subsystem=subsystem)
        return {"status": "ok", "subsystem": metric}

    @app.post("/api/system/checkpoint/export")
    def export_checkpoint(body: CheckpointExportRequest | None = None) -> dict[str, Any]:
        body = body or CheckpointExportRequest()
        checkpoint: dict[str, Any] = {
            "version": __version__,
            "exported_at": time.time(),
        }
        if body.include_policy:
            checkpoint["policy"] = getattr(ctx, "policy", DEFAULT_POLICY)
            checkpoint["policy_audit"] = getattr(ctx, "policy_audit", [])
        if body.include_memory:
            checkpoint["facts"] = ctx.memory.search_facts("", limit=1000)
            checkpoint["tasks"] = ctx.memory.list_tasks()
        if body.include_sessions:
            sessions = ctx.memory.list_sessions()
            sess_list = []
            for s in sessions:
                msgs = ctx.memory.get_messages(s["id"], limit=200)
                sess_list.append({"session": s, "messages": msgs})
            checkpoint["sessions"] = sess_list
        if body.include_workspace:
            files_tree = ctx.workspace.list_tree()
            file_data = []
            for f in files_tree:
                if f["kind"] == "file":
                    try:
                        read_res = ctx.workspace.read_file(f["path"])
                        file_data.append({"path": f["path"], "content": read_res.get("content", "")})
                    except Exception:
                        pass
                elif f["kind"] == "dir":
                    file_data.append({"path": f["path"], "kind": "dir"})
            checkpoint["workspace"] = file_data
        ctx.memory.log_activity("checkpoint", "Exported system checkpoint", ok=True)
        return {"checkpoint": checkpoint}

    @app.post("/api/system/checkpoint/import")
    def import_checkpoint(body: CheckpointImportRequest) -> dict[str, Any]:
        cp = body.checkpoint or {}
        if not isinstance(cp, dict):
            raise HTTPException(status_code=400, detail="Invalid checkpoint format")
        restored: dict[str, Any] = {}
        if body.restore_policy and "policy" in cp and isinstance(cp["policy"], dict):
            ctx.policy = merge_policy(DEFAULT_POLICY, cp["policy"])
            if "policy_audit" in cp and isinstance(cp["policy_audit"], list):
                ctx.policy_audit = list(cp["policy_audit"][-200:])
            restored["policy"] = True
        if body.restore_memory and "facts" in cp and isinstance(cp["facts"], list):
            for fact in cp["facts"]:
                if isinstance(fact, dict) and fact.get("key") and fact.get("value"):
                    ctx.memory.remember(fact["key"], fact["value"], fact.get("category", "general"))
            restored["facts"] = len(cp["facts"])
        if body.restore_memory and "tasks" in cp and isinstance(cp["tasks"], list):
            for task in cp["tasks"]:
                if isinstance(task, dict) and task.get("title"):
                    ctx.memory.add_task(task["title"], task.get("notes", ""), task.get("status", "open"), task.get("priority", "normal"))
            restored["tasks"] = len(cp["tasks"])
        if body.restore_sessions and "sessions" in cp and isinstance(cp["sessions"], list):
            sess_count = 0
            for item in cp["sessions"]:
                if isinstance(item, dict) and "session" in item:
                    s_info = item["session"]
                    s = ctx.memory.get_or_create_session(s_info.get("id"))
                    for msg in item.get("messages") or []:
                        if isinstance(msg, dict) and msg.get("role") and msg.get("content"):
                            ctx.memory.add_message(s["id"], msg["role"], msg["content"], msg.get("meta"))
                    sess_count += 1
            restored["sessions"] = sess_count
        if body.restore_workspace and "workspace" in cp and isinstance(cp["workspace"], list):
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

    @app.get("/api/executions")
    def list_executions(limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
        return {"executions": ctx.memory.list_executions(limit=limit)}

    @app.get("/api/executions/{execution_id}")
    def get_execution(execution_id: str) -> dict[str, Any]:
        execution = ctx.memory.get_execution(execution_id)
        if not execution:
            raise HTTPException(status_code=404, detail="Execution not found")
        return {"execution": execution}

    @app.get("/api/executions/{execution_id}/events")
    def execution_events(
        execution_id: str,
        after: int = Query(default=0, ge=0),
        limit: int | None = Query(default=None, ge=1, le=2000),
    ) -> dict[str, Any]:
        execution = ctx.memory.get_execution(execution_id)
        if not execution:
            raise HTTPException(status_code=404, detail="Execution not found")
        return {
            "execution_id": execution_id,
            "events": ctx.memory.list_events(execution_id, after=after, limit=limit),
        }

    @app.get("/api/sessions/{session_id}/execution")
    def session_execution(session_id: str) -> dict[str, Any]:
        execution = ctx.memory.latest_execution(session_id)
        return {"execution": execution}

    @app.post("/api/executions/{execution_id}/approval")
    def resolve_execution(execution_id: str, body: ApprovalRequest) -> dict[str, Any]:
        try:
            return agent.resolve_approval(execution_id, body.approved)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/executions/{execution_id}/approval/stream")
    def resolve_execution_stream(execution_id: str, body: ApprovalRequest):
        execution = ctx.memory.get_execution(execution_id)
        if not execution:
            raise HTTPException(status_code=404, detail="Execution not found")
        if execution["status"] != "awaiting_approval" or not execution.get("pending"):
            raise HTTPException(status_code=400, detail="Execution is not waiting for approval")
        return sse_response(
            lambda emit: agent.resolve_approval(execution_id, body.approved, on_event=emit)
        )

    @app.post("/api/executions/{execution_id}/cancel")
    def cancel_execution(execution_id: str) -> dict[str, Any]:
        try:
            return agent.cancel(execution_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/executions/{execution_id}/retry")
    def retry_execution(execution_id: str, body: RetryRequest | None = None) -> dict[str, Any]:
        body = body or RetryRequest()
        try:
            return agent.retry_step(execution_id, step_index=body.step_index, tool=body.tool)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/executions/{execution_id}/retry/stream")
    def retry_execution_stream(execution_id: str, body: RetryRequest | None = None):
        body = body or RetryRequest()
        execution = ctx.memory.get_execution(execution_id)
        if not execution:
            raise HTTPException(status_code=404, detail="Execution not found")
        return sse_response(
            lambda emit: agent.retry_step(execution_id, step_index=body.step_index, tool=body.tool, on_event=emit)
        )

    if FRONTEND_DIR.exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(
                FRONTEND_DIR / "index.html",
                headers={"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"},
            )

        @app.get("/favicon.svg")
        def favicon() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "favicon.svg")

        @app.get("/favicon.ico")
        def favicon_ico() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "favicon.svg", media_type="image/svg+xml")

    return app


app = create_app()
