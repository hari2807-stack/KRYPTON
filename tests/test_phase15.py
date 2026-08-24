from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.core import LocalReasoner
from backend.agent.events import contains_secret, sanitize_secret_content
from backend.agent.memory import MemoryStore, MemoryValidationError, validate_memory_record
from backend.agent.operator import DEFAULT_POLICY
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


def test_health_and_version_phase15(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["jobs"] is True
    assert health["policy"] is True
    assert health["policy_audit"] is True
    assert "memory" in health["modules"]


def test_phase15_no_new_database_tables(tmp_path: Path) -> None:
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


def test_structured_memory_record_fields(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    record = agent.ctx.memory.remember(
        key="editor_preference",
        value="vim",
        category="preferences",
        source="user",
        importance=0.9,
        confidence=0.95,
        scope="user",
    )
    assert record["key"] == "editor_preference"
    assert record["value"] == "vim"
    assert record["category"] == "preferences"
    assert record["source"] == "user"
    assert record["importance"] == 0.9
    assert record["confidence"] == 0.95
    assert record["scope"] == "user"
    assert record["created_at"]
    assert record["updated_at"]

    recalled = agent.ctx.memory.recall("editor_preference")
    assert recalled is not None
    assert recalled["key"] == "editor_preference"
    assert recalled["value"] == "vim"
    assert recalled["scope"] == "user"
    assert recalled["importance"] == 0.9
    assert recalled["confidence"] == 0.95


def test_scoped_memory_separation_and_search(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.ctx.memory.remember(key="global_name", value="Alice", scope="user", category="identity")
    agent.ctx.memory.remember(key="project_root", value="/workspace", scope="project", category="infra")
    agent.ctx.memory.remember(key="active_step", value="step_3", scope="session", category="runtime")

    user_facts = agent.ctx.memory.search_facts("", scope="user")
    assert len(user_facts) == 1
    assert user_facts[0]["key"] == "global_name"

    proj_facts = agent.ctx.memory.search_facts("", scope="project")
    assert len(proj_facts) == 1
    assert proj_facts[0]["key"] == "project_root"

    sess_facts = agent.ctx.memory.search_facts("", scope="session")
    assert len(sess_facts) == 1
    assert sess_facts[0]["key"] == "active_step"

    all_facts = agent.ctx.memory.search_facts("")
    assert len(all_facts) == 3


def test_secret_prevention_in_memory_creation(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    # Reject API key in key name
    with pytest.raises(MemoryValidationError):
        agent.ctx.memory.remember(key="openai_api_key", value="sk-abcdef1234567890abcdef1234567890")

    # Reject API key pattern in value
    with pytest.raises(MemoryValidationError):
        agent.ctx.memory.remember(key="auth_token", value="ghp_123456789012345678901234567890123456")

    # Reject secret key assignment in text
    with pytest.raises(MemoryValidationError):
        agent.ctx.memory.remember(key="notes", value="my password: SuperSecretPassword123")


def test_memory_crud_api_and_audit_telemetry(tmp_path: Path) -> None:
    client = make_client(tmp_path)

    # 1. Create memory via API
    create_res = client.post(
        "/api/memory",
        json={
            "key": "theme_mode",
            "value": "dark",
            "category": "ui",
            "scope": "user",
            "importance": 0.8,
            "confidence": 1.0,
        },
    )
    assert create_res.status_code == 200
    fact = create_res.json()["fact"]
    assert fact["key"] == "theme_mode"
    assert fact["value"] == "dark"
    assert fact["scope"] == "user"

    # 2. Retrieve single memory
    get_res = client.get("/api/memory/theme_mode")
    assert get_res.status_code == 200
    assert get_res.json()["fact"]["key"] == "theme_mode"

    # 3. Update memory via PATCH
    update_res = client.patch(
        "/api/memory/theme_mode",
        json={"value": "light", "importance": 0.7},
    )
    assert update_res.status_code == 200
    assert update_res.json()["fact"]["value"] == "light"
    assert update_res.json()["fact"]["importance"] == 0.7

    # 4. Filter memory by scope
    list_res = client.get("/api/memory?scope=user")
    assert list_res.status_code == 200
    assert any(f["key"] == "theme_mode" for f in list_res.json()["facts"])

    # 5. Check memory audit log
    audit_res = client.get("/api/memory/audit")
    assert audit_res.status_code == 200
    audit_events = audit_res.json()["audit"]
    actions = [e["action"] for e in audit_events]
    assert "memory_created" in actions
    assert "memory_retrieved" in actions
    assert "memory_updated" in actions

    # 6. Delete memory
    del_res = client.delete("/api/memory/theme_mode")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] == "theme_mode"

    # Verify 404 after delete
    get_after_del = client.get("/api/memory/theme_mode")
    assert get_after_del.status_code == 404

    # Verify memory_deleted in audit
    audit_after = client.get("/api/memory/audit").json()["audit"]
    assert any(e["action"] == "memory_deleted" and e["details"]["key"] == "theme_mode" for e in audit_after)


def test_secret_persistence_rejected_by_api(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.post(
        "/api/memory",
        json={"key": "my_secret", "value": "sk-1234567890abcdef1234567890"},
    )
    assert res.status_code == 400
    assert "sensitive secrets" in res.json()["detail"].lower()


def test_agent_tool_memory_retrieval_and_safety(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.ctx.memory.remember(key="db_host", value="10.0.0.5", category="network", scope="project")
    chat = agent.run(None, "what is my db_host")
    assert "10.0.0.5" in chat["reply"]
    assert any(call["name"] == "recall" for call in chat["tool_calls"])


def test_phase15_server_side_approval_invariants_preserved(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    res = client.post("/api/chat", json={"message": "write notes/p15-test.md with safety"})
    assert res.status_code == 200
    execution = res.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    target = client.app.state.ctx.workspace.root / "notes" / "p15-test.md"
    assert not target.exists()

    approved = client.post(f"/api/executions/{execution['id']}/approval", json={"approved": True})
    assert approved.status_code == 200
    assert target.read_text(encoding="utf-8") == "safety"


def test_phase15_single_flight_execution_preserved(tmp_path: Path) -> None:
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
            "goal": "phase 15 serial check",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "sg_1", "depends_on": [], "arguments": {}},
                {"name": "calculate", "subgoal_id": "sg_2", "depends_on": [], "arguments": {"expression": "30+30"}},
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


def test_phase15_replay_is_read_only(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    chat = client.post("/api/chat", json={"message": "calculate 11*11"})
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
