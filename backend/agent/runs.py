from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from .events import make_event

TERMINAL_STATUSES = {"complete", "cancelled", "error"}
ACTIVE_STATUSES = {"queued", "planning", "executing", "verifying", "awaiting_approval", "cancelling"}

STATUS_TO_RUN_STATE = {
    "queued": "queued",
    "planning": "running",
    "executing": "running",
    "verifying": "running",
    "awaiting_approval": "running",
    "cancelling": "cancelling",
    "cancelled": "cancelled",
    "complete": "completed",
    "error": "failed",
    "failed": "failed",
}


def run_state_for(status: str) -> str:
    return STATUS_TO_RUN_STATE.get(status, "running")


class RunRegistry:
    """In-process cooperative cancellation for live executions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, dict[str, Any]] = {}

    def attach(self, execution_id: str, on_event: Callable[[dict[str, Any]], None] | None = None) -> None:
        with self._lock:
            existing = self._items.get(execution_id)
            cancel = existing["cancel"] if existing else threading.Event()
            self._items[execution_id] = {"cancel": cancel, "on_event": on_event, "active": True}

    def detach(self, execution_id: str) -> None:
        with self._lock:
            item = self._items.get(execution_id)
            if item:
                item["active"] = False
                item["on_event"] = None

    def is_active(self, execution_id: str) -> bool:
        with self._lock:
            item = self._items.get(execution_id)
            return bool(item and item.get("active"))

    def is_cancel_requested(self, execution_id: str) -> bool:
        with self._lock:
            item = self._items.get(execution_id)
        return bool(item and item["cancel"].is_set())

    def request_cancel(self, execution_id: str) -> bool:
        with self._lock:
            item = self._items.get(execution_id)
            if not item:
                item = {"cancel": threading.Event(), "on_event": None, "active": False}
                self._items[execution_id] = item
            item["cancel"].set()
            on_event = item.get("on_event")
        if on_event:
            on_event(make_event("cancellation_requested", execution_id=execution_id, status="cancelling"))
        return True
