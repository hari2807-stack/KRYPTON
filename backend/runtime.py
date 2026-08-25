"""Detect and run Python without assuming a `python3` binary exists."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

UNAVAILABLE = "Python runtime is unavailable on this build."
PYTHON_UNAVAILABLE = UNAVAILABLE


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

    def target() -> None:
        nonlocal err, exit_code
        env = {"__name__": "__main__", "__builtins__": __builtins__, "__file__": "<krypton>"}
        old_stdin = sys.stdin
        old_argv = sys.argv
        try:
            sys.stdin = io.StringIO(stdin_data or "\n")
            sys.argv = list(argv) if argv is not None else ["<krypton>"]
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                exec(compile(source, "<krypton>", "exec"), env, env)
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
            sys.stdin = old_stdin
            sys.argv = old_argv

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(max(0.05, float(timeout)))
    if worker.is_alive():
        return {
            "ok": False,
            "code": 124,
            "stdout": out_buf.getvalue()[-8000:],
            "stderr": (err_buf.getvalue()[-4000:] or "Execution timed out."),
            "binary": "in-process",
            "runtime": "in-process",
            "executed": True,
            "timed_out": True,
        }
    ok = err is None and exit_code == 0
    return {
        "ok": ok,
        "code": 0 if ok else (exit_code or 1),
        "stdout": out_buf.getvalue()[-8000:],
        "stderr": err_buf.getvalue()[-4000:],
        "binary": "in-process",
        "runtime": "in-process",
        "executed": True,
        "timed_out": False,
    }


def execute_python_file(root: Path, rel: str, extra_args: list[str] | None = None, timeout: float = 8.0) -> dict[str, Any]:
    target = (Path(root) / rel).resolve()
    try:
        target.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise FileNotFoundError("Path escapes the workspace") from exc
    if not target.is_file():
        return {
            "ok": False,
            "code": 2,
            "stdout": "",
            "stderr": f"File not found: {rel}",
            "binary": None,
            "executed": False,
            "timed_out": False,
        }
    source = target.read_text(encoding="utf-8", errors="replace")
    argv = [target.name, *(extra_args or [])]
    stdin = "" if extra_args else "q\n5\n0\n"
    result = execute_python_source(source, timeout=timeout, stdin_data=stdin, argv=argv)
    result["path"] = rel.replace("\\", "/")
    result["args"] = extra_args or []
    return result
