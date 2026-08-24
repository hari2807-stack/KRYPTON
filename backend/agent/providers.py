from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Protocol

import httpx

from ..config import Settings

LOCAL_INFERENCE_REMAINING = [
    "Select a target Android LLM runtime (llama.cpp, MLC-LLM, ExecuTorch, or MediaPipe).",
    "Package quantized model weights with the Android app for the chosen SoC.",
    "Bind the runtime (JNI/NDK or vendor API) to LocalInferenceRuntime.",
    "Enforce memory, thermal, and battery budgets before marking on-device inference ready.",
]


class LLMError(Exception):
    pass


class ModelProvider(Protocol):
    id: str

    @property
    def available(self) -> bool: ...

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]: ...


class LocalInferenceRuntime(Protocol):
    """On-device completion backend. Phase 19 ships the interface, not a packaged model."""

    name: str

    def is_ready(self) -> bool: ...

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]: ...

    def status(self) -> dict[str, Any]: ...


class UnpackagedLocalRuntime:
    """Default runtime until an Android model/runtime is packaged. Never calls a paid API."""

    name = "unpackaged"

    def is_ready(self) -> bool:
        return False

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        raise LLMError(
            "On-device local inference is not packaged yet. "
            "KRYPTON continues with the built-in local reasoner. "
            "No KRYPTON cloud server and no paid AI API are required for normal operation."
        )

    def status(self) -> dict[str, Any]:
        return {
            "ready": False,
            "runtime": self.name,
            "provider": "on-device",
            "phase": 21,
            "implemented": [
                "ModelProvider abstraction",
                "LocalInferenceRuntime interface",
                "on-device provider selection without a KRYPTON cloud server",
                "normal operation without a paid AI API",
            ],
            "remaining": list(LOCAL_INFERENCE_REMAINING),
        }


class LocalOnDeviceProvider:
    """Local-first LLM provider for on-device inference.

    available is False until a runtime binary and model weights are present.
    This provider never contacts a KRYPTON cloud and never requires a paid API.
    """

    id = "on-device"

    def __init__(self, settings: Settings, runtime: LocalInferenceRuntime | None = None) -> None:
        self.settings = settings
        self.runtime = runtime or UnpackagedLocalRuntime()

    @property
    def available(self) -> bool:
        return bool(self.runtime.is_ready())

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        if not self.available:
            raise LLMError(
                "On-device local inference is not packaged yet. "
                "Use the built-in local reasoner until a device runtime is bound."
            )
        result = self.runtime.complete(messages, tools)
        result.setdefault("provider", self.id)
        result.setdefault("model", getattr(self.settings, "llm_model", "on-device"))
        result.setdefault("streamed", False)
        return result

    def status(self) -> dict[str, Any]:
        payload = self.runtime.status()
        payload["available"] = self.available
        payload["provider"] = self.id
        return payload


def build_provider(settings: Settings) -> ModelProvider:
    """Select a completion provider. Default remains OpenAI-compatible / local reasoner."""
    name = (getattr(settings, "llm_provider", None) or "auto").strip().lower()
    if name == "on-device":
        return LocalOnDeviceProvider(settings)
    if name == "auto":
        local = LocalOnDeviceProvider(settings)
        if local.available:
            return local
        return OpenAICompatibleProvider(settings)
    return OpenAICompatibleProvider(settings)


def local_inference_status(settings: Settings | None = None) -> dict[str, Any]:
    if settings is None:
        payload = UnpackagedLocalRuntime().status()
        payload["available"] = False
        payload["provider"] = "on-device"
        return payload
    return LocalOnDeviceProvider(settings).status()


class OpenAICompatibleProvider:
    """Chat Completions API used by OpenAI, Ollama, LM Studio, vLLM, and similar servers."""

    id = "openai-compatible"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def available(self) -> bool:
        if self.settings.llm_provider == "local-reasoner":
            return False
        if self.settings.llm_provider == "openai-compatible":
            return True
        return bool(self.settings.llm_api_key.strip())

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        if not self.available:
            raise LLMError("OpenAI-compatible provider is not enabled")
        key = self.settings.llm_api_key.strip() or "krypton-local"
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": float(getattr(self.settings, "llm_temperature", 0.6) or 0.6),
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        try:
            with httpx.Client(timeout=self.settings.request_timeout_seconds) as client:
                response = client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM request failed: {exc}") from exc
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("LLM returned no choices")
        message = choices[0].get("message") or {}
        return {
            "content": message.get("content") or "",
            "tool_calls": message.get("tool_calls") or [],
            "provider": self.id,
            "model": self.settings.llm_model,
            "streamed": False,
        }

    def complete_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_delta: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if not self.available:
            raise LLMError("OpenAI-compatible provider is not enabled")
        key = self.settings.llm_api_key.strip() or "krypton-local"
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        payload: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": float(getattr(self.settings, "llm_temperature", 0.6) or 0.6),
            "stream": True,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        try:
            with httpx.Client(timeout=self.settings.request_timeout_seconds) as client:
                with client.stream("POST", url, headers=headers, json=payload) as response:
                    if response.status_code >= 400:
                        raise LLMError(f"LLM stream failed: HTTP {response.status_code}")
                    pieces: list[str] = []
                    tool_acc: dict[int, dict[str, Any]] = {}
                    for raw in response.iter_lines():
                        if not raw:
                            continue
                        line = raw.decode() if isinstance(raw, bytes) else raw
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        piece = delta.get("content") or ""
                        if piece:
                            pieces.append(piece)
                            if on_delta:
                                on_delta(piece)
                        for call in delta.get("tool_calls") or []:
                            idx = int(call.get("index") or 0)
                            slot = tool_acc.setdefault(
                                idx,
                                {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                            )
                            if call.get("id"):
                                slot["id"] = call["id"]
                            if call.get("type"):
                                slot["type"] = call["type"]
                            function = call.get("function") or {}
                            if function.get("name"):
                                slot["function"]["name"] += function["name"]
                            if function.get("arguments"):
                                slot["function"]["arguments"] += function["arguments"]
            return {
                "content": "".join(pieces),
                "tool_calls": [tool_acc[index] for index in sorted(tool_acc)],
                "provider": self.id,
                "model": self.settings.llm_model,
                "streamed": True,
            }
        except (LLMError, httpx.HTTPError, json.JSONDecodeError):
            result = self.complete(messages, tools)
            result["streamed"] = False
            result["stream_fallback"] = True
            return result
