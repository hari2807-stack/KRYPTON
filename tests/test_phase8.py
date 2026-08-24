from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.context_engine import MAX_MEMORIES, MAX_MESSAGES, build_operator_context
from backend.agent.core import LocalReasoner
from backend.agent.operator import (
    OPERATOR_STATES,
    classify_plan,
    classify_terminal,
    classify_tool,
)
from backend.config import Settings
from backend.main import create_app


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_context_is_bounded_and_layered(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    session_id = None
    for index in range(8):
        result = agent.run(session_id, f"hello {index}")
        session_id = result["session"]["id"]
    agent.ctx.memory.remember("project", "KRYPTON", "general")
    agent.ctx.memory.remember("api_key", "sk-secret-value", "secrets")
    context = build_operator_context(agent.ctx, session_id, "check my project workspace")
    assert context["bounded"] is True
    assert len(context["session"]) <= MAX_MESSAGES
    assert len(context["memories"]) <= MAX_MEMORIES
    assert len(context["recent_executions"]) <= 5
    assert len(context["workspace"]["files"]) <= 16
    assert "list_workspace" in context["tools"]
    assert context["memory_layers"]["short_term"] == "session"
    assert context["memory_layers"]["persistent"] == "facts"
    assert all(item["key"] != "api_key" for item in context["memories"])
    blob = str(context)
    assert "sk-secret-value" not in blob
    assert len(blob) < 20000


def test_intent_and_multi_step_workspace_plan(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    reasoner = LocalReasoner(agent)
    planned = reasoner.plan("Check my workspace and tell me what changed.")
    names = [step["name"] for step in planned["steps"]]
    assert names[0] == "list_workspace"
    assert planned["intent"] == "tools"
    assert planned["goal"]
    result = agent.run(None, "Check my workspace and tell me what changed.")
    executed = [call["name"] for call in result["tool_calls"]]
    assert "list_workspace" in executed
    assert "read_file" in executed
    assert result["execution"]["operator"]["risk_level"] == "READ_ONLY"
    assert "UNDERSTOOD" not in result["reply"]
    assert "INTENT" not in result["reply"]
    assert "workspace" in result["reply"].lower() or "file" in result["reply"].lower()
    assert all(call["ok"] is True for call in result["tool_calls"] if call["name"] == "list_workspace")


def test_risk_classification_and_terminal(tmp_path: Path) -> None:
    assert classify_tool("read_file") == "READ_ONLY"
    assert classify_tool("list_workspace") == "READ_ONLY"
    assert classify_tool("calculate") == "READ_ONLY"
    assert classify_tool("write_file") == "MODIFY"
    assert classify_tool("delete_file") == "DESTRUCTIVE"
    assert classify_plan([{"name": "read_file"}, {"name": "delete_file"}]) == "DESTRUCTIVE"
    assert classify_terminal("ls") == "READ_ONLY"
    assert classify_terminal("rm -rf /") == "DESTRUCTIVE"
    assert classify_terminal("curl http://example.com") == "DESTRUCTIVE"


def test_approval_not_bypassed_for_modify(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    pending = agent.run(None, "write notes/phase8.md with operator")
    assert pending["execution"]["status"] == "awaiting_approval"
    assert pending["execution"]["operator_state"] == "WAITING_FOR_APPROVAL"
    assert pending["execution"]["operator"]["approval_required"] is True
    assert pending["execution"]["operator"]["risk_level"] == "MODIFY"
    target = agent.ctx.workspace.root / "notes" / "phase8.md"
    assert not target.exists()
    approved = agent.resolve_approval(pending["execution"]["id"], True)
    assert approved["execution"]["status"] == "complete"
    assert target.read_text(encoding="utf-8") == "operator"


def test_operator_state_events_and_transitions(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    live: list[dict] = []
    result = agent.run(None, "calculate 9+1", on_event=live.append)
    types = [item["type"] for item in live]
    assert "context_built" in types
    assert "intent_detected" in types
    assert "plan_created" in types
    assert "risk_assessed" in types
    assert "tool_selected" in types
    assert "operator_state_changed" in types
    assert "operator_summary" in types
    states = [item["operator_state"] for item in live if item["type"] == "operator_state_changed"]
    assert "UNDERSTANDING" in states
    assert "PLANNING" in states
    assert "EXECUTING" in states
    assert "COMPLETED" in states
    assert result["execution"]["operator_state"] == "COMPLETED"
    stored = agent.ctx.memory.list_events(result["execution"]["id"])
    assert any(item["type"] == "context_built" and item.get("bounded") for item in stored)


def test_failure_handling_does_not_invent_success(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    failed = agent.run(None, "read file notes/missing-phase8.md")
    assert any(call["name"] == "read_file" and call["ok"] is False for call in failed["tool_calls"])
    assert "error" in failed["reply"].lower()
    assert "invent" in failed["reply"].lower() or "failed" in failed["reply"].lower()
    assert failed["execution"]["status"] == "complete"
    continued = agent.run(failed["session"]["id"], "continue that task")
    names = [call["name"] for call in continued["tool_calls"]]
    assert "read_file" in names
    assert any(call["name"] == "read_file" and call["ok"] is False for call in continued["tool_calls"])


def test_simple_math_stays_concise(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "calculate 4+5")
    assert "9.0" in result["reply"]
    assert "UNDERSTOOD" not in result["reply"]


def test_health_version_phase8(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert "UNDERSTANDING" in health["operator_states"]
    assert set(OPERATOR_STATES) <= set(health["operator_states"])
    chat = client.post("/api/chat", json={"message": "calculate 2+2"})
    execution = chat.json()["execution"]
    assert execution["operator_state"] == "COMPLETED"
    events = client.get(f"/api/executions/{execution['id']}/events").json()["events"]
    assert any(item["type"] == "plan_created" for item in events)
