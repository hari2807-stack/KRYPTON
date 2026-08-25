from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..config import Settings
from .providers import LLMError, build_provider

__all__ = ["LLMClient", "LLMError"]


class LLMClient:
    """Provider-backed chat client. Default is OpenAI-compatible or the local reasoner."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.provider = build_provider(settings)

    @property
    def available(self) -> bool:
        return self.provider.available

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        return self.provider.complete(messages, tools)

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_delta: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        stream_fn = getattr(self.provider, "complete_stream", None)
        if stream_fn is None:
            result = self.chat(messages, tools)
            result["stream_fallback"] = True
            result["streamed"] = False
            return result
        try:
            return stream_fn(messages, tools, on_delta=on_delta)
        except Exception:
            result = self.chat(messages, tools)
            result["stream_fallback"] = True
            result["streamed"] = False
            return result
