from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.core import LocalReasoner
from backend.agent.operator import DEFAULT_POLICY, merge_policy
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


def test_health_and_version_phase11(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["jobs"] is True
    assert health["policy"] is True
    assert "command" in health["modules"]


def test_policy_endpoints_get_and_put(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    current = client.get("/api/policy").json()["policy"]
    assert current["approval_mode"] == "server_gates"
    assert current["permissions"]["auto_read_only"] is False
    assert current["budget"]["max_steps"] is None
    assert current["budget"]["max_writes"] is None

    updated = client.put(
        "/api/policy",
        json={
            "permissions": {"auto_read_only": True},
            "budget": {"max_steps": 5, "max_writes": 2},
        },
    ).json()["policy"]
    assert updated["permissions"]["auto_read_only"] is True
    assert updated["budget"]["max_steps"] == 5
    assert updated["budget"]["max_writes"] == 2

    fetched = client.get("/api/policy").json()["policy"]
    assert fetched["permissions"]["auto_read_only"] is True
    assert fetched["budget"]["max_steps"] == 5
    assert fetched["budget"]["max_writes"] == 2


def test_step_budget_enforcement(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "three steps",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "sg_1", "depends_on": [], "arguments": {}},
                {"name": "calculate", "subgoal_id": "sg_2", "depends_on": ["sg_1"], "arguments": {"expression": "1+1"}},
                {"name": "current_time", "subgoal_id": "sg_3", "depends_on": ["sg_2"], "arguments": {}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    live: list[dict] = []
    try:
        result = agent.run(
            None,
            "run three steps",
            on_event=live.append,
            policy={"budget": {"max_steps": 1}},
        )
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]

    assert len(result["tool_calls"]) == 1
    assert result["tool_calls"][0]["name"] == "list_workspace"
    subgoals = (result["execution"].get("operator") or {}).get("subgoals") or []
    statuses = {item["id"]: item["status"] for item in subgoals}
    assert statuses.get("sg_1") == "done"
    assert statuses.get("sg_2") == "skipped"
    assert statuses.get("sg_3") == "skipped"
    budget_events = [e for e in live if e.get("type") == "budget_exceeded"]
    assert len(budget_events) == 1
    assert budget_events[0]["budget"] == "max_steps"
    assert budget_events[0]["limit"] == 1


def test_write_budget_zero_blocks_write_execution(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    live: list[dict] = []
    result = agent.run(
        None,
        "write notes/p11-budget.md with content",
        on_event=live.append,
        policy={"budget": {"max_writes": 0}},
    )
    assert result["execution"]["status"] != "awaiting_approval"
    target = agent.ctx.workspace.root / "notes" / "p11-budget.md"
    assert not target.exists()
    subgoals = (result["execution"].get("operator") or {}).get("subgoals") or []
    assert subgoals
    assert subgoals[0]["status"] == "skipped"
    assert "budget" in subgoals[0]["rationale"].lower()
    budget_events = [e for e in live if e.get("type") == "budget_exceeded"]
    assert len(budget_events) >= 1
    assert budget_events[0]["budget"] == "max_writes"
    assert budget_events[0]["limit"] == 0


def test_per_run_policy_override_in_chat(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "multi-tool",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "sg_1", "depends_on": [], "arguments": {}},
                {"name": "calculate", "subgoal_id": "sg_2", "depends_on": ["sg_1"], "arguments": {"expression": "3*3"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        res = client.post(
            "/api/chat",
            json={
                "message": "run multi-tool",
                "policy": {"budget": {"max_steps": 1}},
            },
        )
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]

    assert res.status_code == 200
    data = res.json()
    assert len(data["tool_calls"]) == 1
    execution = data["execution"]
    operator = execution.get("operator") or {}
    assert (operator.get("policy") or {}).get("budget", {}).get("max_steps") == 1


def test_safety_invariant_server_gates_cannot_be_bypassed_by_policy(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put(
        "/api/policy",
        json={
            "permissions": {"auto_read_only": True, "auto_write": True},
            "approval_mode": "autonomous",
        },
    )
    res = client.post("/api/chat", json={"message": "write notes/bypass-test.md with secret"})
    assert res.status_code == 200
    execution = res.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "bypass-test.md"
    assert not target.exists()


def test_approval_with_write_budget_exhausted_aborts_safely(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat", json={"message": "write notes/budget-approve.md with payload"})
    exec_id = pending.json()["execution"]["id"]
    assert pending.json()["execution"]["status"] == "awaiting_approval"

    stored = client.app.state.ctx.memory.get_execution(exec_id)
    operator = stored.get("operator") or {}
    operator["policy"] = merge_policy(operator.get("policy"), {"budget": {"max_writes": 0}})
    stored["operator"] = operator
    client.app.state.ctx.memory.save_execution(stored)

    resolved = client.post(f"/api/executions/{exec_id}/approval", json={"approved": True})
    assert resolved.status_code == 200
    target = client.app.state.ctx.workspace.root / "notes" / "budget-approve.md"
    assert not target.exists()
    assert "budget" in resolved.json()["reply"].lower()


def test_operator_presence_includes_policy(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put("/api/policy", json={"budget": {"max_steps": 4}})
    presence = client.get("/api/operator").json()
    assert "policy" in presence
    assert presence["policy"]["budget"]["max_steps"] == 4


def test_phase11_serial_execution_invariant(tmp_path: Path) -> None:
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
            "goal": "independent tools",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "a", "depends_on": [], "arguments": {}},
                {"name": "calculate", "subgoal_id": "b", "depends_on": [], "arguments": {"expression": "10+10"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "two tools", policy={"budget": {"max_steps": 5}})
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
        agent.ctx.tools.run = original  # type: ignore[method-assign]

    assert len(result["tool_calls"]) == 2
    assert max_flight == 1
    assert in_flight == 0


def test_phase11_replay_still_read_only(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/chat", json={"message": "calculate 6*7"})
    exec_id = created.json()["execution"]["id"]
    agent = client.app.state.agent
    calls = {"count": 0}
    original = agent.ctx.tools.run

    def guarded(name: str, arguments: dict) -> dict:
        calls["count"] += 1
        return original(name, arguments)

    agent.ctx.tools.run = guarded  # type: ignore[method-assign]
    events = client.get(f"/api/executions/{exec_id}/events")
    assert events.status_code == 200
    assert calls["count"] == 0
