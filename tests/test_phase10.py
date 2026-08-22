from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend.agent import AgentContext, KryptonAgent
from backend.agent.context_engine import build_operator_context
from backend.agent.core import LocalReasoner
from backend.agent.decompose import (
    SUBGOAL_FIELDS,
    PlanError,
    make_subgoal,
    schema_complete,
    subgoals_from_steps,
    topological_order,
)
from backend.agent.operator import DEFAULT_POLICY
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


def test_subgoal_schema_complete_and_unknown_blocked(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    tools = agent.ctx.tools
    listed = {spec.name for spec in tools.list()}
    assert "write_file" in listed
    assert "launch_missiles" not in listed
    good = make_subgoal(subgoal_id="sg_1", capability="list_workspace", tools=tools, intent="inventory")
    assert schema_complete(good)
    assert all(field in good for field in SUBGOAL_FIELDS)
    assert good["status"] == "pending"
    blocked = make_subgoal(subgoal_id="sg_x", capability="launch_missiles", tools=tools, requires_approval=False)
    assert blocked["status"] == "blocked"


def test_planner_cannot_disable_write_approval(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    sg = make_subgoal(
        subgoal_id="sg_w",
        capability="write_file",
        arguments={"path": "notes/a.md", "content": "x"},
        tools=agent.ctx.tools,
        requires_approval=False,
    )
    assert sg["requires_approval"] is True
    delete = make_subgoal(
        subgoal_id="sg_d",
        capability="delete_file",
        arguments={"path": "notes/a.md"},
        tools=agent.ctx.tools,
        requires_approval=False,
    )
    assert delete["requires_approval"] is True
    assert delete["risk"] == "DESTRUCTIVE"


def test_depends_on_order_and_cycle_error(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    steps = [
        {"name": "list_workspace", "arguments": {}},
        {"name": "read_file", "arguments": {"path": "notes/inbox.md"}},
    ]
    subgoals = subgoals_from_steps(steps, agent.ctx.tools, intent="tools")
    assert topological_order(subgoals) == ["sg_1", "sg_2"]
    assert subgoals[1]["depends_on"] == ["sg_1"]
    cyclic = [
        make_subgoal(subgoal_id="a", capability="list_workspace", depends_on=["b"], tools=agent.ctx.tools),
        make_subgoal(subgoal_id="b", capability="current_time", depends_on=["a"], tools=agent.ctx.tools),
    ]
    try:
        topological_order(cyclic)
        raise AssertionError("expected PlanError")
    except PlanError:
        pass


def test_unknown_capability_never_invoked(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    invoked: list[str] = []
    original = agent.ctx.tools.run

    def guarded(name: str, arguments: dict) -> dict:
        invoked.append(name)
        return original(name, arguments)

    agent.ctx.tools.run = guarded  # type: ignore[method-assign]
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "unknown",
            "constraints": [],
            "steps": [{"name": "launch_missiles", "arguments": {}}],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "do the unknown thing")
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
    assert "launch_missiles" not in invoked
    subgoals = (result["execution"].get("operator") or {}).get("subgoals") or []
    assert any(item.get("capability") == "launch_missiles" and item.get("status") == "blocked" for item in subgoals)


def test_failed_dependency_skips_child_write(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "chain",
            "constraints": [],
            "steps": [
                {"name": "read_file", "arguments": {"path": "notes/missing-phase10.md"}},
                {"name": "write_file", "arguments": {"path": "notes/should-not.md", "content": "nope"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "chain missing then write")
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
    assert result["execution"]["status"] != "awaiting_approval"
    assert not (agent.ctx.workspace.root / "notes" / "should-not.md").exists()
    statuses = {item["id"]: item["status"] for item in (result["execution"].get("operator") or {}).get("subgoals") or []}
    assert statuses.get("sg_1") == "failed"
    assert statuses.get("sg_2") == "skipped"
    assert "write_file" not in [call["name"] for call in result["tool_calls"]]


def test_write_still_pauses_and_job_start_pauses(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat", json={"message": "write notes/phase10.md with gated"})
    execution = pending.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    assert all(field in execution["operator"]["subgoals"][0] for field in SUBGOAL_FIELDS)
    assert not (client.app.state.ctx.workspace.root / "notes" / "phase10.md").exists()
    created = client.post("/api/jobs", json={"kind": "remind", "title": "write notes/fromjob.md with started"})
    job_id = created.json()["job"]["id"]
    recording_id = created.json()["job"].get("execution_id")
    started = client.post(f"/api/jobs/{job_id}/start", json={})
    assert started.status_code == 200
    job = started.json()["job"]
    assert job["status"] == "linked"
    assert job["execution_id"]
    assert job["execution_id"] != recording_id
    assert started.json()["execution"]["id"] == job["execution_id"]
    assert started.json()["execution"]["status"] == "awaiting_approval"
    assert not (client.app.state.ctx.workspace.root / "notes" / "fromjob.md").exists()
    assert client.post(f"/api/jobs/{job_id}/start").status_code == 409


def test_approval_mismatch_rejected(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    pending = agent.run(None, "write notes/mismatch.md with secret")
    execution_id = pending["execution"]["id"]
    stored = agent.ctx.memory.get_execution(execution_id)
    stored["pending"]["arguments"]["path"] = "notes/hijacked.md"
    agent.ctx.memory.save_execution(stored)
    resolved = agent.resolve_approval(execution_id, True)
    assert "no longer matches" in resolved["reply"].lower() or "mismatch" in resolved["reply"].lower()
    assert not (agent.ctx.workspace.root / "notes" / "mismatch.md").exists()
    assert not (agent.ctx.workspace.root / "notes" / "hijacked.md").exists()


def test_verification_expected_vs_observed(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    live: list[dict] = []
    result = agent.run(None, "list workspace", on_event=live.append)
    last = ((result["execution"].get("operator") or {}).get("verification") or {}).get("last") or {}
    assert last.get("expected")
    assert last.get("observed")
    assert "passed" in last
    assert [item["type"] for item in live].count("plan_decomposed") == 0
    verify_events = [item for item in live if item["type"] == "verification"]
    assert verify_events
    assert "expected" in verify_events[0]
    assert "observed" in verify_events[0]


def test_context_includes_real_capabilities(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.ctx.memory.save_job({"kind": "remind", "title": "later", "status": "recorded"})
    context = build_operator_context(agent.ctx, None, "check workspace")
    names = {spec.name for spec in agent.ctx.tools.list()}
    assert set(context["capabilities"]) == names
    assert "jobs" in context
    assert "failed_runs" in context
    assert "pending_approvals" in context
    assert context["bounded"] is True


def test_suggestions_are_deterministic(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    idle = client.get("/api/suggestions").json()
    kinds = [item["kind"] for item in idle["items"]]
    assert "workspace_present" in kinds
    assert "idle" in kinds
    assert "resume_approval" not in kinds
    for path in client.app.state.ctx.workspace.root.rglob("*"):
        if path.is_file():
            path.unlink()
    empty_kinds = [item["kind"] for item in client.get("/api/suggestions").json()["items"]]
    assert "workspace_empty" in empty_kinds
    client.app.state.ctx.workspace.root.joinpath("notes").mkdir(exist_ok=True)
    client.app.state.ctx.workspace.root.joinpath("notes/inbox.md").write_text("back", encoding="utf-8")
    client.post("/api/chat", json={"message": "write notes/suggest.md with wait"})
    assert any(item["kind"] == "resume_approval" for item in client.get("/api/suggestions").json()["items"])
    client.post("/api/chat", json={"message": "read file notes/missing-suggest.md"})
    assert any(item["kind"] == "retry_failed" for item in client.get("/api/suggestions").json()["items"])
    client.post("/api/jobs", json={"kind": "remind", "title": "recorded suggestion"})
    assert any(item["kind"] == "start_job" for item in client.get("/api/suggestions").json()["items"])


def test_job_start_404_and_cancelled_409(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    assert client.post("/api/jobs/does-not-exist/start", json={}).status_code == 404
    created = client.post("/api/jobs", json={"kind": "watch", "title": "later"})
    job_id = created.json()["job"]["id"]
    client.patch(f"/api/jobs/{job_id}", json={"status": "cancelled"})
    assert client.post(f"/api/jobs/{job_id}/start").status_code == 409


def test_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "calculate 1+1")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_health_version_phase10(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "10.0.0"
    assert health["jobs"] is True
    assert "command" in health["modules"]
    assert "suggestions_count" in client.get("/api/operator").json()


def test_replay_still_read_only(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/chat", json={"message": "calculate 3+4"})
    execution_id = created.json()["execution"]["id"]
    agent = client.app.state.agent
    calls = {"count": 0}
    original = agent.ctx.tools.run

    def guarded(name: str, arguments: dict) -> dict:
        calls["count"] += 1
        return original(name, arguments)

    agent.ctx.tools.run = guarded  # type: ignore[method-assign]
    assert client.get(f"/api/executions/{execution_id}/events").status_code == 200
    assert client.get("/api/executions").status_code == 200
    assert client.get(f"/api/executions/{execution_id}").status_code == 200
    assert calls["count"] == 0


def test_policy_metadata_does_not_auto_execute_writes(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    DEFAULT_POLICY["permissions"]["auto_read_only"] = True
    DEFAULT_POLICY["permissions"]["auto_write"] = True
    try:
        pending = agent.run(None, "write notes/policy.md with blocked")
    finally:
        DEFAULT_POLICY["permissions"]["auto_read_only"] = False
        DEFAULT_POLICY["permissions"].pop("auto_write", None)
    assert pending["execution"]["status"] == "awaiting_approval"
    assert not (agent.ctx.workspace.root / "notes" / "policy.md").exists()
    assert (pending["execution"].get("operator") or {}).get("policy")
