from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.agent import AgentContext, KryptonAgent
from backend.agent.providers import OpenAICompatibleProvider
from backend.config import Settings
from backend.main import create_app


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_multistep_list_and_remember_count(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "list workspace and remember the file count")
    names = [call["name"] for call in result["tool_calls"]]
    assert "list_workspace" in names
    assert "remember" in names
    assert result["execution"]["status"] == "complete"
    assert result["execution"]["intent"] == "tools"
    fact = agent.ctx.memory.recall("workspace_file_count")
    assert fact is not None
    assert int(fact["value"]) >= 1


def test_write_file_requires_approval_then_runs(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    pending = agent.run(None, "write notes/phase4.md with hello phase four")
    assert pending["execution"]["status"] == "awaiting_approval"
    assert pending["execution"]["pending"]["name"] == "write_file"
    target = agent.ctx.workspace.root / "notes" / "phase4.md"
    assert not target.exists()
    approved = agent.resolve_approval(pending["execution"]["id"], True)
    assert approved["execution"]["status"] == "complete"
    assert target.read_text(encoding="utf-8") == "hello phase four"
    listed = agent.ctx.memory.latest_execution(approved["session"]["id"])
    assert listed["id"] == approved["execution"]["id"]


def test_write_file_rejection(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    pending = agent.run(None, "write notes/skip.md with secret")
    denied = agent.resolve_approval(pending["execution"]["id"], False)
    assert denied["execution"]["status"] == "complete"
    assert "Declined" in denied["reply"]
    assert not (agent.ctx.workspace.root / "notes" / "skip.md").exists()


def test_execution_api(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    chat = client.post("/api/chat", json={"message": "calculate 2+2"})
    assert chat.status_code == 200
    execution = chat.json()["execution"]
    fetched = client.get(f"/api/executions/{execution['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["execution"]["status"] == "complete"
    session_id = chat.json()["session"]["id"]
    latest = client.get(f"/api/sessions/{session_id}/execution")
    assert latest.json()["execution"]["id"] == execution["id"]


def test_openai_compatible_provider_without_key(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key="",
        llm_provider="openai-compatible",
        llm_base_url="http://127.0.0.1:11434/v1",
        llm_model="llama3",
    )
    provider = OpenAICompatibleProvider(settings)
    assert provider.available is True

    class Dummy:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, url, headers=None, json=None):
            assert url.endswith("/chat/completions")
            assert json["model"] == "llama3"
            assert headers["Authorization"] == "Bearer krypton-local"

            class Response:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict:
                    return {"choices": [{"message": {"content": "local llama", "tool_calls": []}}]}

            return Response()

    monkeypatch.setattr(httpx, "Client", Dummy)
    result = provider.complete([{"role": "user", "content": "hi"}], [])
    assert result["content"] == "local llama"
    assert result["provider"] == "openai-compatible"


def test_health_lists_file_tools(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    tools = client.get("/health").json()["tools"]
    assert "write_file" in tools
    assert "delete_file" in tools
    assert "read_file" in tools
