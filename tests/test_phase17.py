from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.core import LocalReasoner
from backend.agent.operator import DEFAULT_POLICY, is_tool_allowed, server_requires_approval
from backend.agent.verify import verify_subgoal
from backend.config import Settings
from backend.main import create_app
from backend.news import fetch_research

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


def test_phase17_health_and_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert "display_3d_object" in health["tools"]
    assert "get_news" in health["tools"]
    assert "write_file" in health["tools"]
    assert "read_file" in health["tools"]


def test_phase17_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "show me a 3d train")
    agent.run(None, "get news about AI")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_phase17_3d_workspace_integration(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    # User asks for a 3D train model
    result = agent.run(None, "show me a 3D train")
    assert result["execution"]["status"] == "complete"
    assert any(call["name"] == "display_3d_object" for call in result["tool_calls"])
    disp_call = next(call for call in result["tool_calls"] if call["name"] == "display_3d_object")
    assert disp_call["result"]["name"] == "train"
    assert disp_call["result"]["status"] == "displayed"
    assert "Displayed 3D train" in result["reply"]

    # Verify fallback for unspecified/generic 3d model
    res_generic = agent.run(None, "show 3d object")
    assert any(call["name"] == "display_3d_object" for call in res_generic["tool_calls"])


def test_phase17_news_reader_tool(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "what is the latest news about technology")
    assert result["execution"]["status"] == "complete"
    assert any(call["name"] == "get_news" for call in result["tool_calls"])
    news_call = next(call for call in result["tool_calls"] if call["name"] == "get_news")
    assert "status" in news_call["result"]
    assert "items" in news_call["result"]


def test_phase17_coding_agent_commands(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    # 1. "create a python file" -> requires approval because it writes a file
    created = agent.run(None, "create a Python file script.py with def add(a, b): return a + b")
    assert created["execution"]["status"] == "awaiting_approval"
    assert created["execution"]["pending"]["name"] == "write_file"
    assert created["execution"]["pending"]["arguments"]["path"] == "script.py"

    # Approve the creation
    resolved = agent.resolve_approval(created["execution"]["id"], True)
    assert resolved["execution"]["status"] == "complete"
    assert (agent.ctx.workspace.root / "script.py").exists()

    # 2. "explain this code" -> reads file without approval gate
    explained = agent.run(None, "explain this code")
    assert explained["execution"]["status"] == "complete"
    assert any(call["name"] == "read_file" for call in explained["tool_calls"])

    # 3. "fix this error" -> diagnoses with read/list
    diagnosed = agent.run(None, "fix this error")
    assert diagnosed["execution"]["status"] == "complete"
    assert any(call["name"] in {"read_file", "list_workspace"} for call in diagnosed["tool_calls"])

    # 4. "modify this file" -> requires approval gate
    modified = agent.run(None, "modify this file main.py with print('updated')")
    assert modified["execution"]["status"] == "awaiting_approval"
    assert modified["execution"]["pending"]["name"] == "write_file"


def test_phase17_unified_command_flow(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    # Both voice and typed inputs submit to /api/chat or /api/chat/stream through the same unified pipeline
    res_typed = client.post("/api/chat", json={"message": "calculate 25 * 4"})
    assert res_typed.status_code == 200
    assert "100" in res_typed.json()["reply"]

    res_stream = client.post("/api/chat/stream", json={"message": "calculate 50 * 2"})
    assert res_stream.status_code == 200
    assert "data:" in res_stream.text


def test_phase17_subgoal_verification_for_new_tools(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    # Subgoal verification for display_3d_object
    subgoal_3d = {
        "id": "sg_3d",
        "capability": "display_3d_object",
        "arguments": {"name": "car"},
        "expected_result": "3D object displayed",
    }
    v_3d = verify_subgoal(subgoal_3d, {"ok": True, "result": {"status": "displayed", "name": "car"}})
    assert v_3d["passed"] is True

    # Subgoal verification for get_news
    subgoal_news = {
        "id": "sg_news",
        "capability": "get_news",
        "arguments": {"query": "science"},
        "expected_result": "news items",
    }
    v_news = verify_subgoal(subgoal_news, {"ok": True, "result": {"status": "ok", "items": [{"title": "Article"}]}})
    assert v_news["passed"] is True
