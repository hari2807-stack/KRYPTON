"""In-memory diagnostic telemetry for KRYPTON Phase 18.

Events stay process-local (no new database tables) and are sanitized before storage.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Any

from .events import redact, sanitize_secret_content

MAX_EVENTS = 200
MAX_DISPATCHES = 100


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(sorted_values[0], 2)
    index = min(len(sorted_values) - 1, max(0, int(round((pct / 100.0) * (len(sorted_values) - 1)))))
    return round(sorted_values[index], 2)


class DiagnosticTelemetry:
    def __init__(self, max_events: int = MAX_EVENTS, max_dispatches: int = MAX_DISPATCHES) -> None:
        self._lock = threading.Lock()
        self._events: list[dict[str, Any]] = []
        self._dispatches: list[dict[str, Any]] = []
        self._max_events = max_events
        self._max_dispatches = max_dispatches
        self._counts: dict[str, int] = defaultdict(int)
        self._modality_counts: dict[str, int] = defaultdict(int)
        self._source_counts: dict[str, int] = defaultdict(int)
        self._latencies_ms: list[float] = []

    def record(self, kind: str, **payload: Any) -> dict[str, Any]:
        event = {
            "ts": time.time(),
            "kind": kind,
            **redact(payload),
        }
        error = event.get("error")
        if isinstance(error, str):
            event["error"] = sanitize_secret_content(error)[:300]
        message = event.get("message")
        if isinstance(message, str):
            event["message"] = sanitize_secret_content(message)[:240]
        with self._lock:
            self._events.append(event)
            if len(self._events) > self._max_events:
                self._events = self._events[-self._max_events :]
            self._counts[kind] += 1
        return event

    def record_dispatch(self, record: dict[str, Any]) -> dict[str, Any]:
        stored = redact(dict(record))
        error = stored.get("error")
        if isinstance(error, str):
            stored["error"] = sanitize_secret_content(error)[:300]
        message = stored.get("message")
        if isinstance(message, str):
            stored["message"] = sanitize_secret_content(message)[:240]
        latency = stored.get("duration_ms")
        with self._lock:
            self._dispatches.append(stored)
            if len(self._dispatches) > self._max_dispatches:
                self._dispatches = self._dispatches[-self._max_dispatches :]
            self._counts["dispatch"] += 1
            modality = str(stored.get("modality") or "text")
            source = str(stored.get("source") or "typed")
            self._modality_counts[modality] += 1
            self._source_counts[source] += 1
            if isinstance(latency, (int, float)):
                self._latencies_ms.append(float(latency))
                if len(self._latencies_ms) > self._max_dispatches:
                    self._latencies_ms = self._latencies_ms[-self._max_dispatches :]
            if stored.get("ok") is False:
                self._counts["dispatch_failure"] += 1
            else:
                self._counts["dispatch_success"] += 1
        return stored

    def recent_events(self, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._events[-max(1, limit) :])

    def recent_dispatches(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._dispatches[-max(1, limit) :])

    def summary(self) -> dict[str, Any]:
        with self._lock:
            latencies = sorted(self._latencies_ms)
            return {
                "counts": dict(self._counts),
                "by_modality": dict(self._modality_counts),
                "by_source": dict(self._source_counts),
                "dispatch_total": len(self._dispatches),
                "latency_ms": {
                    "count": len(latencies),
                    "avg": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
                    "p50": _percentile(latencies, 50),
                    "p95": _percentile(latencies, 95),
                },
            }

    def snapshot(self) -> dict[str, Any]:
        return {
            **self.summary(),
            "recent_events": self.recent_events(20),
            "recent_dispatches": self.recent_dispatches(12),
        }
