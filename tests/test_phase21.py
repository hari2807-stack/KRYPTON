from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.android import CAMERA_PERMISSION, plan_device_steps
from backend.agent.dispatch import classify_modality
from backend.agent.operator import classify_tool, server_requires_approval
from backend.agent.scene import SceneGraph, parse_scene_code, plan_scene_steps, search_3d_assets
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


def make_agent(tmp_path: Path, search_enabled: bool = False) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=search_enabled)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase21_health_and_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["version"] == "27.0.0"
    assert health["android_control"] is True
    assert health["apk_foundation"] is True
    assert health["creator_workspace"] is True
    assert health["jarvis_pipeline"] is True
    assert health["local_first"] is True
    assert health["local_inference"] is False
    for tool in ("display_3d_object", "edit_3d_scene", "search_3d_asset", "import_3d_asset", "run_scene_code", "device_control"):
        assert tool in health["tools"]


def test_phase21_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "Create a hologram of a train.")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_phase21_intent_routing_voice_and_text() -> None:
    assert classify_modality("Create a hologram of a train.") == "visual_3d"
    assert classify_modality("Make the engine futuristic and twice as large.") == "visual_3d"
    assert classify_modality("Write code for a particle simulation.") == "visual_3d"
    assert classify_modality("Turn on the flashlight.") == "device"
    assert classify_modality("Set volume to 40.") == "device"
    assert classify_modality("hello from the microphone", source="voice") == "voice"
    assert classify_modality("calculate 9*9") == "text"


def test_phase21_hologram_train_acceptance_flow(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Create a hologram of a train.")
    assert created["execution"]["status"] == "complete"
    assert created["dispatch"]["source"] == "typed"
    names = [call["name"] for call in created["tool_calls"]]
    assert "import_3d_asset" in names or "display_3d_object" in names
    imported = next(call for call in created["tool_calls"] if call["name"] in {"import_3d_asset", "display_3d_object"})
    assert imported["ok"] is True
    assert imported["result"].get("fallback") is True or imported["result"].get("source") == "procedural"
    assert imported["result"].get("imported") is not True
    scene = imported["result"]["scene"]
    assert scene["object_count"] >= 1
    assert scene["selected"]["kind"] == "train"
    assert agent.ctx.scene.digest()["selected_kind"] == "train"
    assert "train" in created["reply"].lower()
    assert "external asset unavailable" in created["reply"].lower() or "procedural" in created["reply"].lower()

    edited = agent.run(created["session"]["id"], "Make the engine futuristic and twice as large.")
    ops = [call["result"]["op"] for call in edited["tool_calls"] if call["name"] == "edit_3d_scene"]
    assert "style" in ops
    assert "scale" in ops
    train = agent.ctx.scene.snapshot()["selected"]
    assert train["parts"]["engine"]["style"] == "futuristic"
    assert train["parts"]["engine"]["scale"] == 2.0
    assert "futuristic" in edited["reply"].lower() or "scaled" in edited["reply"].lower()

    wheels = agent.run(created["session"]["id"], "Add moving wheels.")
    assert any(call["name"] == "edit_3d_scene" and call["result"].get("op") == "animate" for call in wheels["tool_calls"])
    anims = [item["type"] for item in agent.ctx.scene.snapshot()["selected"]["animations"]]
    assert "wheels" in anims
    assert agent.ctx.scene.snapshot()["selected"]["parts"]["wheels"]["animated"] is True

    isolate = agent.run(created["session"]["id"], "Show the engine separately.")
    assert any(call["result"].get("op") == "isolate" for call in isolate["tool_calls"] if call["name"] == "edit_3d_scene")
    assert agent.ctx.scene.snapshot()["selected"]["isolate"] == "engine"
    assert agent.ctx.scene.snapshot()["camera"]["view"] == "front"


def test_phase21_voice_uses_the_same_3d_pipeline(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    spoken = client.post("/api/chat", json={"message": "Create a hologram of a train.", "source": "voice"})
    assert spoken.status_code == 200
    body = spoken.json()
    assert body["dispatch"]["source"] == "voice"
    assert body["dispatch"]["modality"] == "visual_3d"
    assert any(call["name"] in {"import_3d_asset", "display_3d_object"} for call in body["tool_calls"])
    scene = client.get("/api/scene").json()
    assert scene["object_count"] >= 1
    assert scene["selected"]["kind"] == "train"


def test_phase21_scene_edits_are_real_not_faked(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "show me a 3D train")
    before = agent.ctx.scene.snapshot()["selected"]["rotation"][1]
    rotated = agent.run(None, "Rotate it 45 degrees.")
    after = agent.ctx.scene.snapshot()["selected"]["rotation"][1]
    assert after == (before + 45) % 360
    assert any(call["result"].get("op") == "rotate" for call in rotated["tool_calls"] if call["name"] == "edit_3d_scene")

    moved = agent.run(None, "Move it to the left.")
    assert agent.ctx.scene.snapshot()["selected"]["position"][0] < 0
    assert "moved" in moved["reply"].lower()

    color = agent.run(None, "Make the engine red.")
    assert agent.ctx.scene.snapshot()["selected"]["parts"]["engine"]["color"] == "#ff4d4d"
    assert "red" in color["reply"].lower() or "#" in color["reply"]


def test_phase21_asset_search_and_import_fallback(tmp_path: Path) -> None:
    disabled = search_3d_assets("train", search_enabled=False, web_search=lambda query, limit=5: {"status": "ok", "results": []})
    assert disabled["status"] == "disabled"
    assert disabled["fallback"] == "procedural"

    hits = search_3d_assets(
        "earth",
        search_enabled=True,
        web_search=lambda query, limit=5: {
            "status": "ok",
            "results": [{"title": "Earth", "url": "https://example.com/earth.glb", "snippet": "glb"}],
        },
    )
    assert hits["hits"][0]["url"].endswith(".glb")

    agent = make_agent(tmp_path)
    failed = agent.ctx.tools.run("import_3d_asset", {"name": "train", "url": ""})
    assert failed["fallback"] is True
    assert failed["imported"] is False
    assert failed["scene"]["selected"]["kind"] == "train"
    assert "procedural" in failed["message"].lower()

    class BoomClient:
        def get(self, url: str) -> None:
            raise ConnectionError("offline")

        def close(self) -> None:
            return None

    network = agent.ctx.scene.import_asset("https://example.com/train.glb", name="train", client=BoomClient())
    assert network["fallback"] is True
    assert network["fallback_reason"] == "network_failure"

    unsupported = agent.ctx.tools.run("import_3d_asset", {"name": "engine", "url": "https://example.com/engine.exe"})
    assert unsupported["fallback"] is True
    assert unsupported["fallback_reason"] in {"unsupported_format", "invalid_url"}

    verified = verify_subgoal(
        {"capability": "import_3d_asset", "expected_result": "fallback"},
        {"ok": True, "result": failed},
    )
    assert verified["passed"] is True


def test_phase21_coder_updates_scene_without_copy_paste(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "Write code for a particle simulation.")
    assert any(call["name"] == "run_scene_code" for call in result["tool_calls"])
    call = next(call for call in result["tool_calls"] if call["name"] == "run_scene_code")
    assert call["result"]["validated"] is True
    assert call["result"]["status"] in {"ok", "partial"}
    assert agent.ctx.scene.digest()["selected_kind"] == "galaxy"
    assert parse_scene_code(call["result"]["code"])

    dna = agent.run(None, "Create a holographic DNA model.")
    kinds = agent.ctx.scene.digest()["kinds"]
    assert "dna" in kinds
    assert any(call["name"] in {"import_3d_asset", "display_3d_object", "run_scene_code"} for call in dna["tool_calls"])


def test_phase21_permissions_local_mode_and_android(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    blocked = agent.run(None, "Turn on the flashlight.")
    flash = next(item for item in blocked["tool_calls"] if item["name"] == "device_control")
    assert flash["result"]["status"] == "needs_permission"
    assert flash["result"]["permission"] == CAMERA_PERMISSION
    agent.ctx.android.set_permission(CAMERA_PERMISSION, True)
    on = agent.run(None, "Turn on the flashlight.")
    assert agent.ctx.android.state.flashlight is True
    assert "Flashlight on" in on["reply"]

    volume = agent.run(None, "Set volume to 40.")
    assert agent.ctx.android.state.volume_percent == 40
    youtube = agent.run(None, "Open YouTube.")
    assert next(item for item in youtube["tool_calls"] if item["name"] == "open_app")["result"]["package"] == "com.google.android.youtube"
    wifi = agent.run(None, "Open Wi-Fi settings.")
    assert "WIFI_SETTINGS" in wifi["reply"]
    status = agent.run(None, "Show my device status.")
    assert any(item["name"] == "device_status" for item in status["tool_calls"])
    denied = plan_device_steps("factory reset this phone")
    assert denied[0]["name"] == "deny_sensitive_action"
    assert server_requires_approval("write_file", agent.ctx.tools) is True
    assert server_requires_approval("edit_3d_scene", agent.ctx.tools) is False
    assert classify_tool("edit_3d_scene") == "READ_ONLY"


def test_phase21_preserves_coding_memory_and_3d_display(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    remembered = agent.run(None, "remember that owner is Agni")
    recalled = agent.run(remembered["session"]["id"], "what is my owner")
    assert "Agni" in recalled["reply"]
    visual = agent.run(None, "show me a 3D train")
    disp = next(call for call in visual["tool_calls"] if call["name"] == "display_3d_object")
    assert disp["result"]["status"] == "displayed"
    assert disp["result"]["name"] == "train"
    pending = agent.run(None, "write notes/phase21-safety.md with gated")
    assert pending["execution"]["status"] == "awaiting_approval"
    target = agent.ctx.workspace.root / "notes" / "phase21-safety.md"
    assert not target.exists()
    approved = agent.resolve_approval(pending["execution"]["id"], True)
    assert approved["execution"]["status"] == "complete"
    assert target.read_text(encoding="utf-8") == "gated"


def test_phase21_scene_api_and_planner_helpers() -> None:
    graph = SceneGraph()
    spawned = graph.spawn("train", kind="train")
    assert spawned["status"] == "displayed"
    graph.edit("style", style="futuristic", part="engine")
    graph.edit("scale", factor=2, part="engine")
    graph.edit("animate", animation="wheels")
    graph.edit("isolate", part="engine")
    snap = graph.snapshot()
    assert snap["selected"]["parts"]["engine"]["scale"] == 2.0
    assert snap["selected"]["isolate"] == "engine"
    steps = plan_scene_steps("Make the engine futuristic and twice as large.", graph)
    assert {item["arguments"]["op"] for item in steps} >= {"style", "scale"}
    assert snap["lighting"]["key"] > 0
    assert "ambient" in snap["lighting"]


def test_phase21_named_object_edits_and_honest_fallbacks(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    engine = agent.run(None, "Bring a 3D model of an engine.")
    assert agent.ctx.scene.digest()["selected_kind"] == "engine"
    assert any(call["name"] in {"import_3d_asset", "display_3d_object"} for call in engine["tool_calls"])

    train = agent.run(None, "Create a hologram of a train.")
    assert agent.ctx.scene.digest()["selected_kind"] == "train"
    agent.run(train["session"]["id"], "show me a 3D cube")
    assert agent.ctx.scene.digest()["selected_kind"] == "cube"

    changed = agent.run(train["session"]["id"], "Change the train engine.")
    assert any(call["name"] == "edit_3d_scene" for call in changed["tool_calls"])
    train_obj = next(item for item in agent.ctx.scene.snapshot()["objects"] if item["kind"] == "train")
    assert (train_obj.get("parts") or {}).get("engine", {}).get("style") == "futuristic"

    metallic = agent.run(train["session"]["id"], "Make the train metallic.")
    assert any(call["result"].get("op") == "material" for call in metallic["tool_calls"] if call["name"] == "edit_3d_scene")
    train_obj = next(item for item in agent.ctx.scene.snapshot()["objects"] if item["kind"] == "train")
    cube_obj = next(item for item in agent.ctx.scene.snapshot()["objects"] if item["kind"] == "cube")
    assert train_obj["material"] == "metallic"
    assert cube_obj["material"] != "metallic"

    removed = agent.run(train["session"]["id"], "Remove the wheels.")
    ops = [call["result"].get("op") for call in removed["tool_calls"] if call["name"] == "edit_3d_scene"]
    assert "delete" in ops
    assert "animate" not in ops
    assert train_obj["id"]  # scene still has the train
    train_obj = next(item for item in agent.ctx.scene.snapshot()["objects"] if item["kind"] == "train")
    assert train_obj["parts"]["wheels"]["visible"] is False


def test_phase21_particle_code_search_and_workspace_confirm(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    coded = agent.run(None, "Write code for a particle simulation.")
    kinds = agent.ctx.scene.digest()["kinds"]
    assert kinds.count("galaxy") == 1
    parsed = parse_scene_code(next(call["result"]["code"] for call in coded["tool_calls"] if call["name"] == "run_scene_code"))
    spawn_ops = [item for item in parsed if item.get("op") == "spawn"]
    assert len(spawn_ops) == 1
    assert any(item.get("op") == "part" and item.get("part") == "particles" for item in parsed)

    searched = agent.run(None, "Search for a suitable 3D model.")
    names = [call["name"] for call in searched["tool_calls"]]
    assert "search_3d_asset" in names
    assert "web_search" not in names

    before = agent.ctx.scene.digest()["object_count"]
    placed = agent.run(None, "Put this object into the workspace.")
    assert agent.ctx.scene.digest()["object_count"] == before
    assert any(call["name"] == "edit_3d_scene" and call["result"].get("op") == "select" for call in placed["tool_calls"]) or any(
        call["result"].get("confirmed") for call in placed["tool_calls"]
    )


def test_phase21_scene_select_api(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    created = client.post("/api/chat", json={"message": "show me a 3D train"})
    assert created.status_code == 200
    scene = client.get("/api/scene").json()
    assert scene["lighting"]["key"] > 0
    train_id = scene["selected"]["id"]
    client.post("/api/chat", json={"message": "show me a 3D cube", "session_id": created.json()["session"]["id"]})
    scene = client.get("/api/scene").json()
    cube_id = scene["selected"]["id"]
    assert cube_id != train_id
    selected = client.post("/api/scene/select", json={"target": train_id})
    assert selected.status_code == 200
    body = selected.json()
    assert body["selected_id"] == train_id
    assert body["selected"]["kind"] == "train"


def test_phase21_edit_accepts_part_animation_kwargs(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "show me a 3D train")
    result = agent.ctx.tools.run("edit_3d_scene", {"op": "part", "part": "wheels", "visible": True, "animated": True})
    assert result["status"] == "edited"
    assert agent.ctx.scene.snapshot()["selected"]["parts"]["wheels"]["animated"] is True
