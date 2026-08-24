from __future__ import annotations

import json
import queue
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from typing import Any

from .events import redact

_DONE = object()
DEFAULT_STREAM_TIMEOUT_SECONDS = 90.0
SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "close",
    "X-Accel-Buffering": "no",
}


def _timeout_payload(seconds: float) -> dict[str, Any]:
    message = (
        f"KRYPTON stopped waiting after {int(seconds)} seconds. "
        "The request did not finish, so THINKING was cancelled instead of staying active."
    )
    return {
        "type": "error",
        "message": message,
        "reason": "timeout",
        "status": "timeout",
    }


def iter_sse(
    run: Callable[[Callable[[dict[str, Any]], None]], dict[str, Any]],
    *,
    timeout_seconds: float = DEFAULT_STREAM_TIMEOUT_SECONDS,
) -> Iterator[str]:
    """Yield SSE chunks without importing FastAPI (used by the in-process Android host).

    Always ends with a `result` event (when possible) and `stream_end` so clients
    cannot remain stuck in THINKING if the agent hangs or the socket stays open.
    """
    events: queue.Queue[Any] = queue.Queue()
    box: dict[str, Any] = {"result": None, "error": None, "timed_out": False}
    timeout = max(5.0, float(timeout_seconds or DEFAULT_STREAM_TIMEOUT_SECONDS))

    def emit(event: dict[str, Any]) -> None:
        events.put(event)

    def worker() -> None:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="krypton-sse")
        try:
            future = pool.submit(run, emit)
            box["result"] = future.result(timeout=timeout)
        except FutureTimeoutError:
            box["timed_out"] = True
            box["error"] = f"Request timed out after {int(timeout)} seconds"
            events.put(_timeout_payload(timeout))
        except Exception as exc:
            box["error"] = str(exc)
            events.put({"type": "error", "message": str(exc), "status": "failed"})
        finally:
            events.put(_DONE)
            pool.shutdown(wait=False, cancel_futures=True)

    threading.Thread(target=worker, daemon=True).start()

    while True:
        try:
            item = events.get(timeout=timeout + 2.0)
        except queue.Empty:
            box["timed_out"] = True
            box["error"] = box["error"] or f"Request timed out after {int(timeout)} seconds"
            yield f"data: {json.dumps(_timeout_payload(timeout), default=str)}\n\n"
            break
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
        reply = (
            f"KRYPTON timed out while thinking after {int(timeout)} seconds. "
            "No result was invented. Retry the request, or try a simpler command."
            if box["timed_out"]
            else f"KRYPTON dispatch failed: {box['error']}"
        )
        yield f"data: {json.dumps({'type': 'result', 'error': box['error'], 'reply': reply, 'mode': 'error', 'tool_calls': [], 'execution': None}, default=str)}\n\n"
    yield 'data: {"type":"stream_end"}\n\n'


def sse_response(run: Callable[[Callable[[dict[str, Any]], None]], dict[str, Any]]):
    from fastapi.responses import StreamingResponse

    return StreamingResponse(
        iter_sse(run),
        media_type="text/event-stream",
        headers=dict(SSE_HEADERS),
    )
