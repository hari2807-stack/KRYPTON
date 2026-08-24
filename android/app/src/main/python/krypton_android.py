"""Chaquopy entrypoint. Starts the in-process KRYPTON agent on loopback."""

from __future__ import annotations

import os
import traceback
from pathlib import Path

_STATUS = "starting"
_ERROR = ""


def status() -> str:
    return _STATUS


def error() -> str:
    return _ERROR


def start(data_dir: str, frontend_dir: str, host: str = "127.0.0.1", port: int = 8000) -> str:
    """Block while serving the local agent. Intended to run on a background thread."""
    global _STATUS, _ERROR
    _STATUS = "starting"
    _ERROR = ""
    os.environ["KRYPTON_DATA_DIR"] = str(data_dir)
    os.environ["KRYPTON_FRONTEND_DIR"] = str(frontend_dir)
    os.environ["KRYPTON_HOST"] = host
    os.environ["KRYPTON_PORT"] = str(port)
    os.environ["KRYPTON_EMBEDDED"] = "1"
    os.environ.setdefault("KRYPTON_LLM_PROVIDER", "local-reasoner")
    try:
        from backend.android_host import serve
        from backend.config import Settings

        settings = Settings(
            data_dir=Path(data_dir),
            host=host,
            port=int(port),
            llm_api_key="",
            search_enabled=True,
            llm_provider="local-reasoner",
        )
        _STATUS = "serving"
        serve(host=host, port=int(port), settings=settings, frontend=Path(frontend_dir))
        _STATUS = "stopped"
        return "stopped"
    except Exception as exc:
        _STATUS = "error"
        _ERROR = f"{exc}\n{traceback.format_exc()}"
        raise
