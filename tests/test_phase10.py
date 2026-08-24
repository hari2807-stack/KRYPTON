from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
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
    assert health["version"] == __version__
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


def test_recorded_job_start_creates_new_execution_and_still_gates_writes(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    recorded = client.post("/api/chat", json={"message": "remind me to write notes/p101-job.md with started"})
    assert recorded.status_code == 200
    assert recorded.json()["mode"] == "job"
    recording_id = recorded.json()["execution"]["id"]
    jobs = client.get("/api/jobs").json()["jobs"]
    job = next(item for item in jobs if item.get("execution_id") == recording_id)
    started = client.post(f"/api/jobs/{job['id']}/start", json={"session_id": recorded.json()["session"]["id"]})
    assert started.status_code == 200
    start_exec = started.json()["execution"]
    assert start_exec["id"] != recording_id
    assert start_exec["id"] != job["id"]
    assert started.json()["job"]["execution_id"] == start_exec["id"]
    assert started.json()["job"]["status"] == "linked"
    events = client.get(f"/api/executions/{start_exec['id']}/events").json()["events"]
    types = [item["type"] for item in events]
    assert "execution_started" in types
    assert "intent_detected" in types
    assert "plan_created" in types
    assert start_exec["status"] == "awaiting_approval"
    assert start_exec["operator_state"] == "WAITING_FOR_APPROVAL"
    target = client.app.state.ctx.workspace.root / "notes" / "p101-job.md"
    assert not target.exists()


def test_successful_dag_executes_a_before_b(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    original_plan = LocalReasoner.plan

    def fake_plan(self, message, context=None):
        return {
            "intent": "tools",
            "goal": "A then B",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "arguments": {}},
                {"name": "calculate", "arguments": {"expression": "1+1"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "run A then B")
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
    names = [call["name"] for call in result["tool_calls"]]
    assert names == ["list_workspace", "calculate"]
    assert all(call["ok"] is True for call in result["tool_calls"])
    assert names.index("list_workspace") < names.index("calculate")


def test_cyclic_plan_rejected_through_agent_run(tmp_path: Path) -> None:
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
            "goal": "cycle",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "a", "depends_on": ["b"], "arguments": {}},
                {"name": "calculate", "subgoal_id": "b", "depends_on": ["a"], "arguments": {"expression": "1+1"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "cyclic dag")
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
        agent.ctx.tools.run = original  # type: ignore[method-assign]
    assert invoked == []
    assert result["tool_calls"] == []
    assert result["execution"]["status"] == "error"
    assert "PLAN ERROR" in (result["reply"] or "") or "cyclic" in (result.get("error") or result["reply"] or "").lower()
    events = agent.ctx.memory.list_events(result["execution"]["id"])
    assert not any(item["type"] == "tool_started" for item in events)


def test_write_verification_uses_independent_workspace_state(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    pending = agent.run(None, "write notes/p101-verify.md with verified")
    assert pending["execution"]["status"] == "awaiting_approval"
    fake_ok = {
        "name": "write_file",
        "ok": True,
        "result": {"path": "notes/p101-verify.md"},
    }
    subgoal = {
        "id": "sg_w",
        "capability": "write_file",
        "arguments": {"path": "notes/p101-verify.md", "content": "verified"},
        "expected_result": "workspace file exists at the written path",
    }
    independent = verify_subgoal(subgoal, fake_ok, workspace=agent.ctx.workspace)
    assert fake_ok["ok"] is True
    assert independent["passed"] is False
    approved = agent.resolve_approval(pending["execution"]["id"], True)
    disk = agent.ctx.workspace.read_file("notes/p101-verify.md")
    assert disk["content"] == "verified"
    last = ((approved["execution"].get("operator") or {}).get("verification") or {}).get("last") or {}
    assert last.get("passed") is True
    assert "exists=True" in (last.get("observed") or "")
    assert last.get("expected")


def test_last_success_and_last_failure_facts(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    success = agent.run(None, "calculate 8+1")
    assert success["execution"]["status"] == "complete"
    intent = str(success["execution"].get("intent") or "tools").replace(" ", "_").lower()[:40]
    stored_success = agent.ctx.memory.recall(f"last_success_{intent}")
    assert stored_success is not None
    assert stored_success["key"] == f"last_success_{intent}"
    assert stored_success["value"]
    failed = agent.run(success["session"]["id"], "read file notes/missing-p101.md")
    assert any(call["name"] == "read_file" and call["ok"] is False for call in failed["tool_calls"])
    stored_failure = agent.ctx.memory.recall("last_failure_read_file")
    assert stored_failure is not None
    assert stored_failure["key"] == "last_failure_read_file"
    assert stored_failure["value"]


def test_delete_file_pauses_then_verifies_after_approval(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    target = agent.ctx.workspace.root / "notes" / "inbox.md"
    assert target.exists()
    pending = agent.run(None, "delete file notes/inbox.md")
    assert pending["execution"]["status"] == "awaiting_approval"
    assert pending["execution"]["pending"]["name"] == "delete_file"
    assert target.exists()
    assert not any(call.get("name") == "delete_file" and call.get("ok") for call in pending.get("tool_calls") or [])
    approved = agent.resolve_approval(pending["execution"]["id"], True)
    assert not target.exists()
    last = ((approved["execution"].get("operator") or {}).get("verification") or {}).get("last") or {}
    assert last.get("capability") == "delete_file"
    assert last.get("passed") is True
    try:
        agent.ctx.workspace.read_file("notes/inbox.md")
        raise AssertionError("deleted file should not be readable")
    except Exception as exc:
        if "should not be readable" in str(exc):
            raise


def test_ready_subgoals_never_run_concurrently(tmp_path: Path) -> None:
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
            "goal": "two ready tools",
            "constraints": [],
            "steps": [
                {"name": "list_workspace", "subgoal_id": "a", "depends_on": [], "arguments": {}},
                {"name": "calculate", "subgoal_id": "b", "depends_on": [], "arguments": {"expression": "2+2"}},
            ],
        }

    LocalReasoner.plan = fake_plan  # type: ignore[method-assign]
    try:
        result = agent.run(None, "two independent tools")
    finally:
        LocalReasoner.plan = original_plan  # type: ignore[method-assign]
        agent.ctx.tools.run = original  # type: ignore[method-assign]
    names = [call["name"] for call in result["tool_calls"]]
    assert set(names) == {"list_workspace", "calculate"}
    assert all(call["ok"] is True for call in result["tool_calls"])
    assert max_flight == 1
    assert in_flight == 0


def test_plan_created_emitted_exactly_once(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    live: list[dict] = []
    result = agent.run(None, "calculate 5+5", on_event=live.append)
    created = [item for item in live if item.get("type") == "plan_created"]
    assert len(created) == 1
    stored = [item for item in agent.ctx.memory.list_events(result["execution"]["id"]) if item.get("type") == "plan_created"]
    assert len(stored) == 1


def test_operator_projection_includes_subgoal_planning_fields(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    pending = client.post("/api/chat", json={"message": "write notes/p102-hud.md with secretbody"})
    execution = pending.json()["execution"]
    assert execution["status"] == "awaiting_approval"
    stored = (execution.get("operator") or {}).get("subgoals") or []
    assert stored
    assert "intent" in stored[0]
    assert "arguments" in stored[0]
    assert "rationale" in stored[0]
    assert "expected_result" in stored[0]
    presence = client.get("/api/operator").json()
    assert presence["execution_id"] == execution["id"]
    hud = presence.get("subgoals") or []
    assert hud
    item = hud[0]
    assert item.get("intent")
    assert item.get("rationale")
    assert item.get("expected_result")
    assert (item.get("arguments") or {}).get("path") == "notes/p102-hud.md"
    assert (item.get("arguments") or {}).get("content") != "secretbody"

