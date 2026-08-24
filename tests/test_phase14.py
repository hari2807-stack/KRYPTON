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


def test_health_and_version_phase14(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["jobs"] is True
    assert health["policy"] is True
    assert health["policy_audit"] is True
    assert health["rate_limiting"] is True
    assert health["checkpoints"] is True
    assert "command" in health["modules"]


def test_phase14_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "calculate 4*5")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_phase14_policy_rate_limit_configuration(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.put(
        "/api/policy",
        json={
            "budget": {"max_tool_calls_per_minute": 10.0},
        },
    )
    assert res.status_code == 200
    policy = res.json()["policy"]
    assert policy["budget"]["max_tool_calls_per_minute"] == 10.0


def test_phase14_policy_rate_limit_enforcement(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    live_events: list[dict[str, Any]] = []
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "three steps fast",
            "constraints": [],
            "steps": [
                {"name": "calculate", "subgoal_id": "sg_1", "arguments": {"expression": "1+1"}},
                {"name": "calculate", "subgoal_id": "sg_2", "arguments": {"expression": "2+2"}},
                {"name": "calculate", "subgoal_id": "sg_3", "arguments": {"expression": "3+3"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        # max_tool_calls_per_minute = 1 means after 1 tool call with fast time, rate limit kicks in
        res = agent.run(
            None,
            "run fast steps",
            on_event=live_events.append,
            policy={"budget": {"max_tool_calls_per_minute": 1}},
        )
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]

    assert any(
        e.get("type") == "budget_exceeded" and e.get("budget") == "max_tool_calls_per_minute"
        for e in live_events
    )


def test_phase14_checkpoint_export_and_import(tmp_path: Path) -> None:
    client1 = make_client(tmp_path / "inst1")
    # Seed client 1 with memories, tasks, workspace file, policy
    client1.post("/api/memory", json={"key": "project_phase", "value": "14", "category": "system"})
    client1.post("/api/tasks", json={"title": "Verify Phase 14 Checkpoints", "priority": "high"})
    client1.put("/api/workspace/file", json={"path": "notes/checkpoint_test.txt", "content": "cp_data_14"})
    client1.put(
        "/api/policy",
        json={
            "permissions": {"protected_paths": ["vault/"]},
            "budget": {"max_steps": 15},
        },
    )
    client1.post("/api/chat", json={"message": "calculate 7+7"})

    # Export checkpoint from client1
    export_res = client1.post("/api/system/checkpoint/export", json={})
    assert export_res.status_code == 200
    checkpoint = export_res.json()["checkpoint"]
    assert checkpoint["version"] == __version__
    assert any(f["key"] == "project_phase" for f in checkpoint.get("facts", []))
    assert any(t["title"] == "Verify Phase 14 Checkpoints" for t in checkpoint.get("tasks", []))
    assert any(f.get("path") == "notes/checkpoint_test.txt" for f in checkpoint.get("workspace", []))
    assert checkpoint["policy"]["permissions"]["protected_paths"] == ["vault/"]
    assert checkpoint["policy"]["budget"]["max_steps"] == 15

    # Import checkpoint into clean client2
    client2 = make_client(tmp_path / "inst2")
    import_res = client2.post("/api/system/checkpoint/import", json={"checkpoint": checkpoint})
    assert import_res.status_code == 200
    assert import_res.json()["status"] == "ok"
    assert import_res.json()["restored"]["facts"] >= 1
    assert import_res.json()["restored"]["workspace_files"] >= 1

    # Verify restored state in client2
    mem_res = client2.get("/api/memory").json()
    assert any(f["key"] == "project_phase" and f["value"] == "14" for f in mem_res.get("facts", []))

    ws_res = client2.get("/api/workspace/file", params={"path": "notes/checkpoint_test.txt"})
    assert ws_res.status_code == 200
    assert ws_res.json()["content"] == "cp_data_14"

    pol_res = client2.get("/api/policy").json()["policy"]
    assert pol_res["permissions"]["protected_paths"] == ["vault/"]
    assert pol_res["budget"]["max_steps"] == 15


def test_phase14_replay_remains_read_only(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    chat = client.post("/api/chat", json={"message": "calculate 9*9"})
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
