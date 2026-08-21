from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.workspace import Workspace, WorkspaceError


def make_client(tmp_path: Path, search_enabled: bool = False) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=search_enabled)
    return TestClient(create_app(settings))


def test_status_and_workspace(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    status = client.get("/api/status")
    assert status.status_code == 200
    body = status.json()
    assert "command" in client.get("/health").json()["modules"]
    assert body["counts"]["files"] >= 1

    files = client.get("/api/workspace/files")
    assert files.status_code == 200
    paths = [item["path"] for item in files.json()["files"]]
    assert "main.py" in paths

    opened = client.get("/api/workspace/file", params={"path": "main.py"})
    assert opened.status_code == 200
    assert "KRYPTON" in opened.json()["content"]

    saved = client.put("/api/workspace/file", json={"path": "notes.txt", "content": "phase two"})
    assert saved.status_code == 200
    assert client.get("/api/workspace/file", params={"path": "notes.txt"}).json()["content"] == "phase two"

    escaped = client.get("/api/workspace/file", params={"path": "../secrets"})
    assert escaped.status_code == 400


def test_terminal_allowlist(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    ok = client.post("/api/workspace/terminal", json={"command": "pwd"})
    assert ok.status_code == 200
    assert ok.json()["code"] == 0
    blocked = client.post("/api/workspace/terminal", json={"command": "rm -rf /"})
    assert blocked.status_code == 400
    denied = client.post("/api/workspace/terminal", json={"command": "curl http://example.com"})
    assert denied.status_code == 400


def test_tasks_settings_activity(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/tasks", json={"title": "Ship Phase 2"})
    assert created.status_code == 200
    task_id = created.json()["task"]["id"]
    patched = client.patch(f"/api/tasks/{task_id}", json={"status": "done"})
    assert patched.json()["task"]["status"] == "done"

    settings = client.get("/api/settings")
    assert settings.status_code == 200
    assert settings.json()["llm_configured"] is False
    updated = client.put("/api/settings", json={"llm_model": "krypton-test-model", "search_enabled": False})
    assert updated.json()["llm_model"] == "krypton-test-model"

    client.post("/api/chat", json={"message": "hello"})
    activity = client.get("/api/activity")
    assert activity.status_code == 200
    assert len(activity.json()["activity"]) >= 1

    news = client.get("/api/news", params={"q": "fastapi"})
    assert news.status_code == 200
    assert "items" in news.json()


def test_workspace_path_guard(tmp_path: Path) -> None:
    space = Workspace(tmp_path / "workspace")
    try:
        space.resolve("../etc/passwd")
        assert False, "should have raised"
    except WorkspaceError:
        pass
