from __future__ import annotations

from ..config import Settings, load_settings
from ..workspace import SettingsFile, Workspace
from .memory import MemoryStore
from .operator import DEFAULT_POLICY, merge_policy
from .runs import RunRegistry
from .tools import ToolRegistry, default_tools


class AgentContext:
    """Shared runtime for a KRYPTON process."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or load_settings()
        self.memory = MemoryStore(self.settings.db_path)
        self.workspace = Workspace(self.settings.data_dir / "workspace")
        self.settings_file = SettingsFile(self.settings.data_dir / "settings.json")
        self.policy: dict[str, Any] = merge_policy(DEFAULT_POLICY, {})
        self._apply_saved_settings()
        self.tools = ToolRegistry()
        default_tools(self.tools, self)
        self.runs = RunRegistry()

    def _apply_saved_settings(self) -> None:
        saved = self.settings_file.load()
        if saved.get("llm_api_key"):
            self.settings.llm_api_key = str(saved["llm_api_key"])
        if saved.get("llm_base_url"):
            self.settings.llm_base_url = str(saved["llm_base_url"])
        if saved.get("llm_model"):
            self.settings.llm_model = str(saved["llm_model"])
        if saved.get("llm_provider"):
            self.settings.llm_provider = str(saved["llm_provider"])
        if "search_enabled" in saved:
            self.settings.search_enabled = bool(saved["search_enabled"])
        if "policy" in saved and isinstance(saved["policy"], dict):
            self.policy = merge_policy(DEFAULT_POLICY, saved["policy"])

