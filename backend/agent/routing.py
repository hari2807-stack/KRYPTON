"""Guardrails so tools match user intent instead of treating prompts as files."""

from __future__ import annotations

import re
from typing import Any

from .android import APP_PACKAGES, plan_device_steps
from .projects import detect_project_kind

APP_ALIASES = set(APP_PACKAGES.keys()) | {
    "youtube",
    "yt",
    "chrome",
    "browser",
    "github",
    "maps",
    "gmail",
    "camera",
    "settings",
    "phone",
    "messages",
}

CODE_EXT = {".py", ".js", ".ts", ".html", ".css", ".json", ".md", ".txt", ".sh", ".csv", ".xml"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
DOC_EXT = {".pdf", ".doc", ".docx", ".txt", ".md"}


def looks_like_prompt_path(path: str) -> bool:
    raw = (path or "").strip().replace("\\", "/")
    if not raw:
        return True
    name = raw.split("/")[-1].strip()
    if not name:
        return True
    if name.lower() in APP_ALIASES:
        return True
    if " " in name and "." not in name:
        return True
    if len(re.findall(r"[A-Za-z]+", name)) >= 3 and "." not in name:
        return True
    if re.fullmatch(r"(create|make|build|write|generate)\b.*", name, flags=re.I):
        return True
    return False


def file_kind(path: str) -> str:
    lower = (path or "").lower()
    for ext in IMAGE_EXT:
        if lower.endswith(ext):
            return "image"
    if lower.endswith(".pdf"):
        return "pdf"
    if lower.endswith(".html") or lower.endswith(".htm"):
        return "web"
    if lower.endswith((".glb", ".gltf", ".obj", ".fbx")):
        return "model"
    for ext in CODE_EXT:
        if lower.endswith(ext):
            return "code"
    return "other"


INTERNAL_FILES = {"readme.md", "notes/inbox.md"}
INTERNAL_PREFIXES = ("notes/", ".krypton", "tool_meta")


def is_internal_path(path: str) -> bool:
    rel = (path or "").strip().lstrip("/").replace("\\", "/").lower()
    if not rel:
        return False
    if rel in INTERNAL_FILES:
        return True
    return any(rel.startswith(prefix) for prefix in INTERNAL_PREFIXES)


def exclusive_device_steps(message: str) -> list[dict[str, Any]] | None:
    text = (message or "").strip()
    lower = text.lower()
    if not lower:
        return None
    if re.search(r"\b(open|read|show|write|create|delete)\s+file\b", lower):
        return None
    if re.search(r"\b(hologram|holographic|3d studio|python|calculator|website)\b", lower):
        return None
    steps = plan_device_steps(text)
    if not steps:
        return None
    names = {step.get("name") for step in steps}
    if names & {"open_app", "open_url", "open_settings"}:
        return steps
    if re.search(r"\b(youtube|yt)\b", lower) and re.search(r"\b(open|launch|start|kholo|khol|chalao|play)\b", lower):
        return [{"name": "open_app", "arguments": {"name": "youtube"}}]
    return None


def remap_step(step: dict[str, Any], user_message: str) -> dict[str, Any] | None:
    """Rewrite or drop a planned tool call that would do the wrong thing."""
    name = step.get("name") or ""
    args = dict(step.get("arguments") or {})
    lower = (user_message or "").lower()

    if name == "read_file":
        path = str(args.get("path") or "").strip()
        stem = path.split("/")[-1].rsplit(".", 1)[0].lower()
        token = stem or path.lower()
        if token in APP_ALIASES:
            return {"name": "open_app", "arguments": {"name": token}}
        if looks_like_prompt_path(path) and token in APP_ALIASES:
            return {"name": "open_app", "arguments": {"name": token}}

    if name == "write_file":
        path = str(args.get("path") or "").strip()
        if looks_like_prompt_path(path) or path.strip() == (user_message or "").strip():
            kind = detect_project_kind(user_message) or detect_project_kind(path)
            if kind:
                return {"name": "scaffold_project", "arguments": {"kind": kind}}
            return None

    if name == "search_3d_asset" and re.search(r"\b(create|make|build|show|display|spawn)\b", lower):
        if re.search(r"\b(find|search|look up|download)\b", lower) and re.search(r"\b(glb|gltf)\b", lower):
            return {"name": name, "arguments": args}
        return None

    return {"name": name, "arguments": args}


def remap_planned_steps(steps: list[dict[str, Any]], user_message: str) -> list[dict[str, Any]]:
    rewritten: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for step in steps or []:
        mapped = remap_step(step, user_message)
        if not mapped:
            continue
        key = (mapped["name"], repr(sorted((mapped.get("arguments") or {}).items())))
        if key in seen:
            continue
        seen.add(key)
        rewritten.append(mapped)
    return rewritten
