from __future__ import annotations

import json
import queue
import threading
from collections.abc import Callable, Iterator
from typing import Any

from .events import redact

_DONE = object()


def iter_sse(run: Callable[[Callable[[dict[str, Any]], None]], dict[str, Any]]) -> Iterator[str]:
    """Yield SSE chunks without importing FastAPI (used by the in-process Android host)."""
    events: queue.Queue[Any] = queue.Queue()
    box: dict[str, Any] = {"result": None, "error": None}

    def emit(event: dict[str, Any]) -> None:
        events.put(event)

    def worker() -> None:
        try:
            box["result"] = run(emit)
        except Exception as exc:
            box["error"] = str(exc)
            events.put({"type": "error", "message": str(exc), "status": "failed"})
        finally:
            events.put(_DONE)

    threading.Thread(target=worker, daemon=True).start()

    while True:
        item = events.get()
        if item is _DONE:
            break
        yield f"data: {json.dumps(item, default=str)}\n\n"
    if box["result"] is not None:
        payload = redact(
            {
                "type": "result",
                "session": box["result"].get("session"),
                "message": box["result"].get("message"),
                "reply": box["result"].get("reply"),
                "mode": box["result"].get("mode"),
                "tool_calls": box["result"].get("tool_calls"),
                "execution": box["result"].get("execution"),
                "dispatch": box["result"].get("dispatch"),
                "error": box["result"].get("error"),
            }
        )
        yield f"data: {json.dumps(payload, default=str)}\n\n"
    elif box["error"]:
        yield f"data: {json.dumps({'type': 'result', 'error': box['error']})}\n\n"
    yield 'data: {"type":"stream_end"}\n\n'


def sse_response(run: Callable[[Callable[[dict[str, Any]], None]], dict[str, Any]]):
    from fastapi.responses import StreamingResponse

    return StreamingResponse(
        iter_sse(run),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
