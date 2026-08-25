"""Native Google Gemini generateContent provider.

Uses the Gemini REST API directly:

    POST {base}/models/{model}:generateContent
    Header: x-goog-api-key

not the OpenAI-compatible /v1beta/openai/chat/completions shim, and never
appends a second /v1beta path.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx

from ..config import Settings
from .providers import LLMError, infer_llm_error_kind, raise_for_llm_response

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
DEFAULT_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

# Retired or superseded model IDs. gemini-2.0-flash was shut down 1 Jun 2026.
OBSOLETE_GEMINI_MODELS = {
    "gemini-2.0-flash",
    "gemini-2.0-flash-001",
    "gemini-2.0-flash-exp",
    "gemini-2.0-flash-exp-image-generation",
    "gemini-1.5-flash",
    "gemini-1.5-flash-latest",
    "gemini-1.5-flash-001",
    "gemini-1.5-flash-002",
    "gemini-1.5-flash-8b",
    "gemini-1.5-pro",
    "gemini-1.5-pro-latest",
    "gemini-1.5-pro-001",
    "gemini-1.5-pro-002",
    "gemini-1.0-pro",
    "gemini-pro",
    "gemini-pro-vision",
}

# Currently supported fast models, preferred first. Tried automatically when the
# selected model is unavailable. Do not include shut-down 2.0 Flash IDs.
GEMINI_FALLBACK_MODELS = (
    DEFAULT_GEMINI_MODEL,
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-flash-latest",
)

_GEMINI_HOSTS = ("generativelanguage.googleapis.com", "ai.google.dev")
_STRIP_SUFFIXES = (
    "/openai/v1/chat/completions",
    "/openai/chat/completions",
    "/v1/chat/completions",
    "/chat/completions",
    "/openai/v1",
    "/openai",
    "/models",
)


def is_gemini_settings(settings: Settings) -> bool:
    name = (getattr(settings, "llm_provider", None) or "").strip().lower()
    if name in {"local-reasoner", "on-device"}:
        return False
    if name in {"gemini", "google", "google-gemini", "google_genai", "google-ai", "google_ai"}:
        return True
    url = (getattr(settings, "llm_base_url", None) or "").lower()
    return any(host in url for host in _GEMINI_HOSTS)


def strip_model_prefix(model: str) -> str:
    name = (model or "").strip()
    if name.startswith("models/"):
        return name[7:]
    return name


def is_obsolete_gemini_model(model: str) -> bool:
    name = strip_model_prefix(model).lower()
    if not name:
        return True
    if name in OBSOLETE_GEMINI_MODELS:
        return True
    if name.startswith("gemini-1."):
        return True
    if name.startswith("gemini-2.0-flash") and "lite" not in name:
        return True
    return False


def canonicalize_gemini_model(model: str | None) -> str:
    name = strip_model_prefix(model or "")
    if is_obsolete_gemini_model(name):
        return DEFAULT_GEMINI_MODEL
    return name or DEFAULT_GEMINI_MODEL


def normalize_gemini_base(url: str | None) -> str:
    """Return the Gemini API root such as https://host/v1beta, never .../v1beta/v1beta."""
    from .api_config import sanitize_llm_base_url

    raw = sanitize_llm_base_url(url or "") or (url or "").strip() or DEFAULT_GEMINI_BASE
    parsed = urlparse(raw)
    path = parsed.path or ""
    # Repair truncated UI values like /v1be or /v1bet.
    path = re.sub(r"/v1be$", "/v1beta", path)
    path = re.sub(r"/v1bet$", "/v1beta", path)
    lowered = path.rstrip("/")
    for suffix in _STRIP_SUFFIXES:
        if lowered.endswith(suffix):
            lowered = lowered[: -len(suffix)]
            break
    lowered = lowered.rstrip("/")
    # Collapse duplicate version segments.
    lowered = re.sub(r"(/v1beta)+", "/v1beta", lowered)
    lowered = re.sub(r"(/v1)(?!beta)", "/v1", lowered)
    if "/v1beta" in lowered:
        lowered = lowered[: lowered.find("/v1beta") + len("/v1beta")]
    elif re.search(r"/v1$", lowered):
        pass
    else:
        host = (parsed.netloc or "").lower()
        if any(item in host for item in _GEMINI_HOSTS) or not lowered:
            lowered = (lowered.rstrip("/") + "/v1beta") if lowered else "/v1beta"
        else:
            lowered = lowered.rstrip("/") + "/v1beta"
    host = parsed.netloc or "generativelanguage.googleapis.com"
    scheme = parsed.scheme or "https"
    return urlunparse((scheme, host, lowered, "", "", "")).rstrip("/")


def normalize_gemini_settings(settings: Settings) -> bool:
    """Rewrite Gemini provider/base/model in place. Return True if anything changed."""
    if not is_gemini_settings(settings):
        return False
    changed = False
    new_base = normalize_gemini_base(getattr(settings, "llm_base_url", "") or "")
    if new_base != settings.llm_base_url:
        settings.llm_base_url = new_base
        changed = True
    provider = (getattr(settings, "llm_provider", None) or "").strip().lower()
    if provider not in {"gemini", "google", "google-gemini"}:
        settings.llm_provider = "gemini"
        changed = True
    new_model = canonicalize_gemini_model(getattr(settings, "llm_model", "") or "")
    if new_model != settings.llm_model:
        settings.llm_model = new_model
        changed = True
    return changed


def gemini_headers(api_key: str, *, stream: bool = False) -> dict[str, str]:
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }
    if stream:
        headers["Accept"] = "text/event-stream"
    return headers


def generate_content_url(base: str, model: str) -> str:
    root = normalize_gemini_base(base)
    name = strip_model_prefix(model)
    return f"{root}/models/{name}:generateContent"


def stream_generate_content_url(base: str, model: str) -> str:
    root = normalize_gemini_base(base)
    name = strip_model_prefix(model)
    return f"{root}/models/{name}:streamGenerateContent?alt=sse"


def list_models_url(base: str) -> str:
    return f"{normalize_gemini_base(base)}/models"


def _text_of(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for item in content:
            if isinstance(item, str):
                chunks.append(item)
            elif isinstance(item, dict):
                if item.get("text"):
                    chunks.append(str(item["text"]))
                elif item.get("type") == "text" and item.get("text"):
                    chunks.append(str(item["text"]))
        return "".join(chunks)
    return str(content)


def _parts_from_content(content: Any) -> list[dict[str, Any]]:
    if content is None:
        return []
    if isinstance(content, str):
        return [{"text": content}] if content else []
    if isinstance(content, list):
        parts: list[dict[str, Any]] = []
        for item in content:
            if isinstance(item, str) and item:
                parts.append({"text": item})
            elif isinstance(item, dict):
                if item.get("text"):
                    parts.append({"text": str(item["text"])})
                elif item.get("inline_data") or item.get("inlineData"):
                    parts.append({"inlineData": item.get("inlineData") or item.get("inline_data")})
                elif item.get("type") == "image_url":
                    url = ""
                    image = item.get("image_url")
                    if isinstance(image, dict):
                        url = str(image.get("url") or "")
                    elif isinstance(image, str):
                        url = image
                    if url.startswith("data:") and "," in url:
                        header, data = url.split(",", 1)
                        mime = "image/jpeg"
                        if "image/" in header:
                            mime = header.split(":", 1)[1].split(";", 1)[0] or mime
                        parts.append({"inlineData": {"mimeType": mime, "data": data}})
        return parts
    text = str(content)
    return [{"text": text}] if text else []


def openai_tools_to_gemini(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    declarations: list[dict[str, Any]] = []
    for tool in tools:
        fn = tool.get("function") if isinstance(tool, dict) else None
        if not isinstance(fn, dict):
            fn = tool if isinstance(tool, dict) else {}
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        entry: dict[str, Any] = {
            "name": name,
            "description": str(fn.get("description") or ""),
        }
        params = fn.get("parameters")
        if isinstance(params, dict) and params:
            entry["parameters"] = params
        declarations.append(entry)
    if not declarations:
        return None
    return [{"functionDeclarations": declarations}]


def openai_messages_to_gemini(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    system_chunks: list[str] = []
    contents: list[dict[str, Any]] = []
    for message in messages:
        role = str(message.get("role") or "user")
        content = message.get("content")
        if role == "system":
            text = _text_of(content)
            if text:
                system_chunks.append(text)
            continue
        if role == "tool":
            name = str(message.get("name") or "tool")
            payload = content
            if isinstance(payload, str):
                try:
                    parsed = json.loads(payload)
                    payload = parsed if isinstance(parsed, dict) else {"result": parsed}
                except json.JSONDecodeError:
                    payload = {"result": payload}
            elif not isinstance(payload, dict):
                payload = {"result": payload}
            contents.append(
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": name, "response": payload}}],
                }
            )
            continue
        parts: list[dict[str, Any]] = []
        gemini_role = "model" if role == "assistant" else "user"
        parts.extend(_parts_from_content(content))
        if role == "assistant":
            for call in message.get("tool_calls") or []:
                fn = call.get("function") or {}
                raw_args = fn.get("arguments") or {}
                if isinstance(raw_args, str):
                    try:
                        raw_args = json.loads(raw_args) if raw_args else {}
                    except json.JSONDecodeError:
                        raw_args = {"raw": raw_args}
                if not isinstance(raw_args, dict):
                    raw_args = {"value": raw_args}
                parts.append({"functionCall": {"name": fn.get("name") or "tool", "args": raw_args}})
        if parts:
            contents.append({"role": gemini_role, "parts": parts})
    if not contents:
        contents = [{"role": "user", "parts": [{"text": "Hello"}]}]
    return "\n\n".join(system_chunks).strip(), contents


def parse_gemini_response(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise LLMError("Gemini returned a non-object response")
    if data.get("error"):
        err = data["error"]
        message = err.get("message") if isinstance(err, dict) else str(err)
        status = err.get("code") if isinstance(err, dict) else None
        kind, retryable = infer_llm_error_kind(str(message), status)
        raise LLMError(
            f"Gemini HTTP {status or '?'}: {message}",
            status_code=int(status) if status else None,
            kind=kind,
            retryable_model=retryable,
        )
    candidates = data.get("candidates") or []
    if not candidates:
        feedback = data.get("promptFeedback") or data.get("prompt_feedback") or {}
        reason = feedback.get("blockReason") or feedback.get("block_reason") or "empty candidates"
        raise LLMError(f"Gemini returned no candidates ({reason})")
    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    texts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for index, part in enumerate(parts):
        if not isinstance(part, dict):
            continue
        if part.get("text"):
            texts.append(str(part["text"]))
        call = part.get("functionCall") or part.get("function_call")
        if call:
            args = call.get("args") or {}
            tool_calls.append(
                {
                    "id": f"gemini_call_{index}_{call.get('name') or 'fn'}",
                    "type": "function",
                    "function": {
                        "name": call.get("name") or "tool",
                        "arguments": json.dumps(args if isinstance(args, dict) else {"value": args}),
                    },
                }
            )
    return {"content": "".join(texts), "tool_calls": tool_calls}


def models_to_try(requested: str) -> list[str]:
    ordered: list[str] = []
    if requested and not is_obsolete_gemini_model(requested):
        ordered.append(strip_model_prefix(requested))
    for name in GEMINI_FALLBACK_MODELS:
        if name not in ordered:
            ordered.append(name)
    return ordered


def pick_listed_flash_models(payload: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for item in payload.get("models") or []:
        raw = strip_model_prefix(str(item.get("name") or ""))
        methods = item.get("supportedGenerationMethods") or item.get("supported_generation_methods") or []
        if methods and "generateContent" not in methods:
            continue
        lowered = raw.lower()
        if not lowered.startswith("gemini"):
            continue
        if any(skip in lowered for skip in ("embed", "imagen", "veo", "tts", "native-audio", "image", "robotics")):
            continue
        if is_obsolete_gemini_model(raw):
            continue
        names.append(raw)
    preferred = [name for name in GEMINI_FALLBACK_MODELS if name in names]
    extra = [name for name in names if name not in preferred and "flash" in name.lower()]
    return preferred + extra


class GeminiProvider:
    """Google Gemini generateContent / streamGenerateContent client."""

    id = "gemini"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        normalize_gemini_settings(settings)

    @property
    def available(self) -> bool:
        if (getattr(self.settings, "llm_provider", "") or "").strip().lower() == "local-reasoner":
            return False
        if not getattr(self.settings, "cloud_ai_enabled", True):
            return False
        return bool(str(self.settings.llm_api_key or "").strip())

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        return self._complete_with_fallback(messages, tools, stream=False)

    def complete_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_delta: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        try:
            return self._complete_with_fallback(messages, tools, stream=True, on_delta=on_delta)
        except LLMError:
            result = self.complete(messages, tools)
            result["streamed"] = False
            result["stream_fallback"] = True
            return result
        except Exception:
            result = self.complete(messages, tools)
            result["streamed"] = False
            result["stream_fallback"] = True
            return result

    def _complete_with_fallback(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        stream: bool,
        on_delta: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if not self.available:
            raise LLMError("Gemini provider is not enabled. Enter a Google Gemini API key.")
        requested = canonicalize_gemini_model(self.settings.llm_model)
        candidates = models_to_try(self.settings.llm_model)
        last_error: LLMError | None = None
        tried: list[str] = []
        for model in candidates:
            tried.append(model)
            try:
                result = self._generate(messages, tools, model=model, stream=stream, on_delta=on_delta)
                self.settings.llm_model = model
                result["tried_models"] = tried
                result["requested_model"] = requested
                return result
            except LLMError as exc:
                last_error = exc
                if exc.kind == "auth" or exc.kind == "quota":
                    raise
                if not exc.retryable_model:
                    raise
        listed = self._list_supported_models()
        for model in listed:
            if model in tried:
                continue
            tried.append(model)
            try:
                result = self._generate(messages, tools, model=model, stream=stream, on_delta=on_delta)
                self.settings.llm_model = model
                result["tried_models"] = tried
                result["requested_model"] = requested
                return result
            except LLMError as exc:
                last_error = exc
                if exc.kind == "auth" or exc.kind == "quota":
                    raise
                if not exc.retryable_model:
                    raise
        if last_error is not None:
            raise last_error
        raise LLMError(
            "No currently supported Gemini model accepted generateContent.",
            kind="not_found",
            retryable_model=False,
        )

    def _generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        model: str,
        stream: bool,
        on_delta: Callable[[str], None] | None,
    ) -> dict[str, Any]:
        key = str(self.settings.llm_api_key or "").strip()
        system, contents = openai_messages_to_gemini(messages)
        payload: dict[str, Any] = {"contents": contents}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        gemini_tools = openai_tools_to_gemini(tools)
        if gemini_tools:
            payload["tools"] = gemini_tools
        temperature = float(getattr(self.settings, "llm_temperature", 0.6) or 0.6)
        payload["generationConfig"] = {"temperature": temperature}
        timeout = self.settings.request_timeout_seconds
        if stream:
            return self._stream(key, model, payload, timeout, on_delta)
        url = generate_content_url(self.settings.llm_base_url, model)
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(url, headers=gemini_headers(key), json=payload)
                raise_for_llm_response(response, provider="Gemini")
                data = response.json()
        except LLMError:
            raise
        except httpx.HTTPError as exc:
            raise LLMError(f"Gemini request failed: {exc}", kind="network") from exc
        parsed = parse_gemini_response(data if isinstance(data, dict) else {})
        parsed.update({"provider": self.id, "model": model, "streamed": False})
        return parsed

    def _stream(
        self,
        key: str,
        model: str,
        payload: dict[str, Any],
        timeout: float,
        on_delta: Callable[[str], None] | None,
    ) -> dict[str, Any]:
        url = stream_generate_content_url(self.settings.llm_base_url, model)
        pieces: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        try:
            with httpx.Client(timeout=timeout) as client:
                with client.stream("POST", url, headers=gemini_headers(key, stream=True), json=payload) as response:
                    raise_for_llm_response(response, provider="Gemini")
                    for raw in response.iter_lines():
                        if not raw:
                            continue
                        line = raw.decode() if isinstance(raw, bytes) else raw
                        data = line[5:].strip() if line.startswith("data:") else line.strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("error"):
                            parse_gemini_response(chunk)
                        parsed = parse_gemini_response(chunk) if chunk.get("candidates") else {"content": "", "tool_calls": []}
                        piece = parsed.get("content") or ""
                        if piece:
                            pieces.append(piece)
                            if on_delta:
                                on_delta(piece)
                        for call in parsed.get("tool_calls") or []:
                            tool_calls.append(call)
        except LLMError:
            raise
        except httpx.HTTPError as exc:
            raise LLMError(f"Gemini stream failed: {exc}", kind="network") from exc
        except RuntimeError as exc:
            raise LLMError(f"Gemini stream failed: {exc}", kind="error", retryable_model=True) from exc
        if not pieces and not tool_calls:
            raise LLMError("Gemini stream returned no content", kind="error", retryable_model=True)
        return {
            "content": "".join(pieces),
            "tool_calls": tool_calls,
            "provider": self.id,
            "model": model,
            "streamed": True,
        }

    def _list_supported_models(self) -> list[str]:
        key = str(self.settings.llm_api_key or "").strip()
        url = list_models_url(self.settings.llm_base_url)
        try:
            with httpx.Client(timeout=min(15.0, self.settings.request_timeout_seconds)) as client:
                response = client.get(url, headers=gemini_headers(key))
                if int(getattr(response, "status_code", 200) or 200) >= 400:
                    return []
                data = response.json()
        except (httpx.HTTPError, json.JSONDecodeError, ValueError):
            return []
        if not isinstance(data, dict):
            return []
        return pick_listed_flash_models(data)
