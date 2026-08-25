from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_health_and_frontend(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert "calculate" in body["tools"]

    home = client.get("/")
    assert home.status_code == 200
    assert "KRYPTON" in home.text
    assert 'data-view="workspace"' in home.text
    assert 'data-view="command"' in home.text

    tools = client.get("/api/tools")
    assert tools.status_code == 200
    assert len(tools.json()["tools"]) >= 6


def test_chat_api_and_sessions(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/sessions", json={"title": "Ops"})
    assert created.status_code == 200
    session_id = created.json()["session"]["id"]

    chat = client.post("/api/chat", json={"session_id": session_id, "message": "calculate 7*6"})
    assert chat.status_code == 200
    payload = chat.json()
    assert "42" in payload["reply"]
    assert payload["session"]["title"] == "Ops"

    untitled = client.post("/api/chat", json={"message": "hello"})
    assert untitled.status_code == 200
    assert untitled.json()["session"]["title"] in {"New session", "hello"}

    messages = client.get(f"/api/sessions/{session_id}/messages")
    assert messages.status_code == 200
    assert len(messages.json()["messages"]) == 2

    empty = client.post("/api/chat", json={"session_id": session_id, "message": "   "})
    assert empty.status_code == 400

def test_missing_session_and_delete(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    missing = client.get("/api/sessions/not-a-real-session/messages")
    assert missing.status_code == 404

    created = client.post("/api/sessions", json={"title": "Temp"})
    session_id = created.json()["session"]["id"]
    listed_empty = client.get("/api/sessions")
    assert listed_empty.json()["sessions"] == []
    client.post("/api/chat", json={"session_id": session_id, "message": "hello"})
    listed = client.get("/api/sessions")
    assert any(item["id"] == session_id for item in listed.json()["sessions"])
    deleted = client.delete(f"/api/sessions/{session_id}")
    assert deleted.status_code == 200
    gone = client.get(f"/api/sessions/{session_id}/messages")
    assert gone.status_code == 404

    home = client.get("/")
    assert 'id="menu-toggle"' in home.text
    assert 'id="close-rail"' in home.text
    icon = client.get("/favicon.svg")
    assert icon.status_code == 200
    ico = client.get("/favicon.ico")
    assert ico.status_code == 200



def test_memory_api(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    saved = client.post("/api/memory", json={"key": "project", "value": "KRYPTON"})
    assert saved.status_code == 200
    listed = client.get("/api/memory")
    assert listed.json()["facts"][0]["value"] == "KRYPTON"
    deleted = client.delete("/api/memory/project")
    assert deleted.status_code == 200
    missing = client.delete("/api/memory/project")
    assert missing.status_code == 404
