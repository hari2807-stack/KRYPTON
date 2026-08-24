from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.memory import MemoryStore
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


def test_events_are_persisted_with_stable_order(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "calculate 4+5")
    execution_id = result["execution"]["id"]
    events = agent.ctx.memory.list_events(execution_id)
    types = [item["type"] for item in events]
    assert types[0] == "execution_started"
    assert "planning" in types
    assert "tool_started" in types
    assert "tool_completed" in types
    assert "final_response" in types
    seqs = [item["seq"] for item in events]
    assert seqs == list(range(1, len(events) + 1))
    assert all(item.get("event_id") for item in events)
    assert all(item.get("execution_id") == execution_id for item in events)
    assert all(item.get("ts") for item in events)


def test_events_survive_reopening_the_database(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "hello")
    execution_id = result["execution"]["id"]
    first = agent.ctx.memory.list_events(execution_id)
    assert first
    reopened = MemoryStore(agent.ctx.settings.db_path)
    second = reopened.list_events(execution_id)
    assert [item["seq"] for item in second] == [item["seq"] for item in first]
    assert [item["type"] for item in second] == [item["type"] for item in first]


def test_execution_history_list_and_get(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    first = client.post("/api/chat", json={"message": "hello"})
    second = client.post("/api/chat", json={"message": "calculate 2+2"})
    listed = client.get("/api/executions")
    assert listed.status_code == 200
    runs = listed.json()["executions"]
    assert len(runs) >= 2
    ids = [item["id"] for item in runs]
    assert first.json()["execution"]["id"] in ids
    assert second.json()["execution"]["id"] in ids
    assert "resume" not in runs[0]
    execution_id = second.json()["execution"]["id"]
    fetched = client.get(f"/api/executions/{execution_id}")
    assert fetched.status_code == 200
    assert fetched.json()["execution"]["id"] == execution_id
    timeline = client.get(f"/api/executions/{execution_id}/events")
    assert timeline.status_code == 200
    events = timeline.json()["events"]
    assert events[0]["type"] == "execution_started"
    bounded = client.get(f"/api/executions/{execution_id}/events?after=1&limit=2")
    assert len(bounded.json()["events"]) <= 2
    assert all(item["seq"] > 1 for item in bounded.json()["events"])


def test_replay_is_read_only_and_does_not_run_tools(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/chat", json={"message": "calculate 6*7"})
    execution_id = created.json()["execution"]["id"]
    agent = client.app.state.agent
    calls = {"count": 0}
    original = agent.ctx.tools.run

    def guarded(name: str, arguments: dict) -> dict:
        calls["count"] += 1
        return original(name, arguments)

    agent.ctx.tools.run = guarded  # type: ignore[method-assign]
    events = client.get(f"/api/executions/{execution_id}/events")
    listed = client.get("/api/executions")
    fetched = client.get(f"/api/executions/{execution_id}")
    assert events.status_code == 200
    assert listed.status_code == 200
    assert fetched.status_code == 200
    assert calls["count"] == 0
    assert any(item["type"] == "tool_completed" for item in events.json()["events"])


def test_tool_io_recorded_and_secrets_redacted(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "calculate 1+1")
    execution_id = result["execution"]["id"]
    agent._execution_id = execution_id
    agent._emit("tool_started", tool="probe", arguments={"api_key": "sk-secret", "expression": "1+1"})
    events = agent.ctx.memory.list_events(execution_id)
    payload = json.dumps(events)
    assert "sk-secret" not in payload
    started = next(item for item in events if item["type"] == "tool_started" and item.get("tool") == "calculate")
    assert started.get("arguments", {}).get("expression")
    completed = next(item for item in events if item["type"] == "tool_completed")
    assert completed.get("ok") is True
    assert "2" in str(completed.get("summary") or "")


def test_cancel_and_retry_events_are_recorded(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    events: list[dict] = []

    def on_event(event: dict) -> None:
        events.append(event)
        if event["type"] == "tool_completed" and event.get("tool") == "list_workspace":
            agent.cancel(event.get("execution_id") or events[0]["execution_id"])

    cancelled = agent.run(None, "list workspace and remember the file count", on_event=on_event)
    stored = agent.ctx.memory.list_events(cancelled["execution"]["id"])
    types = [item["type"] for item in stored]
    assert "cancellation_requested" in types
    assert "cancelled" in types

    failed = agent.run(None, "read file notes/phase7-retry.md")
    target = agent.ctx.workspace.root / "notes" / "phase7-retry.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("ok", encoding="utf-8")
    retried = agent.retry_step(failed["execution"]["id"], tool="read_file")
    retry_events = agent.ctx.memory.list_events(retried["execution"]["id"])
    retry_types = [item["type"] for item in retry_events]
    assert "retry" in retry_types
    assert retry_types.count("tool_started") >= 2


def test_approval_events_remain_correct(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat", json={"message": "write notes/phase7.md with inspect"})
    execution_id = pending.json()["execution"]["id"]
    events = client.get(f"/api/executions/{execution_id}/events").json()["events"]
    assert any(item["type"] == "approval_required" for item in events)
    assert pending.json()["execution"]["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "phase7.md"
    assert not target.exists()
    client.post(f"/api/executions/{execution_id}/approval", json={"approved": True})
    assert target.read_text(encoding="utf-8") == "inspect"


def test_streaming_still_works_and_persists(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    response = client.post("/api/chat/stream", json={"message": "calculate 3+3"})
    live = parse_sse(response.text)
    result = next(item for item in live if item["type"] == "result")
    execution_id = result["execution"]["id"]
    stored = client.get(f"/api/executions/{execution_id}/events").json()["events"]
    assert stored[0]["type"] == "execution_started"
    assert any(item["type"] == "final_response" for item in stored)


def test_health_version_phase7(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["streaming"] == "sse"
