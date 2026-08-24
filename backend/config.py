from __future__ import annotations

import os
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ImportError:  # Embedded Android runtime may omit pydantic wheels.
    BaseSettings = None  # type: ignore[misc, assignment]
    SettingsConfigDict = None  # type: ignore[misc, assignment]


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    return Path(raw) if raw else default


if BaseSettings is not None:

    class Settings(BaseSettings):
        model_config = SettingsConfigDict(
            env_prefix="KRYPTON_",
            env_file=ROOT_DIR / ".env",
            env_file_encoding="utf-8",
            extra="ignore",
        )

        host: str = "127.0.0.1"
        port: int = 8000
        data_dir: Path = ROOT_DIR / "data"
        llm_api_key: str = ""
        llm_base_url: str = "https://api.openai.com/v1"
        llm_model: str = "gpt-4o-mini"
        search_enabled: bool = True
        max_tool_rounds: int = 8
        max_step_retries: int = 2
        request_timeout_seconds: float = 30.0
        llm_provider: str = "auto"
        android_bridge_url: str = ""
        llm_temperature: float = 0.6
        cloud_ai_enabled: bool = True

        def ensure_data_dir(self) -> Path:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            return self.data_dir

        @property
        def llm_configured(self) -> bool:
            if not getattr(self, "cloud_ai_enabled", True):
                return False
            if self.llm_provider == "local-reasoner":
                return False
            if self.llm_provider == "openai-compatible":
                return True
            return bool(self.llm_api_key.strip())

        @property
        def db_path(self) -> Path:
            return self.ensure_data_dir() / "krypton.db"

else:

    class Settings:  # type: ignore[no-redef]
        """Stdlib settings used when pydantic-settings cannot be packaged."""

        def __init__(self, **kwargs: Any) -> None:
            def pick(name: str, default: Any, cast=lambda value: value):
                if name in kwargs and kwargs[name] is not None:
                    return kwargs[name]
                env_name = "KRYPTON_" + name.upper()
                raw = os.environ.get(env_name)
                if raw is None or raw == "":
                    return default
                if default is False or default is True:
                    return raw.strip().lower() in {"1", "true", "yes", "on"}
                if isinstance(default, int) and not isinstance(default, bool):
                    try:
                        return int(raw)
                    except ValueError:
                        return default
                if isinstance(default, float):
                    try:
                        return float(raw)
                    except ValueError:
                        return default
                return cast(raw)

            self.host = str(pick("host", "127.0.0.1"))
            self.port = int(pick("port", 8000))
            data_dir = kwargs.get("data_dir")
            self.data_dir = Path(data_dir) if data_dir else _env_path("KRYPTON_DATA_DIR", ROOT_DIR / "data")
            self.llm_api_key = str(pick("llm_api_key", ""))
            self.llm_base_url = str(pick("llm_base_url", "https://api.openai.com/v1"))
            self.llm_model = str(pick("llm_model", "gpt-4o-mini"))
            self.search_enabled = bool(pick("search_enabled", True))
            self.max_tool_rounds = int(pick("max_tool_rounds", 8))
            self.max_step_retries = int(pick("max_step_retries", 2))
            self.request_timeout_seconds = float(pick("request_timeout_seconds", 30.0))
            self.llm_provider = str(pick("llm_provider", "auto"))
            self.android_bridge_url = str(pick("android_bridge_url", ""))
            self.llm_temperature = float(pick("llm_temperature", 0.6))
            self.cloud_ai_enabled = bool(pick("cloud_ai_enabled", True))

        def ensure_data_dir(self) -> Path:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            return self.data_dir

        @property
        def llm_configured(self) -> bool:
            if not getattr(self, "cloud_ai_enabled", True):
                return False
            if self.llm_provider == "local-reasoner":
                return False
            if self.llm_provider == "openai-compatible":
                return True
            return bool(str(self.llm_api_key).strip())

        @property
        def db_path(self) -> Path:
            return self.ensure_data_dir() / "krypton.db"


def load_settings() -> Settings:
    settings = Settings()
    settings.ensure_data_dir()
    return settings
