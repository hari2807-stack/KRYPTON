from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .runtime import UNAVAILABLE as PYTHON_UNAVAILABLE
from .runtime import attach_execution_state, embedded_android, execute_python_file, which_python

ALLOWED_BINARIES = {
    "ls",
    "pwd",
    "cat",
    "head",
    "wc",
    "python",
    "python3",
    "pytest",
    "git",
}

BLOCKED_ARGS = re.compile(r"[;&|`$<>]|\\|^\s*-rf\s")


class WorkspaceError(Exception):
    pass


class Workspace:
    """Sandboxed project files and constrained terminal."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._seed()

    def _seed(self) -> None:
        readme = self.root / "README.md"
        sample = self.root / "main.py"
        if not readme.exists():
            readme.write_text(
                "# KRYPTON Workspace\n\nPersonal project files live here. Paths stay inside this directory.\n",
                encoding="utf-8",
            )
        if not sample.exists():
            sample.write_text(
                'def hello() -> str:\n    return "KRYPTON"\n\n\nif __name__ == "__main__":\n    print(hello())\n',
                encoding="utf-8",
            )
        notes = self.root / "notes" / "inbox.md"
        notes.parent.mkdir(parents=True, exist_ok=True)
        if not notes.exists():
            notes.write_text("# Inbox\n\nCapture notes for the KRYPTON workspace.\n", encoding="utf-8")

    def resolve(self, rel: str) -> Path:
        rel = (rel or "").strip().lstrip("/")
        if not rel:
            raise WorkspaceError("Path is required")
        if rel.startswith("..") or "/../" in f"/{rel}/":
            raise WorkspaceError("Path escapes the workspace")
        target = (self.root / rel).resolve()
        try:
            target.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceError("Path escapes the workspace") from exc
        return target

    def list_tree(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in sorted(self.root.rglob("*")):
            if path.name.startswith("."):
                continue
            rel = str(path.relative_to(self.root)).replace(os.sep, "/")
            parent = str(path.parent.relative_to(self.root)).replace(os.sep, "/") if path.parent != self.root else ""
            items.append(
                {
                    "path": rel,
                    "name": path.name,
                    "parent": parent,
                    "depth": 0 if parent == "" else parent.count("/") + 1,
                    "kind": "dir" if path.is_dir() else "file",
                    "size": 0 if path.is_dir() else path.stat().st_size,
                    "mtime": int(path.stat().st_mtime),
                }
            )
        return items

    def read_file(self, rel: str) -> dict[str, Any]:
        target = self.resolve(rel)
        if not target.exists() or not target.is_file():
            raise WorkspaceError("File not found")
        if target.stat().st_size > 400_000:
            raise WorkspaceError("File is too large to edit")
        return {"path": rel, "content": target.read_text(encoding="utf-8", errors="replace")}

    def read_bytes(self, rel: str, limit: int = 4_000_000) -> dict[str, Any]:
        target = self.resolve(rel)
        if not target.exists() or not target.is_file():
            raise WorkspaceError("File not found")
        size = target.stat().st_size
        payload = target.read_bytes()[: max(1, int(limit))]
        return {"path": rel, "bytes": payload, "size": size}

    def write_file(self, rel: str, content: str) -> dict[str, Any]:
        target = self.resolve(rel)
        name = target.name
        if " " in name and "." not in name:
            raise WorkspaceError("Use a real filename such as calculator.py, not the chat prompt.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"path": rel, "size": target.stat().st_size}

    def mkdir(self, rel: str) -> dict[str, Any]:
        target = self.resolve(rel)
        target.mkdir(parents=True, exist_ok=True)
        return {"path": rel, "kind": "dir"}

    def delete_path(self, rel: str) -> dict[str, Any]:
        target = self.resolve(rel)
        if not target.exists():
            raise WorkspaceError("Path not found")
        if target.is_dir():
            if any(target.iterdir()):
                raise WorkspaceError("Directory is not empty")
            target.rmdir()
        else:
            target.unlink()
        return {"deleted": rel}

    def run(self, command: str, timeout: float = 8.0) -> dict[str, Any]:
        command = (command or "").strip()
        if not command:
            raise WorkspaceError("Command is required")
        if BLOCKED_ARGS.search(command):
            raise WorkspaceError("Command contains blocked shell control characters")
        try:
            parts = shlex.split(command)
        except ValueError as exc:
            raise WorkspaceError(f"Could not parse command: {exc}") from exc
        binary = Path(parts[0]).name
        if binary not in ALLOWED_BINARIES:
            raise WorkspaceError(f"Binary not allowed: {binary}")
        if binary in {"python", "python3"}:
            resolved = None if embedded_android() else which_python()
            if resolved and "chaquopy" in resolved.replace("\\", "/").lower():
                resolved = None
            if resolved:
                parts = [resolved, *parts[1:]]
            elif embedded_android() or not shutil.which(binary):
                rel = parts[1] if len(parts) > 1 else "main.py"
                extra = parts[2:]
                result = execute_python_file(self.root, rel, extra, timeout=timeout)
                result["command"] = command
                if result.get("binary") is None and not result.get("executed"):
                    result["stderr"] = result.get("stderr") or PYTHON_UNAVAILABLE
                return attach_execution_state(result)
            else:
                raise WorkspaceError(PYTHON_UNAVAILABLE)
        try:
            completed = subprocess.run(
                parts,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
        except FileNotFoundError as exc:
            if binary in {"python", "python3"}:
                rel = parts[1] if len(parts) > 1 else "main.py"
                extra = parts[2:]
                result = execute_python_file(self.root, rel, extra, timeout=timeout)
                result["command"] = command
                return attach_execution_state(result)
            raise WorkspaceError(f"{binary} is unavailable on this build.") from exc
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            return attach_execution_state({
                "command": command,
                "code": 124,
                "stdout": (stdout or "")[-8000:],
                "stderr": ((stderr or "") or "Execution timed out.")[-4000:],
                "ok": False,
                "executed": True,
                "timed_out": True,
            })
        return attach_execution_state({
            "command": command,
            "code": completed.returncode,
            "stdout": completed.stdout[-8000:],
            "stderr": completed.stderr[-4000:],
            "ok": completed.returncode == 0,
            "executed": True,
            "timed_out": False,
        })


class SettingsFile:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def save(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
