from __future__ import annotations

from ..config import Settings, load_settings
from .memory import MemoryStore
from .tools import ToolRegistry, default_tools


class AgentContext:
    """Shared runtime for a KRYPTON process."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self.memory = MemoryStore(self.settings.db_path)
        self.tools = ToolRegistry()
        default_tools(self.tools, self)
