from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.events import redact
from backend.agent.providers import OpenAICompatibleProvider
from backend.config import Settings
from backend.main import create_app


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def test_event_sequence_and_lifecycle(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    events: list[dict] = []
    result = agent.run(None, "calculate 4+5", on_event=events.append)
    types = [item["type"] for item in events]
    assert types[0] == "execution_started"
    assert "thinking" in types
    assert "planning" in types
    assert "tool_started" in types
    assert "tool_completed" in types
    assert "observation" in types
    assert "verification" in types
    assert types[-2:] == ["execution_completed", "final_response"]
    assert result["execution"]["status"] == "complete"
    assert "9" in (events[-1].get("text") or "")
    started = next(item for item in events if item["type"] == "tool_started")
    completed = next(item for item in events if item["type"] == "tool_completed")
    assert started["tool"] == "calculate"
    assert completed["ok"] is True
    assert "duration_ms" in completed
    assert "9" in (completed.get("summary") or "")


def test_sse_stream_matches_backend_events(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    response = client.post("/api/chat/stream", json={"message": "hello"})
    assert response.status_code == 200
    assert "text/event-stream" in response.headers.get("content-type", "")
    events = parse_sse(response.text)
    types = [item["type"] for item in events]
    assert "execution_started" in types
    assert "final_response" in types
    assert types[-1] == "stream_end"
    result = next(item for item in events if item["type"] == "result")
    assert result["execution"]["status"] == "complete"
    assert result["reply"]
    assert result["session"]["id"]


def test_approval_required_then_approve_stream(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat/stream", json={"message": "write notes/phase5.md with live stream"})
    events = parse_sse(pending.text)
    types = [item["type"] for item in events]
    assert "approval_required" in types
    assert "execution_completed" not in types
    result = next(item for item in events if item["type"] == "result")
    execution_id = result["execution"]["id"]
    assert result["execution"]["status"] == "awaiting_approval"
    assert result["execution"]["pending"]["name"] == "write_file"
    target = tmp_path / "workspace" / "notes" / "phase5.md"
    assert not target.exists()

    approved = client.post(
        f"/api/executions/{execution_id}/approval/stream",
        json={"approved": True},
    )
    assert approved.status_code == 200
    done = parse_sse(approved.text)
    done_types = [item["type"] for item in done]
    assert "tool_started" in done_types
    assert "tool_completed" in done_types
    assert "final_response" in done_types
    assert target.read_text(encoding="utf-8") == "live stream"


def test_approval_reject_stream(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat/stream", json={"message": "write notes/skip5.md with nope"})
    execution_id = next(item["execution"]["id"] for item in parse_sse(pending.text) if item["type"] == "result")
    denied = client.post(
        f"/api/executions/{execution_id}/approval/stream",
        json={"approved": False},
    )
    events = parse_sse(denied.text)
    result = next(item for item in events if item["type"] == "result")
    assert "Declined" in result["reply"]
    assert result["execution"]["status"] == "complete"
    assert not (tmp_path / "workspace" / "notes" / "skip5.md").exists()
    assert "final_response" in [item["type"] for item in events]


def test_execution_failure_is_live_event(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    events: list[dict] = []
    result = agent.run(None, "read file missing-phase5.txt", on_event=events.append)
    types = [item["type"] for item in events]
    assert "tool_started" in types
    assert "error" in types
    assert "tool_completed" in types
    failed = next(item for item in events if item["type"] == "tool_completed")
    assert failed["ok"] is False
    assert failed.get("reason") or failed.get("summary")
    assert result["execution"]["status"] == "complete"
    assert "error" in result["reply"].lower() or "failed" in result["reply"].lower() or "missing" in result["reply"].lower()


def test_multistep_stream_uses_existing_loop(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    response = client.post("/api/chat/stream", json={"message": "list workspace and remember the file count"})
    events = parse_sse(response.text)
    tools = [item["tool"] for item in events if item["type"] == "tool_started"]
    assert "list_workspace" in tools
    assert "remember" in tools
    result = next(item for item in events if item["type"] == "result")
    names = [call["name"] for call in result["tool_calls"]]
    assert names.index("list_workspace") < names.index("remember")


def test_existing_chat_endpoint_still_works(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    response = client.post("/api/chat", json={"message": "calculate 8/2"})
    assert response.status_code == 200
    body = response.json()
    assert body["execution"]["status"] == "complete"
    assert "4" in body["reply"]


def test_secrets_are_not_streamed(tmp_path: Path) -> None:
    payload = redact({"api_key": "sk-secret", "nested": {"authorization": "Bearer abc"}, "ok": "yes"})
    assert payload["api_key"] == "[redacted]"
    assert payload["nested"]["authorization"] == "[redacted]"
    assert payload["ok"] == "yes"


def test_provider_stream_success(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key="",
        llm_provider="openai-compatible",
        llm_base_url="http://127.0.0.1:11434/v1",
        llm_model="llama3",
    )
    provider = OpenAICompatibleProvider(settings)

    class StreamCM:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def iter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"hello "}}]}'
            yield 'data: {"choices":[{"delta":{"content":"stream"}}]}'
            yield "data: [DONE]"

    class Dummy:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def stream(self, method, url, headers=None, json=None):
            assert json["stream"] is True
            return StreamCM()

        def post(self, *args, **kwargs):
            raise AssertionError("non-stream complete should not be used")

    monkeypatch.setattr(httpx, "Client", Dummy)
    result = provider.complete_stream([{"role": "user", "content": "hi"}], [])
    assert result["streamed"] is True
    assert result["content"] == "hello stream"


def test_provider_stream_fallback(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key="sk-test",
        llm_provider="openai-compatible",
        llm_base_url="http://127.0.0.1:4000/v1",
        llm_model="gpt-test",
    )
    provider = OpenAICompatibleProvider(settings)

    class Dummy:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def stream(self, *args, **kwargs):
            raise httpx.ConnectError("stream unavailable")

        def post(self, url, headers=None, json=None):
            assert json.get("stream") is not True

            class Response:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict:
                    return {"choices": [{"message": {"content": "fallback-ok", "tool_calls": []}}]}

            return Response()

    monkeypatch.setattr(httpx, "Client", Dummy)
    result = provider.complete_stream([{"role": "user", "content": "hi"}], [])
    assert result["stream_fallback"] is True
    assert result["content"] == "fallback-ok"
    assert result["streamed"] is False


def test_health_reports_sse(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["streaming"] == "sse"
