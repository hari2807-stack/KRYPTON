"""System-wide operational resilience for KRYPTON.

Phase 16 added per-tool circuit breakers. Phase 18 lifts that to isolated
subsystems so one failing capability degrades without taking down the OS.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable
from typing import Any, TypeVar

from .events import sanitize_secret_content

SUBSYSTEMS = (
    "agent",
    "tools",
    "memory",
    "workspace",
    "news",
    "search",
    "llm",
    "dispatch",
    "android",
)

TOOL_SUBSYSTEMS = {
    "get_news": "news",
    "web_search": "search",
    "write_file": "workspace",
    "read_file": "workspace",
    "list_workspace": "workspace",
    "delete_file": "workspace",
    "remember": "memory",
    "recall": "memory",
    "forget": "memory",
    "list_memory": "memory",
    "display_3d_object": "dispatch",
    "edit_3d_scene": "dispatch",
    "search_3d_asset": "search",
    "import_3d_asset": "dispatch",
    "run_scene_code": "dispatch",
    "calculate": "agent",
    "current_time": "agent",
    "plan_tasks": "agent",
    "device_control": "android",
    "open_settings": "android",
    "open_app": "android",
    "open_url": "android",
    "device_status": "android",
    "deny_sensitive_action": "android",
}

STATUS_RANK = {"healthy": 0, "degraded": 1, "unavailable": 2}

TRANSIENT_ERRORS = (TimeoutError, ConnectionError, OSError)

T = TypeVar("T")


def subsystem_for_tool(name: str) -> str:
    return TOOL_SUBSYSTEMS.get(name or "", "tools")


def retry_call(
    fn: Callable[[], T],
    *,
    attempts: int = 3,
    backoff_seconds: float = 0.05,
    retry_on: tuple[type[BaseException], ...] = TRANSIENT_ERRORS,
    sleeper: Callable[[float], None] = time.sleep,
) -> T:
    """Retry a side-effect-light callable on transient errors with exponential backoff."""
    tries = max(1, int(attempts))
    last_exc: BaseException | None = None
    for index in range(tries):
        try:
            return fn()
        except retry_on as exc:
            last_exc = exc
            if index >= tries - 1:
                raise
            sleeper(backoff_seconds * (2**index))
    assert last_exc is not None
    raise last_exc


class SubsystemHealth:
    def __init__(self, name: str) -> None:
        self.name = name
        self.status = "healthy"
        self.success_count = 0
        self.failure_count = 0
        self.consecutive_failures = 0
        self.last_error: str | None = None
        self.last_error_at: float | None = None
        self.updated_at: float | None = None
        self.reason: str | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "consecutive_failures": self.consecutive_failures,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
            "updated_at": self.updated_at,
            "reason": self.reason,
        }


class SystemResilience:
    """In-memory subsystem health, heartbeat, and degraded-mode tracker."""

    DEGRADED_FAILURE_THRESHOLD = 2
    UNAVAILABLE_FAILURE_THRESHOLD = 5

    def __init__(self, subsystems: Iterable[str] = SUBSYSTEMS) -> None:
        self._lock = threading.Lock()
        self._subsystems = {name: SubsystemHealth(name) for name in subsystems}
        self.heartbeat_at = time.time()
        self.degraded_mode = False
        self.started_at = self.heartbeat_at

    def touch(self) -> float:
        now = time.time()
        with self._lock:
            self.heartbeat_at = now
        return now

    def heartbeat(self) -> dict[str, Any]:
        with self._lock:
            return self._heartbeat_locked()

    def _heartbeat_locked(self) -> dict[str, Any]:
        now = time.time()
        last = self.heartbeat_at
        return {
            "last": last,
            "age_ms": int(max(0.0, now - last) * 1000),
            "uptime_s": round(now - self.started_at, 3),
        }

    def record_success(self, name: str) -> dict[str, Any]:
        with self._lock:
            item = self._ensure(name)
            item.success_count += 1
            item.consecutive_failures = 0
            item.status = "healthy"
            item.reason = None
            item.last_error = None
            item.updated_at = time.time()
            self._refresh_degraded_locked()
            return item.snapshot()

    def record_failure(self, name: str, error: str | None = None, status: str | None = None) -> dict[str, Any]:
        with self._lock:
            item = self._ensure(name)
            item.failure_count += 1
            item.consecutive_failures += 1
            item.last_error = sanitize_secret_content(str(error or "unknown failure"))[:300]
            item.last_error_at = time.time()
            item.updated_at = item.last_error_at
            if status in STATUS_RANK:
                item.status = status
            elif item.consecutive_failures >= self.UNAVAILABLE_FAILURE_THRESHOLD:
                item.status = "unavailable"
            elif item.consecutive_failures >= self.DEGRADED_FAILURE_THRESHOLD:
                item.status = "degraded"
            else:
                item.status = "degraded"
            item.reason = item.last_error
            self._refresh_degraded_locked()
            return item.snapshot()

    def set_status(self, name: str, status: str, reason: str | None = None) -> dict[str, Any]:
        if status not in STATUS_RANK:
            raise ValueError(f"Unknown subsystem status: {status}")
        with self._lock:
            item = self._ensure(name)
            item.status = status
            item.reason = sanitize_secret_content(reason)[:300] if reason else None
            item.updated_at = time.time()
            if status == "healthy":
                item.consecutive_failures = 0
                item.last_error = None
            self._refresh_degraded_locked()
            return item.snapshot()

    def reset(self, name: str) -> dict[str, Any]:
        with self._lock:
            if name not in self._subsystems:
                raise KeyError(f"Unknown subsystem: {name}")
            item = SubsystemHealth(name)
            self._subsystems[name] = item
            self._refresh_degraded_locked()
            return item.snapshot()

    def get(self, name: str) -> dict[str, Any]:
        with self._lock:
            return self._ensure(name).snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            subsystems = {name: item.snapshot() for name, item in self._subsystems.items()}
            overall = self._overall_locked(subsystems)
            return {
                "status": overall,
                "degraded_mode": overall != "healthy",
                "heartbeat": self._heartbeat_locked(),
                "subsystems": subsystems,
            }

    def sync_from_tools(self, tools: Any) -> dict[str, Any]:
        """Reflect tripped/degraded tools into the tools subsystem without collapsing others."""
        try:
            metrics = tools.get_health()
        except Exception:
            return self.snapshot()
        tripped = [name for name, item in (metrics or {}).items() if isinstance(item, dict) and item.get("tripped")]
        degraded = [
            name
            for name, item in (metrics or {}).items()
            if isinstance(item, dict) and item.get("status") == "degraded" and not item.get("tripped")
        ]
        if tripped:
            self.set_status("tools", "degraded", reason=f"circuit breaker tripped: {', '.join(sorted(tripped))}")
        elif degraded:
            self.set_status("tools", "degraded", reason=f"tool failures: {', '.join(sorted(degraded))}")
        else:
            self.set_status("tools", "healthy")
        return self.snapshot()

    def isolated(self, failed: str) -> bool:
        """True when `failed` is unhealthy and every other subsystem is still healthy."""
        snap = self.snapshot()["subsystems"]
        if snap.get(failed, {}).get("status") == "healthy":
            return False
        return all(name == failed or item.get("status") == "healthy" for name, item in snap.items())

    def _ensure(self, name: str) -> SubsystemHealth:
        if name not in self._subsystems:
            self._subsystems[name] = SubsystemHealth(name)
        return self._subsystems[name]

    def _refresh_degraded_locked(self) -> None:
        self.degraded_mode = any(item.status != "healthy" for item in self._subsystems.values())

    def _overall_locked(self, subsystems: dict[str, dict[str, Any]]) -> str:
        worst = "healthy"
        for item in subsystems.values():
            status = item.get("status") or "healthy"
            if STATUS_RANK.get(status, 0) > STATUS_RANK[worst]:
                worst = status
        return worst
