from __future__ import annotations

import time
from collections import deque
from typing import Any

from ..config import Settings, load_settings
from ..workspace import SettingsFile, Workspace
from .android import AndroidController
from .android_platform import select_platform
from .memory import MemoryStore
from .scene import SceneGraph
from .operator import DEFAULT_POLICY, merge_policy
from .resilience import SystemResilience
from .runs import RunRegistry
from .telemetry import DiagnosticTelemetry
from .tools import ToolRegistry, default_tools


class AgentContext:
    """Shared runtime for a KRYPTON process."""

    def __init__(self, settings: Settings | None = None, android_platform: Any | None = None) -> None:
        self.settings = settings or load_settings()
        self.memory = MemoryStore(self.settings.db_path)
        self.workspace = Workspace(self.settings.data_dir / "workspace")
        self.settings_file = SettingsFile(self.settings.data_dir / "settings.json")
        self.policy: dict[str, Any] = merge_policy(DEFAULT_POLICY, {})
        self.policy_audit: list[dict[str, Any]] = []
        self.memory_audit: list[dict[str, Any]] = []
        self.resilience = SystemResilience()
        self.telemetry = DiagnosticTelemetry()
        self.android = AndroidController(platform=android_platform or select_platform(self.settings))
        self.scene = SceneGraph(persist_path=self.settings.data_dir / "scene.json")
        self.news_seen: deque[str] = deque(maxlen=48)
        self._apply_saved_settings()
        self.tools = ToolRegistry()
        default_tools(self.tools, self)
        self.runs = RunRegistry()

    def record_memory_audit(
        self,
        action: str,
        details: dict[str, Any] | None = None,
        execution_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        entry = {
            "timestamp": time.time(),
            "action": action,
            "details": details or {},
            "execution_id": execution_id,
            "session_id": session_id,
        }
        self.memory_audit.append(entry)
        if len(self.memory_audit) > 200:
            self.memory_audit = self.memory_audit[-200:]
        return entry

    def record_policy_audit(
        self,
        action: str,
        details: dict[str, Any] | None = None,
        execution_id: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        entry = {
            "timestamp": time.time(),
            "action": action,
            "details": details or {},
            "execution_id": execution_id,
            "session_id": session_id,
            "policy": dict(self.policy),
        }
        self.policy_audit.append(entry)
        if len(self.policy_audit) > 200:
            self.policy_audit = self.policy_audit[-200:]
        return entry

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
        elif saved.get("llm_api_key") and saved.get("cloud_ai_enabled", True):
            self.settings.llm_provider = "auto"
        if saved.get("llm_temperature") is not None:
            try:
                self.settings.llm_temperature = float(saved["llm_temperature"])
            except (TypeError, ValueError):
                pass
        if "cloud_ai_enabled" in saved:
            self.settings.cloud_ai_enabled = bool(saved["cloud_ai_enabled"])
        if "search_enabled" in saved:
            self.settings.search_enabled = bool(saved["search_enabled"])
        if "policy" in saved and isinstance(saved["policy"], dict):
            self.policy = merge_policy(DEFAULT_POLICY, saved["policy"])
        from .gemini import is_gemini_settings, normalize_gemini_settings

        if is_gemini_settings(self.settings) and normalize_gemini_settings(self.settings):
            saved["llm_provider"] = self.settings.llm_provider
            saved["llm_base_url"] = self.settings.llm_base_url
            saved["llm_model"] = self.settings.llm_model
            self.settings_file.save(saved)
        else:
            from .api_config import sanitize_llm_base_url, validate_llm_base_url

            cleaned, error = validate_llm_base_url(self.settings.llm_base_url)
            if cleaned and cleaned != self.settings.llm_base_url:
                self.settings.llm_base_url = cleaned
                saved["llm_base_url"] = cleaned
                self.settings_file.save(saved)
            elif error and self.settings.llm_base_url:
                extracted = sanitize_llm_base_url(self.settings.llm_base_url)
                if extracted:
                    self.settings.llm_base_url = extracted
                    saved["llm_base_url"] = extracted
                    self.settings_file.save(saved)

