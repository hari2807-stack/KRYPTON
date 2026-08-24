from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.dispatch import classify_modality
from backend.agent.resilience import retry_call
from backend.agent.tools import (
    CIRCUIT_BREAKER_FAILURE_THRESHOLD,
    CircuitBreakerError,
    ToolError,
    ToolSpec,
)
from backend.config import Settings
from backend.main import create_app

EXPECTED_TABLES = {
    "sessions",
    "messages",
    "facts",
    "tasks",
    "activity",
    "executions",
    "execution_events",
    "jobs",
}


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase18_health_and_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["version"] == "18.0.0"
    assert health["diagnostics"] is True
    assert health["multimodal_dispatch"] is True
    assert health["operational_resilience"] is True
    assert health["tool_health"] is True
    assert health["jobs"] is True
    assert "display_3d_object" in health["tools"]
    assert "get_news" in health["tools"]


def test_phase18_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "calculate 9*9")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_phase18_modality_classification() -> None:
    assert classify_modality("calculate 21 * 2") == "text"
    assert classify_modality("hello there", source="voice") == "voice"
    assert classify_modality("what is the latest news about fusion") == "news"
    assert classify_modality("show me a 3D train") == "visual_3d"
    assert classify_modality("create a Python file script.py with print(1)") == "code"
    assert classify_modality("remember that owner is Agni") == "memory"
    assert classify_modality("remind me to check the workspace later") == "job"
    assert classify_modality("show diagnostics and resilience heartbeat") == "system"


def test_phase18_unified_dispatch_text_voice_code_news_3d(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    typed = client.post("/api/dispatch", json={"message": "calculate 25 * 4", "source": "typed"})
    assert typed.status_code == 200
    typed_body = typed.json()
    assert "100" in typed_body["reply"]
    assert typed_body["dispatch"]["source"] == "typed"
    assert typed_body["dispatch"]["modality"] == "text"
    assert typed_body["dispatch"]["ok"] is True

    voice = client.post("/api/chat", json={"message": "hello from the microphone", "source": "voice"})
    assert voice.status_code == 200
    assert voice.json()["dispatch"]["source"] == "voice"
    assert voice.json()["dispatch"]["modality"] == "voice"

    visual = client.post("/api/dispatch", json={"message": "show me a 3D robot", "source": "ui"})
    assert visual.status_code == 200
    assert visual.json()["dispatch"]["modality"] == "visual_3d"
    assert any(call["name"] == "display_3d_object" for call in visual.json()["tool_calls"])

    news = client.post("/api/dispatch", json={"message": "get news about science", "source": "typed"})
    assert news.status_code == 200
    assert news.json()["dispatch"]["modality"] == "news"
    assert any(call["name"] == "get_news" for call in news.json()["tool_calls"])

    code = client.post("/api/chat", json={"message": "create a Python file script.py with def add(a, b): return a + b"})
    assert code.status_code == 200
    assert code.json()["dispatch"]["modality"] == "code"
    assert code.json()["execution"]["status"] == "awaiting_approval"

    listed = client.get("/api/dispatch")
    assert listed.status_code == 200
    assert len(listed.json()["dispatches"]) >= 4


def test_phase18_diagnostic_telemetry_endpoint(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.post("/api/chat", json={"message": "calculate 11*11"})
    client.post("/api/dispatch", json={"message": "what time is it in utc", "source": "voice"})

    diag = client.get("/api/diagnostics")
    assert diag.status_code == 200
    body = diag.json()
    assert body["version"] == __version__
    assert body["status"] in {"healthy", "degraded", "unavailable"}
    assert "heartbeat" in body
    assert "last" in body["heartbeat"]
    assert "subsystems" in body
    assert "agent" in body["subsystems"]
    assert "tools" in body["subsystems"]
    assert "telemetry" in body
    assert body["telemetry"]["dispatch_total"] >= 2
    assert "text" in body["telemetry"]["by_modality"]
    assert body["telemetry"]["latency_ms"]["count"] >= 2
    assert "calculate" in body["tools"]

    resilience = client.get("/api/resilience")
    assert resilience.status_code == 200
    assert resilience.json()["subsystems"]["dispatch"]["success_count"] >= 1


def test_phase18_telemetry_sanitizes_secrets(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.ctx.telemetry.record("probe", error="failed with api_key: sk-abcdef1234567890abcdef1234567890")
    events = agent.ctx.telemetry.recent_events()
    blob = str(events)
    assert "sk-abcdef1234567890abcdef1234567890" not in blob
    assert "[redacted]" in blob


def test_phase18_retry_call_recovers_transient_failure() -> None:
    attempts = {"n": 0}

    def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise TimeoutError("temporary outage")
        return "recovered"

    slept: list[float] = []
    result = retry_call(flaky, attempts=3, backoff_seconds=0.01, sleeper=slept.append)
    assert result == "recovered"
    assert attempts["n"] == 3
    assert slept == [0.01, 0.02]


def test_phase18_subsystem_isolation_and_reset(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    agent = client.app.state.agent

    def crashing_tool() -> str:
        raise RuntimeError("isolated outage")

    agent.ctx.tools.register(
        ToolSpec(
            name="crashing_tool",
            description="Always crashes",
            parameters={"type": "object", "properties": {}},
            handler=crashing_tool,
        )
    )
    for _ in range(CIRCUIT_BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(ToolError):
            agent.ctx.tools.run("crashing_tool", {})

    calc = client.post("/api/chat", json={"message": "calculate 3*3"})
    assert calc.status_code == 200
    assert "9" in calc.json()["reply"]

    diag = client.get("/api/diagnostics").json()
    assert diag["subsystems"]["tools"]["status"] == "degraded"
    assert diag["tools"]["crashing_tool"]["tripped"] is True
    assert diag["subsystems"]["memory"]["status"] == "healthy"
    assert diag["subsystems"]["workspace"]["status"] == "healthy"
    assert diag["subsystems"]["agent"]["status"] == "healthy"
    assert client.app.state.ctx.resilience.isolated("tools") is True

    remembered = client.post("/api/chat", json={"message": "remember that owner is Agni"})
    assert remembered.status_code == 200
    assert remembered.json()["execution"]["status"] == "complete"

    reset = client.post("/api/resilience/tools/reset")
    assert reset.status_code == 200
    assert reset.json()["subsystem"]["status"] == "healthy"
    missing = client.post("/api/resilience/not_a_subsystem/reset")
    assert missing.status_code == 404


def test_phase18_circuit_breaker_still_blocks_until_manual_reset(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)

    def flaky_tool() -> str:
        raise ValueError("still down")

    agent.ctx.tools.register(
        ToolSpec(
            name="flaky_tool",
            description="Fails",
            parameters={"type": "object", "properties": {}},
            handler=flaky_tool,
        )
    )
    for _ in range(CIRCUIT_BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(ToolError):
            agent.ctx.tools.run("flaky_tool", {})
    with pytest.raises(CircuitBreakerError):
        agent.ctx.tools.run("flaky_tool", {})
    metric = agent.ctx.tools.reset_health("flaky_tool")
    assert metric["tripped"] is False


def test_phase18_approval_gates_preserved(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.post("/api/chat", json={"message": "write notes/p18-safety.md with enforced"})
    assert res.status_code == 200
    execution = res.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "p18-safety.md"
    assert not target.exists()
    approved = client.post(f"/api/executions/{execution['id']}/approval", json={"approved": True})
    assert approved.status_code == 200
    assert target.read_text(encoding="utf-8") == "enforced"


def test_phase18_tasks_api_preserved(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/tasks", json={"title": "Ship Phase 18", "priority": "high"})
    assert created.status_code == 200
    task_id = created.json()["task"]["id"]
    patched = client.patch(f"/api/tasks/{task_id}", json={"status": "done"})
    assert patched.status_code == 200
    assert patched.json()["task"]["status"] == "done"
    listed = client.get("/api/tasks")
    assert any(item["id"] == task_id for item in listed.json()["tasks"])


def test_phase18_phase17_tools_still_dispatch(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    visual = agent.run(None, "show me a 3D train")
    assert any(call["name"] == "display_3d_object" for call in visual["tool_calls"])
    assert visual["dispatch"]["modality"] == "visual_3d"
    news = agent.run(None, "get news about technology")
    assert any(call["name"] == "get_news" for call in news["tool_calls"])
