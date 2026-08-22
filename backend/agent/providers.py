from __future__ import annotations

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
        }
