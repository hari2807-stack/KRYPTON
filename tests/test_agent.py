from __future__ import annotations

from pathlib import Path

from backend.agent import AgentContext, KryptonAgent
from backend.config import Settings


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def test_calculate_and_time(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    calc = agent.run(None, "calculate 12 * 8 + 4")
    assert calc["mode"] == "local"
    assert "100" in calc["reply"]
    assert any(call["name"] == "calculate" for call in calc["tool_calls"])

    clock = agent.run(calc["session"]["id"], "what time is it in utc")
    assert any(call["name"] == "current_time" for call in clock["tool_calls"])
    assert "Current time" in clock["reply"]


def test_memory_roundtrip(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    stored = agent.run(None, "remember that owner is Agni")
    assert "owner" in stored["reply"]
    recalled = agent.run(stored["session"]["id"], "what is my owner")
    assert "Agni" in recalled["reply"]
    listed = agent.run(stored["session"]["id"], "list memory")
    assert "owner=agni" in listed["reply"].lower() or "owner=Agni" in listed["reply"]


def test_plan_and_help(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    planned = agent.run(None, "plan how I should ship the KRYPTON agent")
    assert any(call["name"] == "plan_tasks" for call in planned["tool_calls"])
    assert "1." in planned["reply"]
    help_reply = agent.run(planned["session"]["id"], "help tools")
    assert "calculate" in help_reply["reply"]


def test_reasoner_ignores_false_positives(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    chatter = agent.run(None, "this is a candidate update")
    assert chatter["tool_calls"] == []
    assert "Hello" not in chatter["reply"]

    clock = agent.run(chatter["session"]["id"], "what time is it")
    assert any(call["name"] == "current_time" for call in clock["tool_calls"])


def test_invalid_math_is_handled(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "calculate import os")
    assert result["mode"] == "local"
    assert "error" in result["reply"].lower()


def test_web_search_disabled_still_answers(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "search for FastAPI")
    assert any(call["name"] == "web_search" for call in result["tool_calls"])
    assert "unavailable" in result["reply"].lower() or "disabled" in result["reply"].lower()


def test_latest_messages_are_returned(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    session_id = None
    for index in range(12):
        result = agent.run(session_id, f"hello {index}")
        session_id = result["session"]["id"]
    messages = agent.ctx.memory.get_messages(session_id, limit=6)
    assert len(messages) == 6
    assert messages[0]["content"].startswith("hello")
    assert messages[-1]["role"] == "assistant"

