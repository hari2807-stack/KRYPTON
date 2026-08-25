"""Sanitize user-entered Cloud AI endpoints and report distinct connection states."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urlparse

CLOUD_NOT_CONFIGURED = "NOT_CONFIGURED"
CLOUD_CONNECTING = "CONNECTING"
CLOUD_CONNECTED = "CONNECTED"
CLOUD_DEGRADED = "DEGRADED"
CLOUD_FAILED = "FAILED"
CLOUD_LOCAL_MODE = "LOCAL_MODE"

_GEMINI_HOST = "generativelanguage.googleapis.com"
_URL_IN_TEXT = re.compile(r"https?://[^\s\"'<>]+", re.I)
_GEMINI_METHOD = re.compile(r":(?:stream)?generatecontent/?$", re.I)


def sanitize_llm_base_url(raw: str) -> str:
    """Turn pasted curl commands, generateContent URLs, and query keys into a base URL."""
    text = unquote(str(raw or "").strip())
    if not text:
        return ""
    if text.lower().startswith("curl") or " " in text:
        match = _URL_IN_TEXT.search(text)
        if match:
            text = match.group(0)
    text = text.strip().strip("'\"")
    if "?" in text:
        text = text.split("?", 1)[0]
    text = text.rstrip("/")
    text = _GEMINI_METHOD.sub("", text)
    text = re.sub(r"/models/[^/]+$", "", text)
    return text


def looks_like_gemini_endpoint(url: str, provider: str = "", model: str = "") -> bool:
    blob = f"{url} {provider} {model}".lower()
    return (
        "gemini" in blob
        or "google" == (provider or "").strip().lower()
        or _GEMINI_HOST in blob
    )


def infer_provider(provider: str, url: str, model: str = "") -> str:
    name = (provider or "").strip().lower()
    if name in {"local", "local-reasoner", "skip"}:
        return "local-reasoner"
    if looks_like_gemini_endpoint(url, name, model):
        return "gemini"
    if name in {"gemini", "google", "google-gemini"}:
        return "gemini"
    if name:
        return name
    parsed = urlparse(url or "")
    host = (parsed.netloc or "").lower()
    if "groq.com" in host:
        return "openai-compatible"
    if "openrouter.ai" in host:
        return "openai-compatible"
    if "openai.com" in host:
        return "openai-compatible"
    return "openai-compatible"


def cloud_ai_state(settings: Any, *, degraded: bool = False, connecting: bool = False, failed: bool = False) -> str:
    if connecting:
        return CLOUD_CONNECTING
    if failed:
        return CLOUD_FAILED
    provider = str(getattr(settings, "llm_provider", "") or "").strip().lower()
    enabled = bool(getattr(settings, "cloud_ai_enabled", True))
    key = str(getattr(settings, "llm_api_key", "") or "").strip()
    if not enabled or provider == "local-reasoner":
        return CLOUD_LOCAL_MODE
    if not key:
        return CLOUD_NOT_CONFIGURED
    if degraded:
        return CLOUD_DEGRADED
    if getattr(settings, "llm_configured", False):
        return CLOUD_CONNECTED
    return CLOUD_NOT_CONFIGURED


def state_label(state: str) -> str:
    return {
        CLOUD_NOT_CONFIGURED: "Cloud AI is not configured",
        CLOUD_CONNECTING: "Connecting to Cloud AI",
        CLOUD_CONNECTED: "Cloud AI connected",
        CLOUD_DEGRADED: "Cloud AI is degraded",
        CLOUD_FAILED: "Cloud AI request failed",
        CLOUD_LOCAL_MODE: "Local mode",
    }.get(state or "", "Cloud AI is not configured")
