from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.core import LocalReasoner
from backend.agent.operator import DEFAULT_POLICY, merge_policy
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


def test_health_and_version_phase12(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["jobs"] is True
    assert health["policy"] is True
    assert "command" in health["modules"]


def test_phase12_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "calculate 2*3")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_phase12_server_side_approval_enforcement(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put(
        "/api/policy",
        json={
            "approval_mode": "autonomous",
            "permissions": {"auto_read_only": True, "auto_write": True},
        },
    )
    res = client.post("/api/chat", json={"message": "write notes/p12-safety.md with enforced"})
    assert res.status_code == 200
    execution = res.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "p12-safety.md"
    assert not target.exists()

    approved = client.post(f"/api/executions/{execution['id']}/approval", json={"approved": True})
    assert approved.status_code == 200
    assert target.read_text(encoding="utf-8") == "enforced"


def test_phase12_strict_serial_execution(tmp_path: Path) -> None:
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
            "goal": "independent parallel-eligible steps",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "sg_1", "depends_on": [], "arguments": {}},
                {"name": "calculate", "subgoal_id": "sg_2", "depends_on": [], "arguments": {"expression": "20+20"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "run two ready steps", policy={"budget": {"max_steps": 5}})
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
        agent.ctx.tools.run = original  # type: ignore[method-assign]

    assert len(result["tool_calls"]) == 2
    assert max_flight == 1
    assert in_flight == 0


def test_phase12_independent_verification_governance(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    subgoal = {
        "id": "sg_p12",
        "capability": "write_file",
        "arguments": {"path": "notes/p12-verify.md", "content": "content12"},
        "expected_result": "workspace file exists at the written path",
    }
    fake_tool_ok = {
        "name": "write_file",
        "ok": True,
        "result": {"path": "notes/p12-verify.md"},
    }
    unverified = verify_subgoal(subgoal, fake_tool_ok, workspace=agent.ctx.workspace)
    assert unverified["passed"] is False

    agent.ctx.workspace.write_file("notes/p12-verify.md", "content12")
    verified = verify_subgoal(subgoal, fake_tool_ok, workspace=agent.ctx.workspace)
    assert verified["passed"] is True


def test_phase12_execution_budgets_and_policy_controls(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put(
        "/api/policy",
        json={"budget": {"max_steps": 2, "max_writes": 1}},
    )
    policy = client.get("/api/policy").json()["policy"]
    assert policy["budget"]["max_steps"] == 2
    assert policy["budget"]["max_writes"] == 1

    agent = client.app.state.agent
    live_events: list[dict[str, Any]] = []
    res = agent.run(
        None,
        "write notes/p12-budget.md with val",
        on_event=live_events.append,
        policy={"budget": {"max_writes": 0}},
    )
    assert res["execution"]["status"] != "awaiting_approval"
    target = agent.ctx.workspace.root / "notes" / "p12-budget.md"
    assert not target.exists()
    assert any(e.get("type") == "budget_exceeded" and e.get("budget") == "max_writes" for e in live_events)


def test_phase12_replay_remains_read_only(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    chat = client.post("/api/chat", json={"message": "calculate 7*8"})
    exec_id = chat.json()["execution"]["id"]
    agent = client.app.state.agent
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
