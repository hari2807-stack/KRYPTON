"""In-process stdlib HTTP host for the KRYPTON APK.

Desktop still uses FastAPI/uvicorn. The Android APK must not require a separately
running Python process, so this server runs inside the app (Chaquopy thread or
foreground Service) and serves the bundled frontend plus the agent JSON API.
"""

from __future__ import annotations

import json
import mimetypes
import os
import posixpath
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .agent.stream import iter_sse
from .config import Settings
from .http_api import ApiError, KryptonApi, frontend_dir


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, default=str).encode("utf-8")


def _query_int(params: dict[str, list[str]], name: str, default: int) -> int:
    raw = (params.get(name) or [""])[0]
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _query_opt(params: dict[str, list[str]], name: str) -> str | None:
    raw = (params.get(name) or [None])[0]
    return raw if raw not in {None, ""} else None


class _Handler(BaseHTTPRequestHandler):
    server_version = "KryptonEmbedded/21"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _api(self) -> KryptonApi:
        return self.server.api  # type: ignore[attr-defined]

    def _frontend(self) -> Path:
        return self.server.frontend  # type: ignore[attr-defined]

    def _send(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,PATCH,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        self._send(status, _json_bytes(payload), "application/json; charset=utf-8")

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ApiError(400, f"Invalid JSON: {exc}") from exc
        return data if isinstance(data, dict) else {}

    def _serve_static(self, rel: str) -> None:
        root = self._frontend().resolve()
        if not root.exists():
            self._send_json(404, {"detail": "Frontend assets are not bundled."})
            return
        requested = unquote(rel).split("?", 1)[0]
        if requested in {"", "/"}:
            target = root / "index.html"
        else:
            cleaned = posixpath.normpath(requested.lstrip("/"))
            if cleaned.startswith("assets/"):
                cleaned = cleaned[len("assets/") :]
            target = (root / cleaned).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                self._send_json(403, {"detail": "Invalid path"})
                return
        if not target.is_file():
            self._send_json(404, {"detail": "Not found"})
            return
        mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix == ".js":
            mime = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            mime = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            mime = "text/html; charset=utf-8"
        elif target.suffix == ".svg":
            mime = "image/svg+xml"
        data = target.read_bytes()
        extra = {"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"} if target.suffix in {".html", ".js", ".css"} else None
        self._send(200, data, mime, extra)

    def _send_sse(self, iterator) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        for chunk in iterator:
            self.wfile.write(chunk.encode("utf-8"))
            self.wfile.flush()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, b"", "text/plain")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        params = parse_qs(parsed.query)
        api = self._api()
        try:
            handled = self._route(method, path, params, api)
            if handled is False:
                if method in {"GET", "HEAD"}:
                    self._serve_static(path)
                else:
                    self._send_json(404, {"detail": "Not found"})
        except ApiError as exc:
            self._send_json(exc.status_code, {"detail": exc.detail})
        except Exception as exc:
            self._send_json(500, {"detail": str(exc)})

    def _route(self, method: str, path: str, params: dict[str, list[str]], api: KryptonApi) -> bool:
        def match(pattern: str) -> re.Match[str] | None:
            return re.fullmatch(pattern, path)

        if method == "GET" and path in {"/health", "/api/health"}:
            self._send_json(200, api.health())
            return True
        if method == "GET" and path == "/api/config":
            self._send_json(200, api.public_config())
            return True
        if method == "GET" and path == "/api/status":
            self._send_json(200, api.system_status())
            return True
        if method == "GET" and path == "/api/policy":
            self._send_json(200, api.get_policy())
            return True
        if method == "GET" and path == "/api/policy/audit":
            self._send_json(200, api.get_policy_audit(_query_int(params, "limit", 50)))
            return True
        if method in {"PUT", "PATCH"} and path == "/api/policy":
            self._send_json(200, api.update_policy(self._read_json()))
            return True
        if method == "GET" and path == "/api/tools":
            self._send_json(200, api.list_tools())
            return True
        if method == "GET" and path == "/api/tools/health":
            self._send_json(200, api.tools_health(_query_opt(params, "name")))
            return True
        found = match(r"/api/tools/([^/]+)/reset")
        if method == "POST" and found:
            self._send_json(200, api.reset_tool_circuit(unquote(found.group(1))))
            return True
        if method == "GET" and path == "/api/sessions":
            self._send_json(200, api.list_sessions())
            return True
        if method == "POST" and path == "/api/sessions":
            body = self._read_json()
            self._send_json(200, api.create_session(body.get("title")))
            return True
        found = match(r"/api/sessions/([^/]+)/messages")
        if method == "GET" and found:
            self._send_json(200, api.session_messages(unquote(found.group(1))))
            return True
        found = match(r"/api/sessions/([^/]+)/execution")
        if method == "GET" and found:
            self._send_json(200, api.session_execution(unquote(found.group(1))))
            return True
        found = match(r"/api/sessions/([^/]+)")
        if method == "PATCH" and found:
            self._send_json(200, api.rename_session(unquote(found.group(1)), self._read_json().get("title") or ""))
            return True
        if method == "DELETE" and found:
            self._send_json(200, api.delete_session(unquote(found.group(1))))
            return True
        if method == "GET" and path == "/api/memory/audit":
            self._send_json(200, api.get_memory_audit(_query_int(params, "limit", 50)))
            return True
        if method == "GET" and path == "/api/memory":
            self._send_json(
                200,
                api.list_memory(
                    q=params.get("q", [""])[0],
                    session_id=_query_opt(params, "session_id"),
                    scope=_query_opt(params, "scope"),
                    category=_query_opt(params, "category"),
                ),
            )
            return True
        if method == "POST" and path == "/api/memory":
            self._send_json(200, api.add_memory(self._read_json()))
            return True
        found = match(r"/api/memory/([^/]+)")
        if method == "GET" and found:
            self._send_json(200, api.get_memory(unquote(found.group(1))))
            return True
        if method == "PATCH" and found:
            self._send_json(200, api.update_memory(unquote(found.group(1)), self._read_json()))
            return True
        if method == "DELETE" and found:
            self._send_json(200, api.delete_memory(unquote(found.group(1))))
            return True
        if method == "GET" and path == "/api/operator":
            self._send_json(200, api.operator())
            return True
        if method == "GET" and path == "/api/suggestions":
            self._send_json(200, api.suggestions())
            return True
        if method == "GET" and path == "/api/approvals":
            self._send_json(200, api.approval_queue())
            return True
        if method == "GET" and path == "/api/jobs":
            self._send_json(200, api.list_jobs(_query_int(params, "limit", 40)))
            return True
        if method == "POST" and path == "/api/jobs":
            self._send_json(200, api.create_job(self._read_json()))
            return True
        found = match(r"/api/jobs/([^/]+)/start")
        if method == "POST" and found:
            self._send_json(200, api.start_job(unquote(found.group(1)), self._read_json()))
            return True
        found = match(r"/api/jobs/([^/]+)")
        if method == "PATCH" and found:
            self._send_json(200, api.patch_job(unquote(found.group(1)), self._read_json()))
            return True
        if method == "GET" and path == "/api/tasks":
            self._send_json(200, api.list_tasks())
            return True
        if method == "POST" and path == "/api/tasks":
            self._send_json(200, api.create_task(self._read_json()))
            return True
        found = match(r"/api/tasks/([^/]+)")
        if method == "PATCH" and found:
            self._send_json(200, api.patch_task(unquote(found.group(1)), self._read_json()))
            return True
        if method == "DELETE" and found:
            self._send_json(200, api.remove_task(unquote(found.group(1))))
            return True
        if method == "GET" and path == "/api/activity":
            self._send_json(200, api.list_activity())
            return True
        if method == "GET" and path == "/api/workspace/files":
            self._send_json(200, api.workspace_files())
            return True
        if method == "GET" and path == "/api/workspace/file":
            self._send_json(200, api.workspace_read(params.get("path", [""])[0]))
            return True
        if method == "PUT" and path == "/api/workspace/file":
            body = self._read_json()
            self._send_json(200, api.workspace_write(body.get("path") or "", body.get("content") or ""))
            return True
        if method == "POST" and path == "/api/workspace/mkdir":
            self._send_json(200, api.workspace_mkdir((self._read_json().get("path") or "")))
            return True
        if method == "DELETE" and path == "/api/workspace/file":
            self._send_json(200, api.workspace_delete(params.get("path", [""])[0]))
            return True
        if method == "POST" and path == "/api/workspace/terminal":
            self._send_json(200, api.workspace_terminal(self._read_json().get("command") or ""))
            return True
        if method == "GET" and path == "/api/news":
            self._send_json(200, api.news(params.get("q", ["artificial intelligence"])[0]))
            return True
        if method == "POST" and path == "/api/news/read":
            body = self._read_json()
            self._send_json(200, api.read_article(body.get("url") or "", body.get("index")))
            return True
        if method == "POST" and path == "/api/attachments":
            self._send_json(200, api.ingest_attachment(self._read_json()))
            return True
        if method == "GET" and path == "/api/workspace/preview":
            self._send_json(200, api.workspace_preview(params.get("path", [""])[0]))
            return True
        if method == "GET" and path == "/api/settings":
            self._send_json(200, api.get_settings())
            return True
        if method == "PUT" and path == "/api/settings":
            self._send_json(200, api.update_settings(self._read_json()))
            return True
        if method == "GET" and path == "/api/android":
            self._send_json(200, api.android_status())
            return True
        if method == "POST" and path == "/api/android/permissions":
            body = self._read_json()
            self._send_json(200, api.android_permissions(body.get("permission") or "", bool(body.get("granted", True))))
            return True
        if method == "GET" and path == "/api/scene":
            self._send_json(200, api.scene_status())
            return True
        if method == "POST" and path == "/api/scene/select":
            self._send_json(200, api.scene_select(self._read_json().get("target") or ""))
            return True
        if method == "POST" and path == "/api/scene/clear":
            self._send_json(200, api.scene_clear())
            return True
        if method == "POST" and path == "/api/chat":
            body = self._read_json()
            self._send_json(
                200,
                api.chat(
                    body.get("message") or "",
                    session_id=body.get("session_id"),
                    policy=body.get("policy"),
                    source=body.get("source"),
                    modality=body.get("modality"),
                    attachments=body.get("attachments"),
                ),
            )
            return True
        if method == "POST" and path == "/api/chat/stream":
            body = self._read_json()
            message = (body.get("message") or "").strip()
            attachments = body.get("attachments") or []
            if attachments:
                composed = api.chat  # reuse prepend via a local copy
                extras = []
                from .agent.attachments import from_client

                for item in attachments:
                    parsed = from_client(item)
                    if parsed.get("text"):
                        extras.append(f"[Attached {parsed.get('name')}]\n{parsed.get('text')[:6000]}")
                    elif parsed.get("message"):
                        extras.append(parsed["message"])
                if extras:
                    message = (message + "\n\n" + "\n\n".join(extras)).strip()
            if not message:
                raise ApiError(400, "Message is required")
            self._send_sse(
                iter_sse(
                    lambda emit: api.agent.dispatcher.dispatch(
                        message,
                        source=body.get("source") or "typed",
                        session_id=body.get("session_id"),
                        policy=body.get("policy"),
                        modality=body.get("modality"),
                        on_event=emit,
                    )
                )
            )
            return True
        if method == "POST" and path == "/api/dispatch":
            body = self._read_json()
            self._send_json(
                200,
                api.unified_dispatch(
                    body.get("message") or "",
                    session_id=body.get("session_id"),
                    policy=body.get("policy"),
                    source=body.get("source") or "typed",
                    modality=body.get("modality"),
                ),
            )
            return True
        if method == "GET" and path == "/api/dispatch":
            self._send_json(200, api.list_dispatches(_query_int(params, "limit", 20)))
            return True
        if method == "GET" and path == "/api/diagnostics":
            self._send_json(200, api.diagnostics())
            return True
        if method == "GET" and path == "/api/resilience":
            self._send_json(200, api.resilience_status())
            return True
        found = match(r"/api/resilience/([^/]+)/reset")
        if method == "POST" and found:
            self._send_json(200, api.reset_subsystem(unquote(found.group(1))))
            return True
        if method == "POST" and path == "/api/system/checkpoint/export":
            self._send_json(200, api.export_checkpoint(self._read_json()))
            return True
        if method == "POST" and path == "/api/system/checkpoint/import":
            self._send_json(200, api.import_checkpoint(self._read_json()))
            return True
        if method == "GET" and path == "/api/executions":
            self._send_json(200, api.list_executions(_query_int(params, "limit", 40)))
            return True
        found = match(r"/api/executions/([^/]+)/events")
        if method == "GET" and found:
            limit_raw = _query_opt(params, "limit")
            limit = int(limit_raw) if limit_raw else None
            self._send_json(200, api.execution_events(unquote(found.group(1)), after=_query_int(params, "after", 0), limit=limit))
            return True
        found = match(r"/api/executions/([^/]+)/approval/stream")
        if method == "POST" and found:
            execution_id = unquote(found.group(1))
            execution = api.ctx.memory.get_execution(execution_id)
            if not execution:
                raise ApiError(404, "Execution not found")
            if execution["status"] != "awaiting_approval" or not execution.get("pending"):
                raise ApiError(400, "Execution is not waiting for approval")
            approved = bool(self._read_json().get("approved", True))
            self._send_sse(iter_sse(lambda emit: api.agent.resolve_approval(execution_id, approved, on_event=emit)))
            return True
        found = match(r"/api/executions/([^/]+)/approval")
        if method == "POST" and found:
            self._send_json(200, api.resolve_execution(unquote(found.group(1)), bool(self._read_json().get("approved", True))))
            return True
        found = match(r"/api/executions/([^/]+)/cancel")
        if method == "POST" and found:
            self._send_json(200, api.cancel_execution(unquote(found.group(1))))
            return True
        found = match(r"/api/executions/([^/]+)/retry/stream")
        if method == "POST" and found:
            execution_id = unquote(found.group(1))
            if not api.ctx.memory.get_execution(execution_id):
                raise ApiError(404, "Execution not found")
            body = self._read_json()
            self._send_sse(
                iter_sse(
                    lambda emit: api.agent.retry_step(
                        execution_id,
                        step_index=body.get("step_index"),
                        tool=body.get("tool"),
                        on_event=emit,
                    )
                )
            )
            return True
        found = match(r"/api/executions/([^/]+)/retry")
        if method == "POST" and found:
            body = self._read_json()
            self._send_json(200, api.retry_execution(unquote(found.group(1)), step_index=body.get("step_index"), tool=body.get("tool")))
            return True
        found = match(r"/api/executions/([^/]+)")
        if method == "GET" and found:
            self._send_json(200, api.get_execution(unquote(found.group(1))))
            return True
        if method in {"GET", "HEAD"} and path in {"/favicon.svg", "/favicon.ico"}:
            self._serve_static("/favicon.svg")
            return True
        return False


class EmbeddedServer(ThreadingHTTPServer):
    def __init__(self, host: str, port: int, api: KryptonApi, frontend: Path) -> None:
        super().__init__((host, port), _Handler)
        self.api = api
        self.frontend = frontend


def create_embedded_api(settings: Settings | None = None) -> KryptonApi:
    os.environ.setdefault("KRYPTON_EMBEDDED", "1")
    api = KryptonApi(settings)
    api.embedded = True
    return api


def serve(host: str = "127.0.0.1", port: int = 8000, settings: Settings | None = None, frontend: Path | None = None) -> EmbeddedServer:
    api = create_embedded_api(settings)
    httpd = EmbeddedServer(host, port, api, frontend or frontend_dir())
    httpd.serve_forever()
    return httpd


def serve_in_thread(host: str = "127.0.0.1", port: int = 8000, settings: Settings | None = None, frontend: Path | None = None) -> tuple[EmbeddedServer, threading.Thread]:
    api = create_embedded_api(settings)
    httpd = EmbeddedServer(host, port, api, frontend or frontend_dir())
    thread = threading.Thread(target=httpd.serve_forever, name="krypton-embedded", daemon=True)
    thread.start()
    return httpd, thread
