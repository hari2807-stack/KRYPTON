from __future__ import annotations

from typing import Any

from ..config import Settings
from .providers import LLMError, OpenAICompatibleProvider

__all__ = ["LLMClient", "LLMError"]


class LLMClient:
    """Compatibility wrapper around the OpenAI-compatible provider."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.provider = OpenAICompatibleProvider(settings)

    @property
    def available(self) -> bool:
        return self.provider.available

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        return self.provider.complete(messages, tools)
