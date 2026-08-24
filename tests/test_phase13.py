from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.core import LocalReasoner
from backend.agent.operator import DEFAULT_POLICY, is_path_protected, is_tool_allowed, merge_policy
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


def test_health_and_version_phase13(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["jobs"] is True
    assert health["policy"] is True
    assert health["policy_audit"] is True
    assert "command" in health["modules"]


def test_phase13_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "calculate 3*4")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_phase13_policy_audit_endpoint(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    audit_res = client.get("/api/policy/audit")
    assert audit_res.status_code == 200
    assert "audit" in audit_res.json()

    put_res = client.put(
        "/api/policy",
        json={
            "permissions": {"denied_tools": ["web_search"], "protected_paths": ["secrets/"]},
            "budget": {"max_steps": 4, "max_writes": 2, "max_duration_seconds": 30.0},
        },
    )
    assert put_res.status_code == 200
    policy = put_res.json()["policy"]
    assert policy["permissions"]["denied_tools"] == ["web_search"]
    assert policy["permissions"]["protected_paths"] == ["secrets/"]
    assert policy["budget"]["max_duration_seconds"] == 30.0

    audit_res2 = client.get("/api/policy/audit")
    audit_list = audit_res2.json()["audit"]
    assert len(audit_list) > 0
    assert any(entry.get("action") == "policy_updated" for entry in audit_list)


def test_phase13_denied_tools_policy_enforcement(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put(
        "/api/policy",
        json={
            "permissions": {"denied_tools": ["calculate"]},
        },
    )
    live_events: list[dict[str, Any]] = []
    agent = client.app.state.agent
    res = agent.run(None, "calculate 10+10", on_event=live_events.append)
    assert res["execution"]["status"] == "complete"
    assert len(res["tool_calls"]) == 0
    assert any(e.get("type") == "policy_violation" and e.get("violation_type") == "denied_tool" for e in live_events)

    audit_res = client.get("/api/policy/audit").json()["audit"]
    assert any(entry.get("action") == "tool_denied" and entry.get("details", {}).get("tool") == "calculate" for entry in audit_res)


def test_phase13_allowed_tools_whitelist_enforcement(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put(
        "/api/policy",
        json={
            "permissions": {"allowed_tools": ["current_time"]},
        },
    )
    live_events: list[dict[str, Any]] = []
    agent = client.app.state.agent
    res = agent.run(None, "calculate 5*5", on_event=live_events.append)
    assert res["execution"]["status"] == "complete"
    assert len(res["tool_calls"]) == 0
    assert any(e.get("type") == "policy_violation" and e.get("violation_type") == "denied_tool" for e in live_events)


def test_phase13_protected_paths_modification_blocking(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put(
        "/api/policy",
        json={
            "permissions": {"protected_paths": ["protected/", "secure/"]},
        },
    )
    agent = client.app.state.agent
    live_events: list[dict[str, Any]] = []
    res = agent.run(None, "write protected/config.json with secret", on_event=live_events.append)
    target = agent.ctx.workspace.root / "protected" / "config.json"
    assert not target.exists()
    assert any(e.get("type") == "policy_violation" and e.get("violation_type") == "protected_path" for e in live_events)

    audit_res = client.get("/api/policy/audit").json()["audit"]
    assert any(entry.get("action") == "protected_path_blocked" for entry in audit_res)


def test_phase13_approval_resolution_protected_path(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.post("/api/chat", json={"message": "write config/app.json with prod"})
    assert res.status_code == 200
    execution = res.json()["execution"]
    assert execution["status"] == "awaiting_approval"

    # Now update policy to protect config/
    client.put(
        "/api/policy",
        json={
            "permissions": {"protected_paths": ["config/"]},
        },
    )

    # Attempt to approve
    appr = client.post(f"/api/executions/{execution['id']}/approval", json={"approved": True})
    assert appr.status_code == 200
    target = client.app.state.ctx.workspace.root / "config" / "app.json"
    assert not target.exists()
    assert "protected" in appr.json()["reply"].lower()


def test_phase13_duration_budget_enforcement(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    live_events: list[dict[str, Any]] = []
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "multi-step task",
            "constraints": [],
            "steps": [
                {"name": "calculate", "subgoal_id": "sg_1", "arguments": {"expression": "1+1"}},
                {"name": "calculate", "subgoal_id": "sg_2", "arguments": {"expression": "2+2"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        # Set a past start time or 0-duration budget
        res = agent.run(
            None,
            "run multi step",
            on_event=live_events.append,
            policy={"budget": {"max_duration_seconds": 0.00001}},
        )
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]

    assert any(e.get("type") == "budget_exceeded" and e.get("budget") == "max_duration_seconds" for e in live_events)


def test_phase13_server_side_approval_safety_invariants(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.put(
        "/api/policy",
        json={
            "approval_mode": "autonomous",
            "permissions": {"auto_read_only": True, "auto_write": True},
        },
    )
    res = client.post("/api/chat", json={"message": "write notes/p13-safety.md with invariant"})
    assert res.status_code == 200
    execution = res.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "p13-safety.md"
    assert not target.exists()

    approved = client.post(f"/api/executions/{execution['id']}/approval", json={"approved": True})
    assert approved.status_code == 200
    assert target.read_text(encoding="utf-8") == "invariant"


def test_phase13_strict_serial_execution(tmp_path: Path) -> None:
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
                {"name": "calculate", "subgoal_id": "sg_2", "depends_on": [], "arguments": {"expression": "25+25"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "run two steps", policy={"budget": {"max_steps": 5}})
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
        agent.ctx.tools.run = original  # type: ignore[method-assign]

    assert len(result["tool_calls"]) == 2
    assert max_flight == 1
    assert in_flight == 0


def test_phase13_independent_verification_governance(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    subgoal = {
        "id": "sg_p13",
        "capability": "write_file",
        "arguments": {"path": "notes/p13-verify.md", "content": "content13"},
        "expected_result": "workspace file exists at the written path",
    }
    fake_tool_ok = {
        "name": "write_file",
        "ok": True,
        "result": {"path": "notes/p13-verify.md"},
    }
    unverified = verify_subgoal(subgoal, fake_tool_ok, workspace=agent.ctx.workspace)
    assert unverified["passed"] is False

    agent.ctx.workspace.write_file("notes/p13-verify.md", "content13")
    verified = verify_subgoal(subgoal, fake_tool_ok, workspace=agent.ctx.workspace)
    assert verified["passed"] is True


def test_phase13_replay_remains_read_only(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    chat = client.post("/api/chat", json={"message": "calculate 8*9"})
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
