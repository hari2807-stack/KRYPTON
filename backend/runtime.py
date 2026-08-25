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


def which_python() -> str | None:
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found:
            return found
    exe = str(getattr(sys, "executable", "") or "").strip()
    if not exe:
        return None
    path = Path(exe)
    if not path.exists():
        return None
    lowered = exe.lower()
    if "chaquopy" in lowered:
        return None
    return exe


def embedded_android() -> bool:
    flag = os.environ.get("KRYPTON_EMBEDDED", "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        return True
    exe = str(getattr(sys, "executable", "") or "").lower()
    return "chaquopy" in exe


def execute_python_source(source: str, *, timeout: float = 8.0, stdin_data: str = "") -> dict[str, Any]:
    buf = io.StringIO()
    err: BaseException | None = None

    def target() -> None:
        nonlocal err
        env = {"__name__": "__main__", "__builtins__": __builtins__}
        old_stdin = sys.stdin
        try:
            sys.stdin = io.StringIO(stdin_data or "\n")
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                exec(compile(source, "<krypton>", "exec"), env, env)
        except SystemExit as exc:
            code = exc.code
            if code not in (0, None):
                err = exc
                buf.write(f"SystemExit: {code}\n")
        except BaseException as exc:  # noqa: BLE001 — capture user script failures
            err = exc
            buf.write(f"{type(exc).__name__}: {exc}\n")
        finally:
            sys.stdin = old_stdin

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(max(0.5, float(timeout)))
    if worker.is_alive():
        return {
            "ok": False,
            "code": 124,
            "stdout": buf.getvalue()[-8000:],
            "stderr": "Execution timed out. Interactive input is not available in this runtime.",
            "binary": "in-process",
            "runtime": "in-process",
        }
    output = buf.getvalue()
    ok = err is None
    return {
        "ok": ok,
        "code": 0 if ok else 1,
        "stdout": output[-8000:] if ok else "",
        "stderr": ("" if ok else output[-4000:]),
        "binary": "in-process",
        "runtime": "in-process",
        "executed": True,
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
        }
    source = target.read_text(encoding="utf-8", errors="replace")
    stdin = ""
    if extra_args:
        # Many calculator scaffolds accept `python calculator.py 12*8`.
        joined = " ".join(extra_args)
        source = (
            "import sys\n"
            f"sys.argv = [{target.name!r}, {joined!r}]\n"
            + source
        )
    else:
        stdin = "q\n5\n0\n"
    result = execute_python_source(source, timeout=timeout, stdin_data=stdin)
    result["path"] = rel.replace("\\", "/")
    result["args"] = extra_args or []
    return result
