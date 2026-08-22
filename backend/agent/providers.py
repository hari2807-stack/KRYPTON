from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Protocol

import httpx

from ..config import Settings


class LLMError(Exception):
    pass


class ModelProvider(Protocol):
    id: str

    @property
    def available(self) -> bool: ...

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]: ...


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
            "temperature": 0.2,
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
            "temperature": 0.2,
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
