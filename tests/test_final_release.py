from __future__ import annotations

import json
import socket
import urllib.request
from pathlib import Path

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.android import CAMERA_PERMISSION
from backend.agent.dispatch import classify_modality
from backend.agent.scene import SceneGraph, plan_scene_steps
from backend.android_host import serve_in_thread
from backend.config import Settings
from backend.http_api import KryptonApi

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


def make_agent(tmp_path: Path, search_enabled: bool = False) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=search_enabled)
    return KryptonAgent(AgentContext(settings))


def _names(result: dict) -> list[str]:
    return [call["name"] for call in result.get("tool_calls") or []]


def _ops(result: dict) -> list[str]:
    return [call.get("result", {}).get("op") for call in result.get("tool_calls") or [] if call.get("name") == "edit_3d_scene"]


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def test_final_generic_3d_objects(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    train = agent.run(None, "Show me a train hologram.")
    assert train["execution"]["status"] == "complete"
    assert any(name in {"import_3d_asset", "display_3d_object"} for name in _names(train))
    assert agent.ctx.scene.digest()["selected_kind"] == "train"
    assert "train" in train["reply"].lower()
    assert "sure" in train["reply"].lower() or "loading" in train["reply"].lower()

    car = agent.run(train["session"]["id"], "Show me a car.")
    assert agent.ctx.scene.digest()["selected_kind"] == "car"
    assert "car" in agent.ctx.scene.digest()["kinds"]

    rocket = agent.run(train["session"]["id"], "Show me a rocket.")
    assert agent.ctx.scene.digest()["selected_kind"] == "rocket"

    robot = agent.run(train["session"]["id"], "Create a simple robot.")
    assert agent.ctx.scene.digest()["selected_kind"] == "robot"
    assert agent.ctx.scene.digest()["object_count"] >= 4


def test_final_object_manipulation(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Show me a car.")
    car_id = agent.ctx.scene.digest()["selected_id"]
    selected = agent.ctx.scene.edit("select", target=car_id)
    assert selected["status"] == "edited"
    assert agent.ctx.scene.digest()["selected_id"] == car_id

    before = agent.ctx.scene.snapshot()["selected"]["position"][:]
    moved = agent.run(created["session"]["id"], "Move it left.")
    assert "move" in _ops(moved)
    assert agent.ctx.scene.snapshot()["selected"]["position"][0] < before[0]

    rotated = agent.run(created["session"]["id"], "Rotate it 30 degrees.")
    assert "rotate" in _ops(rotated)
    assert agent.ctx.scene.snapshot()["selected"]["rotation"][1] == 30

    scaled = agent.run(created["session"]["id"], "Make it bigger.")
    assert "scale" in _ops(scaled)
    assert agent.ctx.scene.snapshot()["selected"]["scale"][0] > 1.0

    colored = agent.run(created["session"]["id"], "Change it to blue.")
    assert "color" in _ops(colored)
    color = agent.ctx.scene.snapshot()["selected"]["color"]
    assert isinstance(color, str) and color.startswith("#")

    engine = agent.run(created["session"]["id"], "Change the engine.")
    assert any(call["name"] == "edit_3d_scene" for call in engine["tool_calls"])
    part = (agent.ctx.scene.snapshot()["selected"].get("parts") or {}).get("engine") or {}
    assert part.get("style") == "futuristic"


def test_final_conversation_follow_up(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    first = agent.run(None, "Show me a train.")
    assert agent.ctx.scene.digest()["selected_kind"] == "train"
    assert "what would you like to change" in first["reply"].lower() or "ready" in first["reply"].lower()

    bigger = agent.run(first["session"]["id"], "Make it bigger.")
    assert "scale" in _ops(bigger)
    assert agent.ctx.scene.snapshot()["selected"]["scale"][0] > 1.0

    rotated = agent.run(first["session"]["id"], "Rotate it.")
    assert "rotate" in _ops(rotated)

    engine = agent.run(first["session"]["id"], "Change the engine.")
    train = next(item for item in agent.ctx.scene.snapshot()["objects"] if item["kind"] == "train")
    assert (train.get("parts") or {}).get("engine", {}).get("style") == "futuristic"
    assert "engine" in engine["reply"].lower()

    follow = agent.run(first["session"]["id"], "Anything else?")
    assert follow["execution"]["status"] == "complete"
    assert "train" in follow["reply"].lower()
    assert "edit_3d_scene" not in _names(follow)


def test_final_honest_component_editing(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "show me a 3D cube")
    denied = agent.run(None, "Change the engine.")
    results = [call.get("result") or {} for call in denied["tool_calls"] if call.get("name") == "edit_3d_scene"]
    assert results
    assert any(item.get("status") == "unsupported" for item in results)
    assert "engine" in denied["reply"].lower()
    cube = agent.ctx.scene.snapshot()["selected"]
    assert cube["kind"] == "cube"
    assert "engine" not in (cube.get("parts") or {})


def test_final_place_beside_and_more_kinds(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "Show me a train hologram.")
    agent.run(None, "Show me a car.")
    placed = agent.run(None, "Put the car beside the train.")
    assert "place" in _ops(placed)
    objects = {item["kind"]: item for item in agent.ctx.scene.snapshot()["objects"]}
    assert objects["car"]["position"][0] != objects["train"]["position"][0]

    house = agent.run(None, "Show me a house.")
    assert agent.ctx.scene.digest()["selected_kind"] == "house"
    roof = agent.run(house["session"]["id"], "Make the roof bigger.")
    assert any(call.get("result", {}).get("part") == "roof" for call in roof["tool_calls"] if call["name"] == "edit_3d_scene")
    assert agent.ctx.scene.snapshot()["selected"]["parts"]["roof"]["scale"] == 1.4

    rocket = agent.run(None, "Show me a rocket.")
    wings = agent.run(rocket["session"]["id"], "Change the rocket wings.")
    assert any(call.get("result", {}).get("part") == "wings" for call in wings["tool_calls"] if call["name"] == "edit_3d_scene")


def test_final_android_controls_simulator(tmp_path: Path) -> None:
    """Desktop host simulator — not a real Android device."""
    agent = make_agent(tmp_path)
    flash = agent.run(None, "Turn on the flashlight.")
    result = next(item["result"] for item in flash["tool_calls"] if item["name"] == "device_control")
    assert result["status"] == "needs_permission"
    assert result["permission"] == CAMERA_PERMISSION
    agent.ctx.android.set_permission(CAMERA_PERMISSION, True)
    on = agent.run(None, "Turn on the flashlight.")
    assert agent.ctx.android.state.flashlight is True
    assert "flashlight" in on["reply"].lower()

    volume = agent.run(None, "Set volume to 50 percent.")
    assert agent.ctx.android.state.volume_percent == 50

    wifi = agent.run(None, "Open Wi-Fi settings.")
    assert "WIFI_SETTINGS" in wifi["reply"]
    bluetooth = agent.run(None, "Open Bluetooth settings.")
    assert "BLUETOOTH_SETTINGS" in bluetooth["reply"]
    hotspot = agent.run(None, "Open hotspot settings.")
    assert "TETHER_SETTINGS" in hotspot["reply"] or "hotspot" in hotspot["reply"].lower()
    status = agent.run(None, "Show my device status.")
    assert any(item["name"] == "device_status" for item in status["tool_calls"])
    youtube = agent.run(None, "Open YouTube.")
    opened = next(item["result"] for item in youtube["tool_calls"] if item["name"] == "open_app")
    assert opened.get("package") == "com.google.android.youtube"


def test_final_web_search_and_open_url(tmp_path: Path) -> None:
    agent = make_agent(tmp_path, search_enabled=True)
    search = agent.run(None, "Search the web for a 3D train model.")
    assert "search_3d_asset" in _names(search) or "web_search" in _names(search)
    site = agent.run(None, "Open https://example.com")
    url_call = next(item for item in site["tool_calls"] if item["name"] == "open_url")
    assert url_call["result"]["status"] in {"executed", "unavailable"}
    assert url_call["result"].get("autonomous") is not True
    assert agent.ctx.android.open_url("javascript:alert(1)")["status"] == "denied"


def test_final_embedded_host_chat(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    port = _free_port()
    httpd, _thread = serve_in_thread("127.0.0.1", port, settings=settings, frontend=FRONTEND)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
            health = json.loads(response.read().decode("utf-8"))
        assert health["status"] == "ok"
        assert health["version"] == __version__
        assert health["embedded_runtime"] is True
        assert health["local_inference"] is False
        assert health["creator_workspace"] is True
        payload = json.dumps({"message": "Show me a rocket.", "source": "voice"}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            body = json.loads(response.read().decode("utf-8"))
        assert body["dispatch"]["source"] == "voice"
        assert any(call["name"] in {"import_3d_asset", "display_3d_object"} for call in body["tool_calls"])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/scene", timeout=5) as response:
            scene = json.loads(response.read().decode("utf-8"))
        assert scene["selected"]["kind"] == "rocket"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
            html = response.read().decode("utf-8")
        assert "KRYPTON" in html
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_final_http_api_matches_agent(tmp_path: Path) -> None:
    api = KryptonApi(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False))
    result = api.chat("Show me a motorcycle.")
    assert api.ctx.scene.digest()["selected_kind"] == "motorcycle"
    assert "motorcycle" in result["reply"].lower()


def test_final_modality_and_planner_helpers() -> None:
    assert classify_modality("Show me a rocket.") == "visual_3d"
    assert classify_modality("Create a turbine.") == "visual_3d"
    graph = SceneGraph()
    graph.spawn("train", kind="train")
    graph.spawn("car", kind="car")
    steps = plan_scene_steps("Put the car beside the train.", graph)
    assert any(step["arguments"].get("op") == "place" for step in steps)
    assert plan_scene_steps("Anything else?", graph) == []


def test_final_version_unchanged() -> None:
    assert __version__ == "21.0.0"
