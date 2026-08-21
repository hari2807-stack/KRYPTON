from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase3_modules_and_status(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"].startswith("3.")
    assert "workspace" in health["modules"]
    status = client.get("/api/status")
    assert status.status_code == 200
    body = status.json()
    assert "current_session" in body
    assert "active_task" in body
    assert "recent_activity" in body


def test_memory_category_and_search(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    saved = client.post("/api/memory", json={"key": "owner", "value": "Agni", "category": "important"})
    assert saved.status_code == 200
    assert saved.json()["fact"]["category"] == "important"
    client.post("/api/memory", json={"key": "stack", "value": "FastAPI", "category": "project"})
    found = client.get("/api/memory", params={"q": "important"})
    keys = [item["key"] for item in found.json()["facts"]]
    assert "owner" in keys
    project = client.get("/api/memory", params={"q": "FastAPI"})
    assert any(item["key"] == "stack" for item in project.json()["facts"])


def test_workspace_mkdir_and_delete(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/workspace/mkdir", json={"path": "research/inbox"})
    assert created.status_code == 200
    written = client.put("/api/workspace/file", json={"path": "research/inbox/note.md", "content": "phase 3"})
    assert written.status_code == 200
    files = client.get("/api/workspace/files").json()["files"]
    paths = [item["path"] for item in files]
    assert "research/inbox" in paths
    assert any(item.get("parent") == "research" for item in files)
    deleted = client.delete("/api/workspace/file", params={"path": "research/inbox/note.md"})
    assert deleted.status_code == 200
    missing = client.delete("/api/workspace/file", params={"path": "research/inbox/note.md"})
    assert missing.status_code == 400


def test_task_priority_and_settings_prefs(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/tasks", json={"title": "Ship Phase 3", "priority": "high"})
    assert created.json()["task"]["priority"] == "high"
    task_id = created.json()["task"]["id"]
    patched = client.patch(f"/api/tasks/{task_id}", json={"priority": "low"})
    assert patched.json()["task"]["priority"] == "low"
    activity = client.get("/api/activity").json()["activity"]
    assert any(item["kind"] == "task" for item in activity)

    settings = client.put(
        "/api/settings",
        json={"appearance": "command-dark", "reduce_motion": True, "reveal_tool_details": False, "local_only": True},
    )
    assert settings.status_code == 200
    body = settings.json()
    assert body["appearance"] == "command-dark"
    assert body["reduce_motion"] is True
    assert body["reveal_tool_details"] is False
    assert "credits" not in body
    assert "token_limit" not in body


def test_empty_terminal_rejected(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    empty = client.post("/api/workspace/terminal", json={"command": "   "})
    assert empty.status_code == 400
    missing = client.post("/api/workspace/terminal", json={})
    assert missing.status_code == 400


def test_news_html_is_stripped() -> None:
    from backend.news import _strip

    assert _strip('<a href="https://example.com">Hello</a> world') == "Hello world"
    assert "<" not in _strip("A <b>bold</b> &amp; ready")
