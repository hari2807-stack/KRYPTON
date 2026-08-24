"""Unified multi-modal dispatch for KRYPTON Phase 18.

Routes typed, voice, UI, job, and API inputs through one pipeline:

    INPUT → classify(source, modality) → AGENT → TOOLS/WEB/CODING/MEMORY
          → RESULT → telemetry + optional voice
"""

from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from typing import TYPE_CHECKING, Any, Callable

from .events import sanitize_secret_content
from .resilience import retry_call, subsystem_for_tool

DISPATCH_TIMEOUT_SECONDS = 90.0

if TYPE_CHECKING:
    from .core import KryptonAgent

MODALITIES = ("text", "voice", "code", "news", "visual_3d", "memory", "job", "system", "device")
SOURCES = ("typed", "voice", "ui", "job", "api")

_JOB_RE = re.compile(r"\b(remind me|continue later|watch)\b", re.I)
_NEWS_RE = re.compile(r"\b(news|headlines)\b", re.I)
_VISUAL_RE = re.compile(
    r"\b(3d|three[- ]dimensional|hologram|holographic|glb|gltf)\b|"
    r"\b(show|display|render|spawn|view|bring|create|make|build)\b.{0,40}\b(train|car|cube|sphere|pyramid|cylinder|torus|robot|building|tree|airplane|boat|model|mesh|object|earth|dna|galaxy|engine|solar|rocket|house|motorcycle|turbine|jet|phone|chair|dinosaur|spaceship|machine|dino|turbine)\b|"
    r"\b(rotate it|move it|make it glow|make it metallic|twice as large|front view|moving wheels|engine separately|current simulation)\b|"
    r"\b(particle simulation|particle galaxy|solar system|dna model)\b",
    re.I,
)
_CODE_RE = re.compile(
    r"\b(create|make|generate|modify|update|edit|explain|fix)\b.{0,40}\b(file|code|python|javascript|error|bug)\b|"
    r"\b(write|save|create file|read file|delete file|open file|list files|list workspace)\b|"
    r"\b\w+\.(py|js|ts|md|json|html|css|txt|sh)\b",
    re.I,
)
_MEMORY_RE = re.compile(r"\b(remember|recall|forget|list memory|what do you know|what is my|what's my)\b", re.I)
_SYSTEM_RE = re.compile(r"\b(diagnostics?|telemetry|resilience|heartbeat|subsystem|system status|health check)\b", re.I)
_DEVICE_RE = re.compile(
    r"\b(flashlight|torch|hotspot|tethering|bluetooth|device status|device info|phone status)\b|"
    r"\b(volume|brightness|wi-?fi)\b|"
    r"\bopen\b.{0,40}\b(settings|youtube|github|chrome|browser|maps|gmail)\b|"
    r"https?://|\bwww\.",
    re.I,
)


def classify_modality(message: str, source: str = "typed") -> str:
    text = (message or "").strip()
    lower = text.lower()
    if not text:
        return "voice" if source == "voice" else "text"
    if _JOB_RE.search(lower):
        return "job"
    if _NEWS_RE.search(lower):
        return "news"
    if _VISUAL_RE.search(lower):
        return "visual_3d"
    if _CODE_RE.search(lower) and not re.fullmatch(r"[\d\.\s\+\-\*\/\%\^\(\)]+", text):
        return "code"
    if _MEMORY_RE.search(lower):
        return "memory"
    if _DEVICE_RE.search(lower):
        return "device"
    if _SYSTEM_RE.search(lower):
        return "system"
    if source == "voice":
        return "voice"
    return "text"


def normalize_source(source: str | None) -> str:
    value = (source or "typed").strip().lower()
    return value if value in SOURCES else "typed"


class MultimodalDispatcher:
    def __init__(self, agent: KryptonAgent) -> None:
        self.agent = agent
        self.ctx = agent.ctx
        self._lock = threading.Lock()
        self._seq = 0

    def dispatch(
        self,
        message: str,
        *,
        source: str = "typed",
        session_id: str | None = None,
        policy: dict[str, Any] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        modality: str | None = None,
        retry_attempts: int = 1,
    ) -> dict[str, Any]:
        source = normalize_source(source)
        modality = modality if modality in MODALITIES else classify_modality(message, source)
        self.agent._dispatch_source = source
        self.agent._dispatch_modality = modality

        def _run() -> dict[str, Any]:
            return self.agent.run(session_id, message, on_event=on_event, policy=policy)

        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="krypton-dispatch")
        try:
            future = pool.submit(
                retry_call, _run, attempts=max(1, int(retry_attempts)), retry_on=(TimeoutError, ConnectionError)
            )
            result = future.result(timeout=DISPATCH_TIMEOUT_SECONDS)
        except FutureTimeoutError as exc:
            timeout = TimeoutError(
                f"KRYPTON timed out after {int(DISPATCH_TIMEOUT_SECONDS)} seconds while thinking. "
                "The request was cancelled instead of staying in THINKING."
            )
            timeout.__cause__ = exc
            record = self._failure_record(message, source, modality, timeout)
            return {
                "reply": sanitize_secret_content(str(timeout)),
                "mode": "error",
                "tool_calls": [],
                "error": str(timeout),
                "execution": None,
                "session": None,
                "dispatch": record,
            }
        except Exception as exc:
            record = self._failure_record(message, source, modality, exc)
            return {
                "reply": f"KRYPTON dispatch failed: {sanitize_secret_content(str(exc))}",
                "mode": "error",
                "tool_calls": [],
                "error": str(exc),
                "execution": None,
                "session": None,
                "dispatch": record,
            }
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return result

    def observe(
        self,
        message: str,
        result: dict[str, Any],
        *,
        source: str = "typed",
        modality: str | None = None,
        started_at: float | None = None,
    ) -> dict[str, Any]:
        source = normalize_source(source)
        modality = modality if modality in MODALITIES else classify_modality(message, source)
        execution = result.get("execution") or {}
        tool_calls = result.get("tool_calls") or []
        status = execution.get("status") or result.get("mode") or "complete"
        ok = status not in {"error", "failed", "cancelled"} and result.get("mode") not in {"error"}
        duration_ms = 0
        start = started_at or execution.get("_start_time")
        if isinstance(start, (int, float)):
            duration_ms = int(max(0.0, time.time() - float(start)) * 1000)
        elif execution.get("updated_at") and execution.get("created_at"):
            try:
                duration_ms = int(max(0.0, float(execution["updated_at"]) - float(execution["created_at"])) * 1000)
            except (TypeError, ValueError):
                duration_ms = 0
        failed_tools = [call.get("name") for call in tool_calls if call.get("name") and call.get("ok") is False]
        with self._lock:
            self._seq += 1
            seq = self._seq
        record = {
            "id": seq,
            "source": source,
            "modality": modality,
            "message": (message or "")[:180],
            "ok": ok,
            "status": status,
            "mode": result.get("mode"),
            "execution_id": execution.get("id"),
            "intent": execution.get("intent"),
            "tools": [call.get("name") for call in tool_calls if call.get("name")],
            "failed_tools": failed_tools,
            "duration_ms": duration_ms,
            "error": result.get("error"),
            "degraded": bool(getattr(self.ctx, "resilience", None) and self.ctx.resilience.degraded_mode),
        }
        resilience = getattr(self.ctx, "resilience", None)
        telemetry = getattr(self.ctx, "telemetry", None)
        if resilience is not None:
            try:
                resilience.touch()
                resilience.record_success("dispatch") if ok else resilience.record_failure(
                    "dispatch", result.get("error") or status
                )
                if ok:
                    resilience.record_success("agent")
                else:
                    resilience.record_failure("agent", result.get("error") or status)
                for call in tool_calls:
                    name = call.get("name")
                    if not name:
                        continue
                    payload = call.get("result") if isinstance(call.get("result"), dict) else {}
                    failed = call.get("ok") is False or payload.get("status") == "error"
                    if failed:
                        resilience.record_failure(subsystem_for_tool(name), f"{name} failed")
                    else:
                        resilience.record_success(subsystem_for_tool(name))
                if hasattr(self.ctx, "tools"):
                    resilience.sync_from_tools(self.ctx.tools)
            except Exception:
                pass
        if telemetry is not None:
            try:
                telemetry.record_dispatch(record)
                telemetry.record(
                    "dispatch",
                    source=source,
                    modality=modality,
                    ok=ok,
                    status=status,
                    duration_ms=duration_ms,
                    error=record.get("error"),
                )
            except Exception:
                pass
        record["degraded"] = bool(resilience.degraded_mode) if resilience is not None else False
        return record

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        telemetry = getattr(self.ctx, "telemetry", None)
        if telemetry is None:
            return []
        return telemetry.recent_dispatches(limit)

    def _failure_record(self, message: str, source: str, modality: str, exc: Exception) -> dict[str, Any]:
        record = {
            "id": 0,
            "source": source,
            "modality": modality,
            "message": (message or "")[:180],
            "ok": False,
            "status": "error",
            "mode": "error",
            "error": sanitize_secret_content(str(exc))[:300],
            "tools": [],
            "failed_tools": [],
            "duration_ms": 0,
            "degraded": True,
        }
        telemetry = getattr(self.ctx, "telemetry", None)
        resilience = getattr(self.ctx, "resilience", None)
        if resilience is not None:
            resilience.record_failure("dispatch", str(exc))
            resilience.record_failure("agent", str(exc))
        if telemetry is not None:
            telemetry.record_dispatch(record)
            telemetry.record("dispatch_error", error=record["error"], source=source, modality=modality)
        return record
