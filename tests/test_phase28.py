from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent.api_config import (
    CLOUD_CONNECTED,
    CLOUD_FAILED,
    CLOUD_LOCAL_MODE,
    CLOUD_NOT_CONFIGURED,
    infer_provider,
    sanitize_llm_base_url,
)
from backend.agent.llm import LLMClient
from backend.agent.operator import is_safe_workspace_write, server_requires_approval
from backend.agent.providers import raise_for_llm_response
from backend.agent import AgentContext, KryptonAgent
from backend.config import Settings
from backend.main import create_app
from backend.runtime import execute_python_source, which_python
from backend.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


class StreamingErrorResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self.reason_phrase = "Error"
        self.is_stream_consumed = False
        self._payload = payload
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        self.is_stream_consumed = True
        return self._raw

    def json(self):
        if not self.is_stream_consumed:
            raise RuntimeError("Attempted to access streaming response content, without having called 'read()'.")
        return self._payload

    @property
    def text(self) -> str:
        if not self.is_stream_consumed:
            raise RuntimeError("Attempted to access streaming response content, without having called 'read()'.")
        return self._raw.decode("utf-8")


def test_phase28_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "29.0.0"
    assert health["version"] == __version__
    assert health["cloud_state"] in {CLOUD_NOT_CONFIGURED, CLOUD_LOCAL_MODE, CLOUD_CONNECTED, CLOUD_FAILED}
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = 29" in gradle
    assert 'versionName = "29.0.0"' in gradle
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "krypton-29.0.0-debug.apk" in workflow
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "VERSION 29.0.0" in html
    assert "v=29.0.0" in html
    assert "KRYPTON AI Configuration" in html
    assert "Google Gemini" in html
    assert "gemini-3.5-flash" in html


def test_phase28_stream_error_reads_body_before_json() -> None:
    response = StreamingErrorResponse(400, {"error": {"message": "bad model"}})
    try:
        raise_for_llm_response(response, provider="Gemini")
        raise AssertionError("expected LLMError")
    except Exception as exc:
        assert "without having called" not in str(exc)
        assert "bad model" in str(exc) or "400" in str(exc)
    assert response.is_stream_consumed is True


def test_phase28_chat_stream_falls_back_without_raw_read_error(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(data_dir=tmp_path, llm_api_key="test-key", search_enabled=False)
    client = LLMClient(settings)

    def boom(*_args, **_kwargs):
        raise RuntimeError("Attempted to access streaming response content, without having called 'read()'.")

    def ok(messages, tools):
        return {"content": "pong", "tool_calls": [], "provider": "test", "model": "test", "streamed": False}

    monkeypatch.setattr(client.provider, "complete_stream", boom)
    monkeypatch.setattr(client.provider, "complete", ok)
    result = client.chat_stream([{"role": "user", "content": "hi"}], [])
    assert result["content"] == "pong"
    assert result.get("stream_fallback") is True


def test_phase28_sanitizes_pasted_curl_and_forces_gemini() -> None:
    raw = (
        'curl "https://generativelanguage.googleapis.com/v1beta/models/'
        "gemini-2.0-flash:streamGenerateContent?key=secret-test-key\""
    )
    cleaned = sanitize_llm_base_url(raw)
    assert "key=" not in cleaned
    assert "streamGenerateContent" not in cleaned
    assert "generativelanguage.googleapis.com" in cleaned
    assert infer_provider("openai-compatible", cleaned, "gpt-4o-mini") == "gemini"


def test_phase28_safe_project_writes_skip_approval(tmp_path: Path) -> None:
    assert is_safe_workspace_write("projects/python_calculator/calculator.py") is True
    assert is_safe_workspace_write("calculator.py") is True
    assert is_safe_workspace_write("notes/phase4.md") is False
    agent = KryptonAgent(AgentContext(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)))
    assert server_requires_approval("write_file", agent.ctx.tools) is True
    assert server_requires_approval("write_file", agent.ctx.tools, {"path": "projects/python_calculator/calculator.py"}) is False
    assert server_requires_approval("write_file", agent.ctx.tools, {"path": "notes/phase4.md"}) is True
    assert server_requires_approval("delete_file", agent.ctx.tools, {"path": "calculator.py"}) is True


def test_phase28_python_calculator_write_runs_without_approval(tmp_path: Path) -> None:
    agent = KryptonAgent(AgentContext(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)))
    result = agent.run(None, "Create a Python calculator.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "scaffold_project" in names or "write_file" in names
    assert result["execution"]["status"] != "awaiting_approval"
    tree = {item["path"] for item in agent.ctx.workspace.list_tree() if item["kind"] == "file"}
    assert any("calculator" in path and path.endswith(".py") for path in tree)


def test_phase28_python_runtime_does_not_require_python3_binary(tmp_path: Path) -> None:
    ws = Workspace(tmp_path / "ws")
    ws.write_file("calc.py", "print(2 + 2)\n")
    result = ws.run("python3 calc.py")
    assert result.get("code") == 0
    assert "4" in (result.get("stdout") or "")
    assert "No such file or directory" not in (result.get("stderr") or "")
    in_proc = execute_python_source("print('krypton-runtime')")
    assert in_proc["ok"] is True
    assert "krypton-runtime" in in_proc["stdout"]
    assert which_python() or in_proc["runtime"] == "in-process"


def test_phase28_generic_greetings_do_not_title_sessions(tmp_path: Path) -> None:
    agent = KryptonAgent(AgentContext(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)))
    first = agent.run(None, "Hey")
    session = first["session"]
    assert session["title"] != "Hey"
    second = agent.run(session["id"], "Python calculator bana")
    titled = second["session"]["title"]
    assert titled != "Hey"
    listed = agent.ctx.memory.list_sessions()
    hey_titles = [item["title"] for item in listed if item["title"] == "Hey"]
    assert hey_titles == []


def test_phase28_unconfigured_cloud_state_is_not_connected(tmp_path: Path) -> None:
    client = make_client(tmp_path, llm_api_key="")
    health = client.get("/health").json()
    assert health["llm_configured"] is False
    assert health["cloud_state"] in {CLOUD_NOT_CONFIGURED, CLOUD_LOCAL_MODE}
    assert health["cloud_state"] != CLOUD_CONNECTED
    tested = client.post("/api/settings/test", json={}).json()
    assert tested["ok"] is False
    assert tested["state"] == CLOUD_NOT_CONFIGURED


def test_phase28_coding_and_3d_ui_are_rebuilt() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "KRYPTON 3D" in html
    assert 'data-scene="create"' in html
    assert "code-instruction" in app
    assert "sanitizePastedUrl" in app
    assert "friendlyClientError" in app
    assert "python3 ${state.filePath}" not in app
