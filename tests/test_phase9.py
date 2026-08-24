from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.config import Settings
from backend.main import create_app


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_operator_presence_from_backend(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    idle = client.get("/api/operator")
    assert idle.status_code == 200
    assert idle.json()["operator_state"] == "IDLE"
    assert idle.json()["pending_approvals"] == 0
    chat = client.post("/api/chat", json={"message": "calculate 2+2"})
    assert chat.json()["execution"]["operator_state"] == "COMPLETED"
    presence = client.get("/api/operator").json()
    assert presence["operator_state"] == "COMPLETED"
    assert presence["execution_id"] == chat.json()["execution"]["id"]
    status = client.get("/api/status").json()
    assert status["operator"]["operator_state"] == "COMPLETED"


def test_approval_queue_not_auto_approved(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat", json={"message": "write notes/phase9.md with queued"})
    execution_id = pending.json()["execution"]["id"]
    assert pending.json()["execution"]["status"] == "awaiting_approval"
    queue = client.get("/api/approvals").json()["approvals"]
    assert any(item["id"] == execution_id for item in queue)
    assert queue[0]["pending"]["name"] == "write_file"
    assert "content" not in (queue[0].get("pending") or {})
    target = client.app.state.ctx.workspace.root / "notes" / "phase9.md"
    assert not target.exists()
    presence = client.get("/api/operator").json()
    assert presence["operator_state"] == "WAITING_FOR_APPROVAL"
    assert presence["pending_approvals"] >= 1
    approved = client.post(f"/api/executions/{execution_id}/approval", json={"approved": True})
    assert approved.status_code == 200
    assert target.read_text(encoding="utf-8") == "queued"
    assert client.get("/api/approvals").json()["approvals"] == []


def test_job_records_are_not_executed(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    recorded = client.post("/api/chat", json={"message": "remind me to check the workspace later"})
    assert recorded.status_code == 200
    assert recorded.json()["mode"] == "job"
    assert recorded.json()["tool_calls"] == []
    assert "not autonomous" in recorded.json()["reply"].lower() or "not run autonomously" in recorded.json()["reply"].lower()
    jobs = client.get("/api/jobs").json()["jobs"]
    assert jobs
    assert jobs[0]["kind"] == "remind"
    assert jobs[0]["status"] == "recorded"
    assert jobs[0]["execution_id"] == recorded.json()["execution"]["id"]
    watch = client.post("/api/chat", json={"message": "watch notes/inbox.md for changes"})
    assert watch.json()["mode"] == "job"
    later = client.post("/api/chat", json={"message": "continue later"})
    assert later.json()["mode"] == "job"
    listed = client.get("/api/jobs").json()["jobs"]
    kinds = {item["kind"] for item in listed}
    assert {"remind", "watch", "continue"} <= kinds
    created = client.post("/api/jobs", json={"kind": "remind", "title": "manual job"})
    assert created.status_code == 200
    patched = client.patch(f"/api/jobs/{created.json()['job']['id']}", json={"status": "cancelled"})
    assert patched.json()["job"]["status"] == "cancelled"


def test_memory_layers_exposed(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    chat = client.post("/api/chat", json={"message": "remember that project is KRYPTON"})
    session_id = chat.json()["session"]["id"]
    data = client.get("/api/memory", params={"session_id": session_id}).json()
    layers = data["layers"]
    assert layers["session"]["label"] == "SESSION"
    assert layers["persistent"]["label"] == "PERSISTENT"
    assert layers["runs"]["label"] == "RUNS"
    assert layers["workspace"]["label"] == "WORKSPACE"
    assert layers["persistent"]["count"] >= 1
    assert layers["runs"]["count"] >= 1
    assert layers["workspace"]["count"] >= 1


def test_health_version_phase9(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["jobs"] is True
