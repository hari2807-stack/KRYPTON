from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parent.parent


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

    def ensure_data_dir(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "local-reasoner":
            return False
        if self.llm_provider == "openai-compatible":
            return True
        return bool(self.llm_api_key.strip())

    def ensure_data_dir(self) -> Path:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return self.data_dir

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key.strip())

    @property
    def db_path(self) -> Path:
        return self.ensure_data_dir() / "krypton.db"


def load_settings() -> Settings:
    settings = Settings()
    settings.ensure_data_dir()
    return settings
