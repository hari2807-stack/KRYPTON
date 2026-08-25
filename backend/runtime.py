"""Detect and run Python without assuming a `python3` binary exists."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

UNAVAILABLE = "Python runtime is unavailable on this build."
PYTHON_UNAVAILABLE = UNAVAILABLE

# Canonical terminal states for Python / workspace execution. The UI must never
# remain RUNNING after one of these is returned. In-process timeouts cannot
# safely kill a worker thread; we still report TIMEOUT so the frontend settles.
SUCCESS = "SUCCESS"
ERROR = "ERROR"
TIMEOUT = "TIMEOUT"
CANCELLED = "CANCELLED"
TERMINAL_STATES = (SUCCESS, ERROR, TIMEOUT, CANCELLED)


class _ExecTimeout(BaseException):
    """Cooperative in-process timeout. Not a thread kill."""


def attach_execution_state(result: Any, *, cancelled: bool = False) -> Any:
    """Stamp an explicit terminal `state` on a Python / workspace result.

    Late UI callbacks must treat TIMEOUT / ERROR / SUCCESS / CANCELLED as
    settled. We never pretend an in-process worker thread was killed.
    """
    if not isinstance(result, dict):
        return result
    if cancelled or result.get("cancelled"):
        result["state"] = CANCELLED
        result["ok"] = False
        result["cancelled"] = True
        result["timed_out"] = False
        return result
    raw_code = result.get("code", 0)
    if raw_code is None:
        code = 0
    else:
        try:
            code = int(raw_code)
        except (TypeError, ValueError):
            code = 1
    timed_out = bool(result.get("timed_out")) or code == 124
    if timed_out:
        result["state"] = TIMEOUT
        result["ok"] = False
        result["timed_out"] = True
        result["code"] = 124
        if not str(result.get("stderr") or "").strip():
            result["stderr"] = "Execution timed out."
        return result
    executed = result.get("executed")
    if result.get("ok") is False or executed is False or code != 0:
        result["state"] = ERROR
        result["ok"] = False
        result["timed_out"] = False
        if "code" not in result:
            result["code"] = code if code else 1
        return result
    result["state"] = SUCCESS
    result["ok"] = True
    result["timed_out"] = False
    result["code"] = 0
    return result


def _looks_like_chaquopy(path: str | None) -> bool:
    text = (path or "").replace("\\", "/").lower()
    return "chaquopy" in text


def which_python() -> str | None:
    """Host Python for subprocess execution.

    On Android/Chaquopy, never subprocess the bundled interpreter — it tries to
    write dalvik-cache and fails with Permission denied. Coding Studio Run must
    use in-process ``execute_python_file`` / ``execute_python_source`` instead.
    """
    if embedded_android():
        return None
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found and not _looks_like_chaquopy(found):
            return found
    exe = str(getattr(sys, "executable", "") or "").strip()
    if not exe:
        return None
    path = Path(exe)
    if not path.exists() or _looks_like_chaquopy(exe):
        return None
    return exe


def embedded_android() -> bool:
    flag = os.environ.get("KRYPTON_EMBEDDED", "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        return True
    exe = str(getattr(sys, "executable", "") or "").lower()
    return "chaquopy" in exe


def execute_python_source(
    source: str,
    *,
    timeout: float = 8.0,
    stdin_data: str = "",
    argv: list[str] | None = None,
) -> dict[str, Any]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    err: BaseException | None = None
    exit_code = 0
    timed_out = False
    deadline = time.monotonic() + max(0.05, float(timeout))
    line_ticks = 0

    def target() -> None:
        nonlocal err, exit_code, timed_out, line_ticks
        env = {"__name__": "__main__", "__builtins__": __builtins__, "__file__": "<krypton>"}
        old_stdin = sys.stdin
        old_argv = sys.argv
        old_trace = sys.gettrace()

        def tracer(frame, event, arg):  # noqa: ANN001 — sys.settrace signature
            nonlocal line_ticks, timed_out
            if event != "line":
                return tracer
            line_ticks += 1
            if line_ticks % 32 == 0 and time.monotonic() >= deadline:
                timed_out = True
                raise _ExecTimeout("Execution timed out.")
            return tracer

        try:
            sys.stdin = io.StringIO(stdin_data or "\n")
            sys.argv = list(argv) if argv is not None else ["<krypton>"]
            sys.settrace(tracer)
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                exec(compile(source, "<krypton>", "exec"), env, env)
        except _ExecTimeout:
            timed_out = True
            exit_code = 124
            if not err_buf.getvalue():
                err_buf.write("Execution timed out.\n")
        except SystemExit as exc:
            code = exc.code
            if code in (0, None):
                exit_code = 0
            else:
                err = exc
                exit_code = int(code) if isinstance(code, int) else 1
                if not err_buf.getvalue():
                    err_buf.write(f"SystemExit: {code}\n")
        except BaseException as exc:  # noqa: BLE001 — capture user script failures
            err = exc
            exit_code = 1
            err_buf.write(f"{type(exc).__name__}: {exc}\n")
        finally:
            sys.settrace(old_trace)
            sys.stdin = old_stdin
            sys.argv = old_argv

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(max(0.05, float(timeout)))
    if worker.is_alive() or timed_out:
        # Daemon thread cannot be killed safely. Isolate by returning a fresh
        # TIMEOUT snapshot the worker cannot mutate. The UI must settle here.
        return attach_execution_state({
            "ok": False,
            "code": 124,
            "stdout": out_buf.getvalue()[-8000:],
            "stderr": (err_buf.getvalue()[-4000:] or "Execution timed out."),
            "binary": "in-process",
            "runtime": "in-process",
            "executed": True,
            "timed_out": True,
        })
    ok = err is None and exit_code == 0
    return attach_execution_state({
        "ok": ok,
        "code": 0 if ok else (exit_code or 1),
        "stdout": out_buf.getvalue()[-8000:],
        "stderr": err_buf.getvalue()[-4000:],
        "binary": "in-process",
        "runtime": "in-process",
        "executed": True,
        "timed_out": False,
    })


def execute_python_file(root: Path, rel: str, extra_args: list[str] | None = None, timeout: float = 8.0) -> dict[str, Any]:
    target = (Path(root) / rel).resolve()
    try:
        target.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise FileNotFoundError("Path escapes the workspace") from exc
    if not target.is_file():
        return attach_execution_state({
            "ok": False,
            "code": 2,
            "stdout": "",
            "stderr": f"File not found: {rel}",
            "binary": None,
            "executed": False,
            "timed_out": False,
        })
    source = target.read_text(encoding="utf-8", errors="replace")
    argv = [target.name, *(extra_args or [])]
    stdin = "" if extra_args else "q\n5\n0\n"
    result = execute_python_source(source, timeout=timeout, stdin_data=stdin, argv=argv)
    result["path"] = rel.replace("\\", "/")
    result["args"] = extra_args or []
    return attach_execution_state(result)
