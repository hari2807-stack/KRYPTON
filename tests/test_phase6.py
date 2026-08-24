from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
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


def test_start_execution_has_run_state(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    response = client.post("/api/chat", json={"message": "hello"})
    assert response.status_code == 200
    execution = response.json()["execution"]
    assert execution["status"] == "complete"
    assert execution["run_state"] == "completed"
    fetched = client.get(f"/api/executions/{execution['id']}")
    assert fetched.json()["execution"]["run_state"] == "completed"


def test_sse_still_streams_live_events(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    response = client.post("/api/chat/stream", json={"message": "calculate 3+4"})
    events = parse_sse(response.text)
    types = [item["type"] for item in events]
    assert types[0] == "execution_started"
    assert "tool_started" in types
    assert "final_response" in types
    result = next(item for item in events if item["type"] == "result")
    assert result["execution"]["run_state"] == "completed"


def test_cancel_stops_remaining_tools(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    events: list[dict] = []

    def on_event(event: dict) -> None:
        events.append(event)
        if event["type"] == "tool_completed" and event.get("tool") == "list_workspace":
            agent.cancel(event.get("execution_id") or events[0]["execution_id"])

    result = agent.run(None, "list workspace and remember the file count", on_event=on_event)
    names = [call["name"] for call in result["tool_calls"]]
    assert "list_workspace" in names
    assert "remember" not in names
    assert result["execution"]["status"] == "cancelled"
    assert result["execution"]["run_state"] == "cancelled"
    stored = agent.ctx.memory.get_execution(result["execution"]["id"])
    assert stored["status"] == "cancelled"
    assert stored["run_state"] == "cancelled"
    types = [item["type"] for item in events]
    assert "cancellation_requested" in types
    assert "cancelled" in types


def test_http_cancel_persists_and_stops_worker(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    agent = client.app.state.agent
    original = agent.ctx.tools.run
    started = threading.Event()

    def slow_run(name: str, arguments: dict) -> dict:
        if name == "list_workspace":
            started.set()
            time.sleep(0.35)
        return original(name, arguments)

    agent.ctx.tools.run = slow_run  # type: ignore[method-assign]
    box: dict = {}

    def worker() -> None:
        box["response"] = client.post(
            "/api/chat/stream",
            json={"message": "list workspace and remember the file count"},
        )

    thread = threading.Thread(target=worker)
    thread.start()
    assert started.wait(timeout=2)
    sessions = agent.ctx.memory.list_sessions()
    execution = agent.ctx.memory.latest_execution(sessions[0]["id"])
    cancelled = client.post(f"/api/executions/{execution['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["execution"]["status"] in {"cancelling", "cancelled"}
    thread.join(timeout=3)
    events = parse_sse(box["response"].text)
    types = [item["type"] for item in events]
    assert "cancellation_requested" in types or "cancelled" in types
    result = next(item for item in events if item["type"] == "result")
    assert result["execution"]["status"] == "cancelled"
    names = [call["name"] for call in result["tool_calls"]]
    assert "remember" not in names
    persisted = client.get(f"/api/executions/{execution['id']}").json()["execution"]
    assert persisted["status"] == "cancelled"
    assert persisted["run_state"] == "cancelled"


def test_failed_step_then_retry_succeeds(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    failed = agent.run(None, "read file notes/phase6-retry.md")
    assert any(call["name"] == "read_file" and call["ok"] is False for call in failed["tool_calls"])
    assert failed["execution"]["status"] == "complete"
    target = agent.ctx.workspace.root / "notes" / "phase6-retry.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("retry-ok", encoding="utf-8")
    events: list[dict] = []
    retried = agent.retry_step(failed["execution"]["id"], tool="read_file", on_event=events.append)
    assert any(call["name"] == "read_file" and call["ok"] is True for call in retried["tool_calls"])
    assert "retry-ok" in retried["reply"] or "phase6-retry.md" in retried["reply"]
    assert retried["execution"]["run_state"] == "completed"
    types = [item["type"] for item in events]
    assert "retry" in types
    assert "tool_started" in types
    assert "final_response" in types


def test_retry_limit_prevents_loops(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    failed = agent.run(None, "read file missing-phase6.txt")
    execution_id = failed["execution"]["id"]
    agent.retry_step(execution_id, tool="read_file")
    agent.retry_step(execution_id, tool="read_file")
    try:
        agent.retry_step(execution_id, tool="read_file")
        raise AssertionError("retry limit should reject a third attempt")
    except ValueError as exc:
        assert "limit" in str(exc).lower()


def test_retry_stream_endpoint(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    failed = client.post("/api/chat", json={"message": "read file notes/stream-retry.md"})
    execution_id = failed.json()["execution"]["id"]
    root = client.app.state.ctx.workspace.root
    path = root / "notes" / "stream-retry.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("from stream retry", encoding="utf-8")
    response = client.post(f"/api/executions/{execution_id}/retry/stream", json={"tool": "read_file"})
    assert response.status_code == 200
    events = parse_sse(response.text)
    assert "retry" in [item["type"] for item in events]
    result = next(item for item in events if item["type"] == "result")
    assert result["execution"]["run_state"] == "completed"


def test_approval_still_required_after_phase6(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat", json={"message": "write notes/phase6.md with controlled"})
    execution = pending.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "phase6.md"
    assert not target.exists()
    approved = client.post(f"/api/executions/{execution['id']}/approval", json={"approved": True})
    assert approved.json()["execution"]["status"] == "complete"
    assert target.read_text(encoding="utf-8") == "controlled"


def test_cancel_awaiting_approval_does_not_write(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat", json={"message": "write notes/phase6-cancel.md with nope"})
    execution_id = pending.json()["execution"]["id"]
    cancelled = client.post(f"/api/executions/{execution_id}/cancel")
    assert cancelled.status_code == 200
    body = cancelled.json()["execution"]
    assert body["status"] == "cancelled"
    assert not (client.app.state.ctx.workspace.root / "notes" / "phase6-cancel.md").exists()


def test_health_version_phase6(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["streaming"] == "sse"
    assert "cancelled" in health["run_states"]
