from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.core import LocalReasoner
from backend.agent.events import contains_secret, sanitize_secret_content
from backend.agent.operator import DEFAULT_POLICY
from backend.agent.tools import (
    CIRCUIT_BREAKER_FAILURE_THRESHOLD,
    CircuitBreakerError,
    ToolError,
    ToolSpec,
    ToolTimeoutError,
)
from backend.agent.verify import verify_subgoal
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


def test_health_and_version_phase16(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["jobs"] is True
    assert health["policy"] is True
    assert health["policy_audit"] is True
    assert health["rate_limiting"] is True
    assert health["checkpoints"] is True
    assert health["tool_health"] is True
    assert "systems" in health["modules"]


def test_phase16_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "calculate 10*10")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_tool_output_clamping(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    # Register a tool with a small max_output_chars limit for test
    def noisy_tool() -> str:
        return "A" * 5000

    agent.ctx.tools.register(
        ToolSpec(
            name="noisy_tool",
            description="Returns long text",
            parameters={"type": "object", "properties": {}},
            handler=noisy_tool,
            max_output_chars=200,
        )
    )

    result = agent.ctx.tools.run("noisy_tool", {})
    assert len(result) < 300
    assert "truncated" in result
    assert result.startswith("A" * 200)


def test_per_tool_timeout_enforcement(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)

    def slow_tool() -> str:
        time.sleep(0.5)
        return "done"

    agent.ctx.tools.register(
        ToolSpec(
            name="slow_tool",
            description="Takes too long",
            parameters={"type": "object", "properties": {}},
            handler=slow_tool,
            timeout_seconds=0.1,
        )
    )

    with pytest.raises(ToolTimeoutError) as exc_info:
        agent.ctx.tools.run("slow_tool", {})

    assert "timed out after 0.1 seconds" in str(exc_info.value)

    # Verify metrics record timeout as failure
    metrics = agent.ctx.tools.get_health("slow_tool")
    assert metrics["failure_count"] == 1
    assert metrics["total_calls"] == 1
    assert "timed out" in (metrics["last_error"] or "")


def test_tool_health_metrics_tracking(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    # Initial state
    res = client.get("/api/tools/health")
    assert res.status_code == 200
    tools = res.json()["tools"]
    assert "calculate" in tools
    assert tools["calculate"]["total_calls"] == 0
    assert tools["calculate"]["status"] == "healthy"

    # Run calculate via chat
    client.post("/api/chat", json={"message": "calculate 25+25"})

    res2 = client.get("/api/tools/health?name=calculate")
    assert res2.status_code == 200
    calc_health = res2.json()["tools"]
    assert calc_health["total_calls"] >= 1
    assert calc_health["success_count"] >= 1
    assert calc_health["failure_count"] == 0
    assert calc_health["status"] == "healthy"
    assert calc_health["last_called_at"] is not None


def test_circuit_breaker_tripping_and_manual_reset(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    agent = client.app.state.agent

    fail_count = 0

    def flaky_tool() -> str:
        nonlocal fail_count
        fail_count += 1
        raise ValueError(f"Flaky failure #{fail_count}")

    agent.ctx.tools.register(
        ToolSpec(
            name="flaky_tool",
            description="Fails consistently",
            parameters={"type": "object", "properties": {}},
            handler=flaky_tool,
        )
    )

    # Fail 3 consecutive times to trip circuit breaker
    for i in range(CIRCUIT_BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(ToolError):
            agent.ctx.tools.run("flaky_tool", {})

    # Check metrics show tripped
    metrics = agent.ctx.tools.get_health("flaky_tool")
    assert metrics["tripped"] is True
    assert metrics["status"] == "tripped"
    assert metrics["consecutive_failures"] == CIRCUIT_BREAKER_FAILURE_THRESHOLD
    assert "consecutive failures" in metrics["tripped_reason"]

    # 4th call should be immediately blocked by CircuitBreakerError without invoking the handler
    current_fails = fail_count
    with pytest.raises(CircuitBreakerError) as exc_info:
        agent.ctx.tools.run("flaky_tool", {})
    assert "circuit breaker is tripped" in str(exc_info.value)
    assert fail_count == current_fails  # Handler was not executed

    # Test manual reset endpoint
    reset_res = client.post("/api/tools/flaky_tool/reset")
    assert reset_res.status_code == 200
    after_reset = reset_res.json()["tool"]
    assert after_reset["tripped"] is False
    assert after_reset["status"] == "healthy"
    assert after_reset["consecutive_failures"] == 0

    # Test that unknown tool reset returns 404
    bad_reset = client.post("/api/tools/nonexistent_tool_xyz/reset")
    assert bad_reset.status_code == 404


def test_circuit_breaker_agent_run_resilience_and_events(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)

    def crashing_tool() -> str:
        raise RuntimeError("Simulated external service outage")

    agent.ctx.tools.register(
        ToolSpec(
            name="crashing_tool",
            description="Always crashes",
            parameters={"type": "object", "properties": {}},
            handler=crashing_tool,
        )
    )

    # Trip the circuit breaker
    for _ in range(CIRCUIT_BREAKER_FAILURE_THRESHOLD):
        try:
            agent.ctx.tools.run("crashing_tool", {})
        except ToolError:
            pass

    events: list[dict[str, Any]] = []
    # Mock planner to plan crashing_tool
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "run crashed tool",
            "constraints": [],
            "steps": [
                {"name": "crashing_tool", "subgoal_id": "sg_1", "arguments": {}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "run crashing_tool", on_event=events.append)
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]

    assert result["execution"]["status"] == "complete"
    assert any(e.get("type") == "circuit_breaker_tripped" for e in events)
    assert any("circuit breaker" in (e.get("reason") or "").lower() for e in events if e.get("type") == "error")


def test_tool_health_sanitizes_secrets(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)

    def leaking_tool() -> str:
        raise ValueError("Failed connecting with api_key: sk-abcdef1234567890abcdef1234567890")

    agent.ctx.tools.register(
        ToolSpec(
            name="leaking_tool",
            description="Fails with a secret in the exception",
            parameters={"type": "object", "properties": {}},
            handler=leaking_tool,
        )
    )

    try:
        agent.ctx.tools.run("leaking_tool", {})
    except ToolError:
        pass

    metrics = agent.ctx.tools.get_health("leaking_tool")
    assert "sk-abcdef1234567890abcdef1234567890" not in (metrics["last_error"] or "")
    assert "[redacted]" in (metrics["last_error"] or "")


def test_phase16_server_side_approval_invariants_preserved(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.post("/api/chat", json={"message": "write notes/p16-safety.md with enforced"})
    assert res.status_code == 200
    execution = res.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "p16-safety.md"
    assert not target.exists()

    approved = client.post(f"/api/executions/{execution['id']}/approval", json={"approved": True})
    assert approved.status_code == 200
    assert target.read_text(encoding="utf-8") == "enforced"


def test_phase16_single_flight_execution_preserved(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    lock = threading.Lock()
    in_flight = 0
    max_flight = 0
    original = agent.ctx.tools.run

    def guarded(name: str, arguments: dict) -> dict:
        nonlocal in_flight, max_flight
        with lock:
            in_flight += 1
            max_flight = max(max_flight, in_flight)
        try:
            return original(name, arguments)
        finally:
            with lock:
                in_flight -= 1

    agent.ctx.tools.run = guarded  # type: ignore[method-assign]
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "phase 16 serial check",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "sg_1", "depends_on": [], "arguments": {}},
                {"name": "calculate", "subgoal_id": "sg_2", "depends_on": [], "arguments": {"expression": "100+100"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "run two parallel-eligible steps")
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
        agent.ctx.tools.run = original  # type: ignore[method-assign]

    assert len(result["tool_calls"]) == 2
    assert max_flight == 1
    assert in_flight == 0


def test_phase16_replay_is_read_only(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    chat = client.post("/api/chat", json={"message": "calculate 12*12"})
    exec_id = chat.json()["execution"]["id"]
    agent = client.app.state.agent

    # Get initial call count
    before_metrics = agent.ctx.tools.get_health("calculate")
    initial_calls = before_metrics["total_calls"]

    invocations = 0
    original = agent.ctx.tools.run

    def guarded(name: str, arguments: dict) -> dict:
        nonlocal invocations
        invocations += 1
        return original(name, arguments)

    agent.ctx.tools.run = guarded  # type: ignore[method-assign]
    res = client.get(f"/api/executions/{exec_id}/events")
    assert res.status_code == 200
    assert invocations == 0

    after_metrics = agent.ctx.tools.get_health("calculate")
    assert after_metrics["total_calls"] == initial_calls
