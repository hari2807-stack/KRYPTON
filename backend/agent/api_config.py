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
CLOUD_RATE_LIMITED = "RATE_LIMITED"
CLOUD_AUTH_ERROR = "AUTH_ERROR"
CLOUD_MODEL_ERROR = "MODEL_ERROR"
CLOUD_NETWORK_ERROR = "NETWORK_ERROR"

INVALID_BASE_URL = "Invalid Base URL. Enter only the Gemini API base URL."

_GEMINI_HOST = "generativelanguage.googleapis.com"
_URL_IN_TEXT = re.compile(r"https?://[^\s\"'<>\\]+", re.I)
_GEMINI_METHOD = re.compile(r":(?:stream)?generatecontent/?$", re.I)
_BLOCKED_SCHEMES = {"javascript", "data", "file", "about", "blob", "vbscript"}
_TRANSIENT_STATES = {
    CLOUD_RATE_LIMITED,
    CLOUD_AUTH_ERROR,
    CLOUD_MODEL_ERROR,
    CLOUD_NETWORK_ERROR,
    CLOUD_FAILED,
    CLOUD_DEGRADED,
    CLOUD_CONNECTING,
}

KIND_TO_STATE = {
    "quota": CLOUD_RATE_LIMITED,
    "auth": CLOUD_AUTH_ERROR,
    "not_found": CLOUD_MODEL_ERROR,
    "invalid_url": CLOUD_MODEL_ERROR,
    "network": CLOUD_NETWORK_ERROR,
    "server": CLOUD_FAILED,
    "error": CLOUD_FAILED,
}


def sanitize_llm_base_url(raw: str) -> str:
    """Turn pasted curl commands, generateContent URLs, and query keys into a base URL."""
    text = unquote(str(raw or "").strip())
    if not text:
        return ""
    text = text.replace("\\\n", " ").replace("\\\r\n", " ").replace("\r\n", " ").replace("\n", " ")
    looks_like_command = bool(
        re.match(r"^curl\b", text, flags=re.I)
        or re.search(r"\s-[A-Za-z]", text)
        or " -H " in f" {text} "
        or " -d " in f" {text} "
        or " " in text
    )
    if looks_like_command:
        match = _URL_IN_TEXT.search(text)
        if not match:
            return ""
        text = match.group(0)
    text = text.strip().strip("'\"")
    if "?" in text:
        text = text.split("?", 1)[0]
    text = text.rstrip("/")
    text = _GEMINI_METHOD.sub("", text)
    text = re.sub(r"/models/[^/]+$", "", text)
    if re.search(r"\bcurl\b|\s-H\b|\s-d\b", text, flags=re.I):
        return ""
    return text


def validate_llm_base_url(raw: str) -> tuple[str, str | None]:
    """Return (cleaned_url, error). Empty input is valid (automatic base)."""
    original = str(raw or "").strip()
    if not original:
        return "", None
    cleaned = sanitize_llm_base_url(original)
    if not cleaned:
        return "", INVALID_BASE_URL
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.netloc or "").lower()
    if scheme in _BLOCKED_SCHEMES or scheme not in {"http", "https"}:
        return "", INVALID_BASE_URL
    if not host or " " in cleaned or "curl" in cleaned.lower():
        return "", INVALID_BASE_URL
    if _GEMINI_HOST in host and scheme != "https":
        cleaned = "https://" + cleaned.split("://", 1)[-1]
    return cleaned, None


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


def cloud_ai_state(
    settings: Any,
    *,
    last_state: str | None = None,
    degraded: bool = False,
    connecting: bool = False,
    failed: bool = False,
) -> str:
    if connecting:
        return CLOUD_CONNECTING
    remembered = str(last_state or "").strip()
    if remembered in _TRANSIENT_STATES:
        return remembered
    provider = str(getattr(settings, "llm_provider", "") or "").strip().lower()
    enabled = bool(getattr(settings, "cloud_ai_enabled", True))
    key = str(getattr(settings, "llm_api_key", "") or "").strip()
    if not enabled or provider == "local-reasoner":
        return CLOUD_LOCAL_MODE
    if not key:
        return CLOUD_NOT_CONFIGURED
    if remembered == CLOUD_CONNECTED:
        if failed:
            return CLOUD_FAILED
        if degraded:
            return CLOUD_DEGRADED
        return CLOUD_CONNECTED
    if failed:
        return CLOUD_FAILED
    if degraded:
        return CLOUD_DEGRADED
    # A stored key is not proof the provider works. CONNECTED is only set after
    # a real authenticated generateContent success is persisted as last_state.
    return CLOUD_NOT_CONFIGURED


def state_for_error_kind(kind: str | None) -> str:
    return KIND_TO_STATE.get(kind or "", CLOUD_FAILED)


def friendly_provider_message(kind: str | None, status: int | None = None) -> str:
    if kind == "quota":
        return (
            "Gemini quota/rate limit reached. "
            "Your API key may be valid, but this Google project has temporarily exceeded its allowed usage."
        )
    if kind == "auth":
        return "Authentication failed. The API key was rejected. Check the key and try again."
    if kind == "not_found":
        return (
            "That model or endpoint is not available for this key. "
            "Choose another model. The API key itself may still be valid."
        )
    if kind == "network":
        return "Network error. KRYPTON could not reach the Gemini API."
    if kind == "invalid_url":
        return INVALID_BASE_URL
    if kind == "server" or (isinstance(status, int) and status >= 500):
        return "Gemini server error. Try again shortly."
    return "Cloud AI request failed."


def state_label(state: str) -> str:
    return {
        CLOUD_NOT_CONFIGURED: "Cloud AI is not configured",
        CLOUD_CONNECTING: "Connecting to Cloud AI",
        CLOUD_CONNECTED: "Cloud AI connected",
        CLOUD_DEGRADED: "Cloud AI is degraded",
        CLOUD_FAILED: "Cloud AI request failed",
        CLOUD_LOCAL_MODE: "Local mode",
        CLOUD_RATE_LIMITED: "Rate limited",
        CLOUD_AUTH_ERROR: "Authentication error",
        CLOUD_MODEL_ERROR: "Model or endpoint error",
        CLOUD_NETWORK_ERROR: "Network error",
    }.get(state or "", "Cloud AI is not configured")
