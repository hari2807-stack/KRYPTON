from __future__ import annotations

import ast
import operator
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from urllib.parse import unquote

import httpx

from ..news import article_identity, fetch_article, fetch_research
from .events import sanitize_secret_content
from .intel import analyze_bytes, describe_image_with_cloud, fetch_webpage
from .projects import apply_dark_mode, scaffold_project as build_project
from .scene import generate_scene_code, search_3d_assets

if TYPE_CHECKING:
    from .runtime import AgentContext


DEFAULT_TOOL_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_OUTPUT_CHARS = 50_000
CIRCUIT_BREAKER_FAILURE_THRESHOLD = 3
CIRCUIT_BREAKER_WINDOW_SECONDS = 60.0


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]
    requires_approval: bool = False
    timeout_seconds: float = DEFAULT_TOOL_TIMEOUT_SECONDS
    max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolError(Exception):
    pass


class ToolTimeoutError(ToolError):
    pass


class CircuitBreakerError(ToolError):
    pass


def _clamp_tool_output(value: Any, max_chars: int = DEFAULT_MAX_OUTPUT_CHARS) -> Any:
    """Safely clamp oversized string content in tool outputs to prevent memory exhaustion."""
    if isinstance(value, str):
        if len(value) > max_chars:
            return value[:max_chars] + f"… [truncated: output exceeded {max_chars} chars]"
        return value
    if isinstance(value, dict):
        return {k: _clamp_tool_output(v, max_chars) for k, v in value.items()}
    if isinstance(value, list):
        return [_clamp_tool_output(item, max_chars) for item in value]
    return value


class ToolHealthTracker:
    """Thread-safe in-memory metrics and circuit breaker tracker for a single tool."""

    def __init__(
        self,
        name: str,
        failure_threshold: int = CIRCUIT_BREAKER_FAILURE_THRESHOLD,
        window_seconds: float = CIRCUIT_BREAKER_WINDOW_SECONDS,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self.total_calls = 0
        self.success_count = 0
        self.failure_count = 0
        self.consecutive_failures = 0
        self.total_duration_ms = 0
        self.last_duration_ms = 0
        self.last_called_at: float | None = None
        self.last_error: str | None = None
        self.last_error_at: float | None = None
        self.tripped = False
        self.tripped_at: float | None = None
        self.tripped_reason: str | None = None
        self._failure_timestamps: list[float] = []

    def check_circuit_breaker(self) -> None:
        with self._lock:
            if self.tripped:
                raise CircuitBreakerError(
                    f"Tool `{self.name}` circuit breaker is tripped: {self.tripped_reason or 'consecutive failures'}. "
                    "Manual reset is required."
                )

    def record_call(self, success: bool, duration_ms: int, error: str | None = None) -> None:
        now = time.time()
        with self._lock:
            self.total_calls += 1
            self.last_called_at = now
            self.last_duration_ms = duration_ms
            self.total_duration_ms += duration_ms

            if success:
                self.success_count += 1
                self.consecutive_failures = 0
                self._failure_timestamps.clear()
            else:
                self.failure_count += 1
                self.consecutive_failures += 1
                sanitized_error = sanitize_secret_content(str(error or "unknown failure"))
                self.last_error = sanitized_error[:300]
                self.last_error_at = now

                cutoff = now - self.window_seconds
                self._failure_timestamps = [ts for ts in self._failure_timestamps if ts >= cutoff]
                self._failure_timestamps.append(now)

                if self.consecutive_failures >= self.failure_threshold or len(self._failure_timestamps) >= self.failure_threshold:
                    self.tripped = True
                    self.tripped_at = now
                    self.tripped_reason = f"{self.consecutive_failures} consecutive failures (last: {self.last_error})"

    def reset(self) -> None:
        with self._lock:
            self.tripped = False
            self.tripped_at = None
            self.tripped_reason = None
            self.consecutive_failures = 0
            self._failure_timestamps.clear()

    def get_metrics(self) -> dict[str, Any]:
        with self._lock:
            avg_duration = round(self.total_duration_ms / self.total_calls, 2) if self.total_calls > 0 else 0.0
            status = "tripped" if self.tripped else ("degraded" if self.consecutive_failures > 0 else "healthy")
            return {
                "name": self.name,
                "status": status,
                "tripped": self.tripped,
                "tripped_at": self.tripped_at,
                "tripped_reason": self.tripped_reason,
                "total_calls": self.total_calls,
                "success_count": self.success_count,
                "failure_count": self.failure_count,
                "consecutive_failures": self.consecutive_failures,
                "avg_duration_ms": avg_duration,
                "last_duration_ms": self.last_duration_ms,
                "last_called_at": self.last_called_at,
                "last_error": self.last_error,
                "last_error_at": self.last_error_at,
            }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._health: dict[str, ToolHealthTracker] = {}
        self._lock = threading.Lock()

    def register(self, spec: ToolSpec) -> None:
        with self._lock:
            self._tools[spec.name] = spec
            if spec.name not in self._health:
                self._health[spec.name] = ToolHealthTracker(spec.name)

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise ToolError(f"Unknown tool: {name}")
        return self._tools[name]

    def list(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.openai_schema() for tool in self._tools.values()]

    def get_health(self, name: str | None = None) -> dict[str, Any]:
        with self._lock:
            if name:
                tracker = self._health.get(name)
                if not tracker:
                    raise ToolError(f"Unknown tool: {name}")
                return tracker.get_metrics()
            return {tool_name: tracker.get_metrics() for tool_name, tracker in self._health.items()}

    def reset_health(self, name: str) -> dict[str, Any]:
        with self._lock:
            tracker = self._health.get(name)
            if not tracker:
                raise ToolError(f"Unknown tool: {name}")
            tracker.reset()
            return tracker.get_metrics()

    def run(self, name: str, arguments: dict[str, Any]) -> Any:
        tool = self.get(name)
        tracker = self._health.get(name)
        if tracker:
            tracker.check_circuit_breaker()

        start_time = time.time()
        timeout = tool.timeout_seconds if tool.timeout_seconds and tool.timeout_seconds > 0 else DEFAULT_TOOL_TIMEOUT_SECONDS

        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(tool.handler, **(arguments or {}))
                raw_result = future.result(timeout=timeout)
        except FutureTimeoutError as exc:
            duration_ms = int((time.time() - start_time) * 1000)
            err_msg = f"Tool `{name}` timed out after {timeout} seconds"
            if tracker:
                tracker.record_call(success=False, duration_ms=duration_ms, error=err_msg)
            raise ToolTimeoutError(err_msg) from exc
        except TypeError as exc:
            duration_ms = int((time.time() - start_time) * 1000)
            err_msg = f"Invalid arguments for {name}: {exc}"
            if tracker:
                tracker.record_call(success=False, duration_ms=duration_ms, error=err_msg)
            raise ToolError(err_msg) from exc
        except ToolError as exc:
            duration_ms = int((time.time() - start_time) * 1000)
            if tracker:
                tracker.record_call(success=False, duration_ms=duration_ms, error=str(exc))
            raise
        except Exception as exc:
            duration_ms = int((time.time() - start_time) * 1000)
            err_msg = f"{name} failed: {exc}"
            if tracker:
                tracker.record_call(success=False, duration_ms=duration_ms, error=err_msg)
            raise ToolError(err_msg) from exc

        duration_ms = int((time.time() - start_time) * 1000)
        clamped_result = _clamp_tool_output(raw_result, tool.max_output_chars)
        if tracker:
            tracker.record_call(success=True, duration_ms=duration_ms)
        return clamped_result


_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    raise ToolError("Expression is not a safe arithmetic formula")


def safe_calculate(expression: str) -> float:
    cleaned = expression.replace("^", "**").strip()
    if not cleaned:
        raise ToolError("Empty expression")
    tree = ast.parse(cleaned, mode="eval")
    return float(_eval_node(tree))


def default_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    def calculate(expression: str) -> dict[str, Any]:
        result = safe_calculate(expression)
        return {"expression": expression, "result": result}

    def current_time(timezone_name: str = "UTC") -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        return {
            "timezone": timezone_name or "UTC",
            "iso": now.isoformat(),
            "unix": int(now.timestamp()),
            "human": now.strftime("%A %d %B %Y %H:%M:%S UTC"),
        }

    def remember(
        key: str,
        value: str,
        category: str = "general",
        source: str = "agent",
        importance: float = 0.5,
        confidence: float = 1.0,
        scope: str = "user",
    ) -> dict[str, Any]:
        stored = ctx.memory.remember(
            key=key,
            value=value,
            category=category,
            source=source,
            importance=importance,
            confidence=confidence,
            scope=scope,
        )
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_created", {"key": stored["key"], "category": stored.get("category"), "scope": stored.get("scope")})
        return {"status": "stored", **stored}

    def recall(key: str = "", query: str = "", scope: str = "") -> dict[str, Any]:
        if key:
            fact = ctx.memory.recall(key)
            if hasattr(ctx, "record_memory_audit"):
                ctx.record_memory_audit("memory_retrieved", {"key": key, "found": bool(fact)})
            if not fact:
                return {"status": "missing", "key": key}
            return {"status": "found", "fact": fact}
        facts = ctx.memory.search_facts(query, scope=scope if scope else None)
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_retrieved", {"query": query, "count": len(facts)})
        return {"status": "search", "facts": facts}

    def forget(key: str) -> dict[str, Any]:
        deleted = ctx.memory.delete_fact(key)
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_deleted", {"key": key, "deleted": deleted})
        return {"status": "deleted" if deleted else "missing", "key": key}

    def list_memory(scope: str = "") -> dict[str, Any]:
        facts = ctx.memory.search_facts("", scope=scope if scope else None, limit=50)
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_retrieved", {"scope": scope or "all", "count": len(facts)})
        return {"facts": facts}

    def plan_tasks(goal: str) -> dict[str, Any]:
        steps = [
            f"Clarify the outcome for: {goal}",
            "Identify constraints, inputs, and success criteria",
            "Break the work into the smallest verifiable steps",
            "Execute the first step and capture evidence",
            "Review, adjust, and continue until the goal is met",
        ]
        created = []
        for step in steps:
            created.append(ctx.memory.add_task(step, notes=goal, status="open"))
        return {"goal": goal, "steps": steps, "tasks": created}

    def list_workspace() -> dict[str, Any]:
        return {"files": ctx.workspace.list_tree()}

    def read_file(path: str) -> dict[str, Any]:
        return ctx.workspace.read_file(path)

    def write_file(path: str, content: str) -> dict[str, Any]:
        return ctx.workspace.write_file(path, content)

    def delete_file(path: str) -> dict[str, Any]:
        return ctx.workspace.delete_path(path)

    def create_file(path: str, content: str = "") -> dict[str, Any]:
        return write_file(path, content)

    def edit_file(path: str, content: str = "") -> dict[str, Any]:
        return write_file(path, content)

    def list_files() -> dict[str, Any]:
        return list_workspace()

    def create_project(kind: str = "webapp") -> dict[str, Any]:
        return scaffold_project(kind)

    def ensure_project(kind: str = "") -> dict[str, Any]:
        if kind:
            return scaffold_project(kind)
        files = [item for item in ctx.workspace.list_tree() if item.get("kind") == "file" and str(item.get("path") or "").startswith("projects/")]
        if not files:
            return {"status": "error", "executed": False, "error": "No project files exist yet. Ask KRYPTON to create a project first."}
        return {"status": "ok", "executed": True, "files": [item.get("path") for item in files[:20]], "message": "Project files are already in the workspace."}

    def run_code(path: str = "main.py", args: str = "") -> dict[str, Any]:
        return run_python(path=path, args=args)

    def run_command(command: str = "") -> dict[str, Any]:
        from ..runtime import attach_execution_state

        cmd = (command or "").strip()
        if not cmd:
            return {"status": "error", "executed": False, "error": "A command is required."}
        result = ctx.workspace.run(cmd, timeout=8.0)
        result["executed"] = True
        result["ok"] = result.get("code") == 0
        return attach_execution_state(result)

    def test_project(path: str = "") -> dict[str, Any]:
        target = (path or "").strip()
        if not target:
            files = [item["path"] for item in ctx.workspace.list_tree() if item.get("kind") == "file" and str(item.get("path") or "").endswith(".py")]
            for candidate in files:
                if str(candidate).startswith("projects/") and str(candidate).endswith(".py"):
                    target = candidate
                    break
            if not target and files:
                target = files[0]
        if not target:
            return {"status": "error", "executed": False, "error": "No Python file is available to test."}
        return run_python(path=target)

    def preview_project(path: str = "") -> dict[str, Any]:
        target = (path or "").strip()
        files = [item["path"] for item in ctx.workspace.list_tree() if item.get("kind") == "file"]
        if not target:
            htmls = [item for item in files if str(item).endswith(".html") and str(item).startswith("projects/")]
            target = htmls[0] if htmls else ""
        if not target:
            return {"status": "error", "previewed": False, "error": "No HTML preview file exists in the workspace."}
        return {"status": "ok", "previewed": True, "path": target, "rendered_in": "Coding Workspace preview"}

    def web_search(query: str, limit: int = 5) -> dict[str, Any]:
        if not ctx.settings.search_enabled:
            return {"status": "disabled", "query": query, "results": []}
        limit = max(1, min(int(limit or 5), 8))
        url = "https://html.duckduckgo.com/html/"
        headers = {"User-Agent": "KRYPTON/1.0"}
        try:
            with httpx.Client(timeout=ctx.settings.request_timeout_seconds, follow_redirects=True, headers=headers) as client:
                response = client.post(url, data={"q": query})
                response.raise_for_status()
        except Exception as exc:
            return {"status": "error", "query": query, "error": str(exc), "results": []}

        titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', response.text, flags=re.I | re.S)
        links = re.findall(r'class="result__a"[^>]*href="([^"]+)"', response.text, flags=re.I)
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|td)>', response.text, flags=re.I | re.S)

        def strip_tags(text: str) -> str:
            clean = re.sub(r"<[^>]+>", " ", text)
            return re.sub(r"\s+", " ", clean).strip()

        def unwrap(href: str) -> str:
            match = re.search(r"uddg=([^&]+)", href)
            if not match:
                return href
            return unquote(match.group(1))

        results = []
        for index in range(min(limit, len(titles), len(links))):
            results.append(
                {
                    "title": strip_tags(titles[index]),
                    "url": unwrap(links[index]),
                    "snippet": strip_tags(snippets[index]) if index < len(snippets) else "",
                }
            )
        return {"status": "ok", "query": query, "results": results}

    def get_news(query: str = "top stories", limit: int = 5) -> dict[str, Any]:
        seen = list(getattr(ctx, "news_seen", []) or [])
        data = fetch_research(query, timeout=ctx.settings.request_timeout_seconds, exclude_seen=seen)
        items = data.get("items") or []
        limit = max(1, min(int(limit or 5), 10))
        chosen = items[:limit]
        news_seen = getattr(ctx, "news_seen", None)
        if news_seen is not None:
            for item in chosen:
                key = article_identity(item)
                if key:
                    news_seen.append(key)
        return {
            "query": query,
            "status": data.get("status", "ok"),
            "items": chosen,
            "count": len(chosen),
            "errors": data.get("errors", []),
            "source_kind": data.get("source_kind") or "trusted-rss",
            "message": data.get("message") or "",
        }

    def read_webpage(url: str) -> dict[str, Any]:
        return fetch_webpage(url, timeout=ctx.settings.request_timeout_seconds)

    def read_article(url: str) -> dict[str, Any]:
        return fetch_article(url, timeout=ctx.settings.request_timeout_seconds)

    def analyze_file(path: str = "", filename: str = "", content: str = "") -> dict[str, Any]:
        from .routing import is_internal_path

        rel = (path or "").strip().lstrip("/")
        if rel and (is_internal_path(rel) or rel.endswith("notes/inbox.md")):
            return {
                "status": "error",
                "path": rel,
                "vision": "missing",
                "error": "That path is not a user attachment. Attach an image and ask about that file.",
                "summary": "No attached image was provided.",
            }
        if path:
            try:
                info = ctx.workspace.read_bytes(path)
            except Exception as exc:
                lower = path.lower()
                if lower.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
                    return {
                        "status": "error",
                        "path": path,
                        "vision": "missing",
                        "error": f"Image file is missing: {exc}",
                        "summary": "The attached image could not be opened.",
                    }
                try:
                    file_info = ctx.workspace.read_file(path)
                except Exception:
                    return {"status": "error", "path": path, "error": str(exc), "summary": "The attached file could not be opened."}
                payload = (file_info.get("content") or "").encode("utf-8", errors="ignore")
                result = analyze_bytes(file_info.get("path") or path, payload, "text/plain")
                result["path"] = path
                return result
            mime = ""
            lower = path.lower()
            if lower.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
                mime = "image/" + ("jpeg" if lower.endswith((".jpg", ".jpeg")) else lower.rsplit(".", 1)[-1])
            payload = info.get("bytes") or b""
            if lower.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")) and not payload:
                return {
                    "status": "error",
                    "path": path,
                    "vision": "invalid",
                    "error": "The image file is empty.",
                    "summary": "The attached image could not be decoded.",
                }
            result = analyze_bytes(filename or path, payload, mime)
            result["path"] = path
            result["attachment_id"] = rel
            if result.get("kind") == "image":
                vision = describe_image_with_cloud(ctx, filename or path, payload, mime)
                if vision:
                    result.update(vision)
                elif not getattr(ctx.settings, "llm_configured", False):
                    result["vision"] = "unavailable"
                    result["summary"] = (
                        f"I loaded `{filename or path}` as an image. "
                        "Cloud AI is not configured, so I cannot describe objects in the photo. "
                        "Open Settings to add a vision-capable model."
                    )
                else:
                    result["vision"] = "unavailable"
                    result["summary"] = (
                        f"I loaded `{filename or path}` as an image. "
                        "Current Gemini model does not support image understanding."
                    )
            return result
        if not (content or "").strip():
            return {
                "status": "error",
                "vision": "missing",
                "error": "No file was attached.",
                "summary": "Attach an image or file first, then ask about it.",
            }
        raw = (content or "").encode("utf-8", errors="ignore")
        return analyze_bytes(filename or "attachment.txt", raw, "")

    def run_python(path: str = "main.py", args: str = "") -> dict[str, Any]:
        import shlex

        from pathlib import Path

        from ..runtime import PYTHON_UNAVAILABLE, attach_execution_state, embedded_android, execute_python_file, which_python

        rel = (path or "main.py").strip().lstrip("/")
        extra: list[str] = []
        raw_args = (args or "").strip()
        if raw_args:
            try:
                extra = shlex.split(raw_args)
            except ValueError:
                extra = [raw_args]
        binary = None if embedded_android() else which_python()
        if binary:
            tokens = [rel, *extra]
            command = " ".join(shlex.quote(token) for token in tokens)
            result = ctx.workspace.run(f"{Path(binary).name} {command}".strip(), timeout=8.0)
            result["path"] = rel
            result["binary"] = binary
            result["ok"] = result.get("code") == 0
            result["executed"] = True
            return attach_execution_state(result)
        result = execute_python_file(ctx.workspace.root, rel, extra, timeout=8.0)
        result["command"] = f"python {rel}"
        if not result.get("executed") and result.get("binary") is None:
            result["stderr"] = result.get("stderr") or PYTHON_UNAVAILABLE
            result["error"] = PYTHON_UNAVAILABLE
        return attach_execution_state(result)

    def scaffold_project(kind: str = "webapp") -> dict[str, Any]:
        key = (kind or "").strip().lower()
        if key == "dark_mode":
            payload = apply_dark_mode(ctx.workspace)
        else:
            payload = build_project(kind)
        written = []
        for rel, body in (payload.get("files") or {}).items():
            ctx.workspace.write_file(rel, body)
            written.append(rel)
        return {
            "status": "created",
            "kind": payload.get("kind"),
            "written": written,
            "entry": payload.get("entry"),
            "preview": payload.get("preview"),
            "backend": payload.get("backend"),
            "procedural": False,
        }

    def clear_memory(scope: str = "") -> dict[str, Any]:
        facts = ctx.memory.search_facts("", scope=scope if scope else None, limit=200)
        deleted = 0
        for fact in facts:
            key = fact.get("key") or ""
            if key and ctx.memory.delete_fact(key):
                deleted += 1
        if hasattr(ctx, "record_memory_audit"):
            ctx.record_memory_audit("memory_cleared", {"scope": scope or "all", "deleted": deleted})
        return {"status": "cleared", "deleted": deleted, "scope": scope or "all"}

    def display_3d_object(name: str, category: str = "model", scale: float = 1.0, color: str = "#5fe0a5", kind: str = "") -> dict[str, Any]:
        clean_name = (name or "object").strip().lower()
        kind_name = (kind or clean_name).strip().lower()
        if " and " in kind_name:
            kind_name = kind_name.split(" and ", 1)[0].strip()
        scene = getattr(ctx, "scene", None)
        if scene is None:
            return {
                "status": "displayed",
                "name": clean_name,
                "category": category or "model",
                "scale": scale,
                "color": color,
                "rendered_in": "3D Workspace / Signal",
            }
        spawned = scene.spawn(
            name=clean_name,
            kind=kind_name,
            category=category or "model",
            scale=scale,
            color=color or "#5fe0a5",
            holographic=True,
            source="procedural",
        )
        scene.remember_into(getattr(ctx, "memory", None))
        return {
            "status": "displayed",
            "name": clean_name,
            "category": category or "model",
            "scale": scale,
            "color": color,
            "rendered_in": "3D Workspace / Signal",
            "object_id": spawned.get("id"),
            "kind": spawned.get("kind"),
            "source": spawned.get("source") or "procedural",
            "fallback": bool((spawned.get("asset") or {}).get("fallback")),
            "imported": spawned.get("source") == "imported",
            "holographic": True,
            "scene": spawned.get("scene"),
            "selected_id": spawned.get("id"),
        }

    def edit_3d_scene(
        op: str,
        target: str = "",
        part: str = "",
        degrees: float | None = None,
        axis: str = "y",
        direction: str = "",
        factor: float | None = None,
        color: str = "",
        material: str = "",
        glow: float | None = None,
        style: str = "",
        animation: str = "",
        speed: float = 1.0,
        view: str = "",
        visible: bool | None = None,
        add: bool = False,
        animated: bool | None = None,
        count: int | None = None,
        beside: str = "",
        relation: str = "",
        zoom: str = "",
    ) -> dict[str, Any]:
        scene = getattr(ctx, "scene", None)
        if scene is None:
            raise ToolError("3D workspace is not available in this runtime")
        kwargs: dict[str, Any] = {}
        if target:
            kwargs["target"] = target
        if part:
            kwargs["part"] = part
        if degrees is not None:
            kwargs["degrees"] = degrees
        if axis and op in {"rotate", "animate"}:
            kwargs["axis"] = axis
        if direction:
            kwargs["direction"] = direction
        if factor is not None:
            kwargs["factor"] = factor
        if color:
            kwargs["color"] = color
        if material:
            kwargs["material"] = material
        if glow is not None:
            kwargs["glow"] = glow
        if style:
            kwargs["style"] = style
        if animation:
            kwargs["animation"] = animation
        if speed is not None and op == "animate":
            kwargs["speed"] = speed
        if view:
            kwargs["view"] = view
        if visible is not None:
            kwargs["visible"] = visible
        if add:
            kwargs["add"] = True
        if animated is not None:
            kwargs["animated"] = animated
        if count is not None:
            kwargs["count"] = count
        if beside:
            kwargs["beside"] = beside
        if relation:
            kwargs["relation"] = relation
        if zoom:
            kwargs["zoom"] = zoom
        result = scene.edit(op, **kwargs)
        scene.remember_into(getattr(ctx, "memory", None))
        result["rendered_in"] = "3D Workspace / Signal"
        return result

    def search_3d_asset(query: str, limit: int = 5) -> dict[str, Any]:
        scene = getattr(ctx, "scene", None)
        payload = search_3d_assets(query, search_enabled=ctx.settings.search_enabled, web_search=web_search)
        if scene is not None:
            scene.last_search = payload
        return payload

    def import_3d_asset(name: str = "", url: str = "", kind: str = "") -> dict[str, Any]:
        scene = getattr(ctx, "scene", None)
        if scene is None:
            raise ToolError("3D workspace is not available in this runtime")
        asset_url = (url or "").strip()
        if not asset_url and scene.last_search:
            hits = scene.last_search.get("hits") or []
            if hits:
                asset_url = str(hits[0].get("url") or "")
        result = scene.import_asset(asset_url, name=name or kind or "model", kind=kind or name, timeout=ctx.settings.request_timeout_seconds)
        scene.remember_into(getattr(ctx, "memory", None))
        result["rendered_in"] = "3D Workspace / Signal"
        return result

    def run_scene_code(code: str = "", kind: str = "") -> dict[str, Any]:
        scene = getattr(ctx, "scene", None)
        if scene is None:
            raise ToolError("3D workspace is not available in this runtime")
        source = (code or "").strip() or generate_scene_code(kind or "galaxy")
        result = scene.run_code(source, kind_hint=kind or None)
        scene.remember_into(getattr(ctx, "memory", None))
        result["rendered_in"] = "3D Workspace / Signal"
        result["kind"] = kind or (result.get("selected") or {}).get("kind")
        return result

    registry.register(
        ToolSpec(
            name="get_news",
            description="Fetch latest news headlines, sources, dates, and summaries for a topic or query.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "News topic or search term"},
                    "limit": {"type": "integer", "description": "Maximum number of news items (1-10)"},
                },
                "required": ["query"],
            },
            handler=get_news,
        )
    )
    registry.register(
        ToolSpec(
            name="display_3d_object",
            description="Request or display a 3D object/model or procedural shape in the 3D workspace.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name or type of 3D object (e.g. train, robot, cube, sphere, car, tree, building)"},
                    "kind": {"type": "string", "description": "Canonical object kind. Use a single kind, never a compound name."},
                    "category": {"type": "string", "description": "Category or kind of model"},
                    "scale": {"type": "number", "description": "Scale of the object"},
                    "color": {"type": "string", "description": "Hex color code"},
                },
                "required": ["name"],
            },
            handler=display_3d_object,
        )
    )
    registry.register(
        ToolSpec(
            name="edit_3d_scene",
            description="Modify the current holographic 3D scene: transform, material, parts, animation, camera, isolate, delete, duplicate, or group.",
            parameters={
                "type": "object",
                "properties": {
                    "op": {"type": "string", "description": "spawn, rotate, move, scale, color, material, glow, style, part, delete, duplicate, group, isolate, animate, camera, select, place, hide, show"},
                    "target": {"type": "string"},
                    "part": {"type": "string"},
                    "degrees": {"type": "number"},
                    "axis": {"type": "string"},
                    "direction": {"type": "string"},
                    "factor": {"type": "number"},
                    "color": {"type": "string"},
                    "material": {"type": "string"},
                    "glow": {"type": "number"},
                    "style": {"type": "string"},
                    "animation": {"type": "string"},
                    "speed": {"type": "number"},
                    "view": {"type": "string"},
                    "visible": {"type": "boolean"},
                    "add": {"type": "boolean"},
                    "animated": {"type": "boolean"},
                    "count": {"type": "integer"},
                    "beside": {"type": "string"},
                    "relation": {"type": "string"},
                    "zoom": {"type": "string"},
                },
                "required": ["op"],
            },
            handler=edit_3d_scene,
        )
    )
    registry.register(
        ToolSpec(
            name="search_3d_asset",
            description="Search public web results for a compatible GLB/GLTF 3D asset. Does not download or execute code. Falls back to procedural models when nothing usable is found.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
            handler=search_3d_asset,
        )
    )
    registry.register(
        ToolSpec(
            name="import_3d_asset",
            description="Import a GLB/GLTF URL into the 3D workspace after validation. On failure, create a procedural holographic approximation and report the fallback.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "url": {"type": "string"},
                    "kind": {"type": "string"},
                },
            },
            handler=import_3d_asset,
        )
    )
    registry.register(
        ToolSpec(
            name="run_scene_code",
            description="Validate and run restricted 3D scene DSL/code to create or modify the holographic workspace without requiring the user to copy/paste.",
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string"},
                    "kind": {"type": "string"},
                },
            },
            handler=run_scene_code,
        )
    )
    registry.register(
        ToolSpec(
            name="calculate",
            description="Evaluate a safe arithmetic expression. Supports + - * / // % ** and parentheses.",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
            handler=calculate,
        )
    )
    registry.register(
        ToolSpec(
            name="current_time",
            description="Return the current UTC time.",
            parameters={
                "type": "object",
                "properties": {"timezone_name": {"type": "string"}},
            },
            handler=current_time,
        )
    )
    registry.register(
        ToolSpec(
            name="remember",
            description="Store a structured long-term memory record as a key/value pair with category, scope, and metadata.",
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "value": {"type": "string"},
                    "category": {"type": "string"},
                    "source": {"type": "string"},
                    "importance": {"type": "number"},
                    "confidence": {"type": "number"},
                    "scope": {"type": "string"},
                },
                "required": ["key", "value"],
            },
            handler=remember,
        )
    )
    registry.register(
        ToolSpec(
            name="recall",
            description="Recall a stored fact by key, or search memory if only query is provided.",
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "query": {"type": "string"},
                    "scope": {"type": "string"},
                },
            },
            handler=recall,
        )
    )
    registry.register(
        ToolSpec(
            name="forget",
            description="Delete a stored memory fact by key.",
            parameters={
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
            handler=forget,
        )
    )
    registry.register(
        ToolSpec(
            name="list_memory",
            description="List stored long-term memory facts.",
            parameters={
                "type": "object",
                "properties": {
                    "scope": {"type": "string"},
                },
            },
            handler=list_memory,
        )
    )
    registry.register(
        ToolSpec(
            name="plan_tasks",
            description="Turn a goal into a short executable task plan.",
            parameters={
                "type": "object",
                "properties": {"goal": {"type": "string"}},
                "required": ["goal"],
            },
            handler=plan_tasks,
        )
    )
    registry.register(
        ToolSpec(
            name="web_search",
            description="Search the public web and return titles, URLs, and snippets.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
            handler=web_search,
            timeout_seconds=20.0,
        )
    )
    registry.register(
        ToolSpec(
            name="read_webpage",
            description="Open an accessible http(s) page, extract readable text, and return a summary. Does not invent content if the page cannot be read.",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
            handler=read_webpage,
            timeout_seconds=20.0,
        )
    )
    registry.register(
        ToolSpec(
            name="read_article",
            description="Fetch an article URL and summarize the accessible text honestly.",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
            handler=read_article,
            timeout_seconds=20.0,
        )
    )
    registry.register(
        ToolSpec(
            name="analyze_file",
            description="Analyze a workspace file or attached text/CSV/JSON/PDF. Does not invent image contents.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "filename": {"type": "string"},
                    "content": {"type": "string"},
                },
            },
            handler=analyze_file,
        )
    )
    registry.register(
        ToolSpec(
            name="scaffold_project",
            description="Create a coherent frontend (and optional local API) project in the workspace: calculator, landing, portfolio, dashboard, webapp, or api.",
            parameters={
                "type": "object",
                "properties": {"kind": {"type": "string"}},
                "required": ["kind"],
            },
            handler=scaffold_project,
        )
    )
    registry.register(
        ToolSpec(
            name="run_python",
            description="Run a Python file inside the sandboxed workspace. No device filesystem access.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "args": {"type": "string"},
                },
            },
            handler=run_python,
            timeout_seconds=10.0,
        )
    )
    registry.register(
        ToolSpec(
            name="clear_memory",
            description="Clear stored memories, optionally limited to a scope.",
            parameters={
                "type": "object",
                "properties": {"scope": {"type": "string"}},
            },
            handler=clear_memory,
        )
    )
    registry.register(
        ToolSpec(
            name="list_workspace",
            description="List files in the personal coding workspace.",
            parameters={"type": "object", "properties": {}},
            handler=list_workspace,
        )
    )
    registry.register(
        ToolSpec(
            name="read_file",
            description="Read a text file from the personal workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=read_file,
        )
    )
    registry.register(
        ToolSpec(
            name="write_file",
            description="Write a text file in the personal workspace. Requires user approval.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
            handler=write_file,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="delete_file",
            description="Delete a workspace file or empty folder. Requires user approval.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=delete_file,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="create_project",
            description="Create a real coding project in the workspace (calculator, python_calculator, webapp, api, landing, portfolio, dashboard).",
            parameters={"type": "object", "properties": {"kind": {"type": "string"}}, "required": ["kind"]},
            handler=create_project,
        )
    )
    registry.register(
        ToolSpec(
            name="create_file",
            description="Create a text file in the personal workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path"],
            },
            handler=create_file,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="edit_file",
            description="Replace the contents of a workspace file.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path"],
            },
            handler=edit_file,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="list_files",
            description="List files in the personal coding workspace.",
            parameters={"type": "object", "properties": {}},
            handler=list_files,
        )
    )
    registry.register(
        ToolSpec(
            name="run_code",
            description="Run a Python file inside the sandboxed workspace.",
            parameters={"type": "object", "properties": {"path": {"type": "string"}, "args": {"type": "string"}}},
            handler=run_code,
            timeout_seconds=10.0,
        )
    )
    registry.register(
        ToolSpec(
            name="run_command",
            description="Run an allowed sandbox command (python, ls, pwd, cat, head, wc, pytest, git).",
            parameters={"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]},
            handler=run_command,
            timeout_seconds=10.0,
        )
    )
    registry.register(
        ToolSpec(
            name="test_project",
            description="Run the current project Python file and return stdout/stderr.",
            parameters={"type": "object", "properties": {"path": {"type": "string"}}},
            handler=test_project,
            timeout_seconds=10.0,
        )
    )
    registry.register(
        ToolSpec(
            name="preview_project",
            description="Select an HTML file for live preview in Coding Workspace.",
            parameters={"type": "object", "properties": {"path": {"type": "string"}}},
            handler=preview_project,
        )
    )
    registry.register(
        ToolSpec(
            name="build_project",
            description="Ensure a project exists in the workspace. Creates one when kind is provided.",
            parameters={"type": "object", "properties": {"kind": {"type": "string"}}},
            handler=ensure_project,
        )
    )

    android = getattr(ctx, "android", None)

    def device_control(capability: str, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        if android is None:
            raise ToolError("Android device control is not available in this runtime")
        return android.control(capability, on=on, percent=percent, mode=mode)

    def open_settings(panel: str = "settings") -> dict[str, Any]:
        if android is None:
            raise ToolError("Android device control is not available in this runtime")
        return android.open_settings(panel)

    def open_app(name: str = "", package: str = "") -> dict[str, Any]:
        if android is None:
            raise ToolError("Android device control is not available in this runtime")
        return android.open_app(name=name, package=package)

    def open_url(url: str) -> dict[str, Any]:
        if android is None:
            raise ToolError("Android device control is not available in this runtime")
        return android.open_url(url)

    def device_status() -> dict[str, Any]:
        if android is None:
            raise ToolError("Android device control is not available in this runtime")
        return android.device_status()

    def deny_sensitive_action(reason: str = "") -> dict[str, Any]:
        if android is None:
            return {
                "status": "denied",
                "executed": False,
                "reason": reason or "Sensitive device action refused.",
            }
        return android.deny_sensitive(reason)

    registry.register(
        ToolSpec(
            name="device_control",
            description=(
                "Control Android device hardware when the user granted permission: flashlight, "
                "volume, brightness. Wi-Fi, Bluetooth, and hotspot open official Settings panels "
                "instead of silent toggles."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "capability": {
                        "type": "string",
                        "description": "flashlight, volume, brightness, wifi, bluetooth, or hotspot",
                    },
                    "on": {"type": "boolean", "description": "Requested on/off state"},
                    "percent": {"type": "integer", "description": "0-100 for volume or brightness"},
                    "mode": {"type": "string", "description": "Use toggle for flashlight"},
                },
                "required": ["capability"],
            },
            handler=device_control,
        )
    )
    registry.register(
        ToolSpec(
            name="open_settings",
            description="Open an official Android Settings panel (Wi-Fi, Bluetooth, tethering, display, etc.).",
            parameters={
                "type": "object",
                "properties": {"panel": {"type": "string"}},
            },
            handler=open_settings,
        )
    )
    registry.register(
        ToolSpec(
            name="open_app",
            description="Open an installed Android app by name or package. Falls back to a website if the app is missing.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "package": {"type": "string"},
                },
            },
            handler=open_app,
        )
    )
    registry.register(
        ToolSpec(
            name="open_url",
            description="Open an http(s) URL in the device browser. Does not browse, click, or submit forms autonomously.",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
            handler=open_url,
        )
    )
    registry.register(
        ToolSpec(
            name="device_status",
            description="Read basic permitted Android device information and current control state.",
            parameters={"type": "object", "properties": {}},
            handler=device_status,
        )
    )
    registry.register(
        ToolSpec(
            name="deny_sensitive_action",
            description="Refuse dangerous, irreversible, financial, account-security, or privacy-sensitive device actions.",
            parameters={
                "type": "object",
                "properties": {"reason": {"type": "string"}},
            },
            handler=deny_sensitive_action,
        )
    )
