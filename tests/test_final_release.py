from __future__ import annotations

import json
import socket
import urllib.request
from pathlib import Path

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.android import CAMERA_PERMISSION
from backend.agent.android_platform import RealAndroidPlatform, UnboundDriver
from backend.agent.dispatch import classify_modality
from backend.agent.scene import SceneGraph, fetch_model_asset, plan_scene_steps, search_3d_assets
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
    assert __version__ == "28.0.0"


def test_final_arbitrary_generic_objects(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    session = agent.run(None, "Show me a phone.")["session"]["id"]
    assert agent.ctx.scene.digest()["selected_kind"] == "phone"
    agent.run(session, "Show me a chair.")
    assert agent.ctx.scene.digest()["selected_kind"] == "chair"
    agent.run(session, "Show me a dinosaur.")
    assert agent.ctx.scene.digest()["selected_kind"] == "dinosaur"
    agent.run(session, "Show me a spaceship.")
    assert agent.ctx.scene.digest()["selected_kind"] == "spaceship"
    agent.run(session, "Create a futuristic machine.")
    assert agent.ctx.scene.digest()["selected_kind"] == "machine"
    kinds = agent.ctx.scene.digest()["kinds"]
    assert "phone" in kinds and "chair" in kinds and "dinosaur" in kinds
    assert "spaceship" in kinds and "machine" in kinds
    assert "spaceship" != "rocket" or agent.ctx.scene.snapshot()["selected"]["kind"] == "machine"


def test_final_spawn_beside_and_follow_up_context(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    first = agent.run(None, "Show me a train.")
    session = first["session"]["id"]
    train_id = agent.ctx.scene.digest()["selected_id"]
    rocket = agent.run(session, "Now show me a rocket beside it.")
    assert any(call["name"] == "display_3d_object" for call in rocket["tool_calls"])
    assert "place" in _ops(rocket)
    digest = agent.ctx.scene.digest()
    assert digest["selected_kind"] == "rocket"
    assert digest["previous_id"] == train_id or digest["last_spawned_id"] == digest["selected_id"]
    objects = {item["kind"]: item for item in agent.ctx.scene.snapshot()["objects"]}
    assert objects["rocket"]["position"][0] != objects["train"]["position"][0]

    rotated = agent.run(session, "Rotate the rocket.")
    assert "rotate" in _ops(rotated)
    assert agent.ctx.scene.snapshot()["selected"]["kind"] == "rocket"

    car = agent.run(session, "Show me a car beside it.")
    assert "place" in _ops(car)
    assert agent.ctx.scene.digest()["selected_kind"] == "car"
    red = agent.run(session, "Make it red.")
    assert "color" in _ops(red)
    selected = agent.ctx.scene.snapshot()["selected"]
    assert selected["kind"] == "car"
    assert selected["color"] == "#ff4d4d"

    engine_blue = agent.run(session, "Make the engine blue.")
    assert "color" in _ops(engine_blue)
    car_obj = next(item for item in agent.ctx.scene.snapshot()["objects"] if item["kind"] == "car")
    assert (car_obj.get("parts") or {}).get("engine", {}).get("color") == "#56c2ff"

    removed = agent.run(session, "Remove the train.")
    assert "delete" in _ops(removed)
    kinds = agent.ctx.scene.digest()["kinds"]
    assert "train" not in kinds
    assert "car" in kinds and "rocket" in kinds


def test_final_place_behind_front_and_pronouns(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "Show me a house.")
    house_id = agent.ctx.scene.digest()["selected_id"]
    agent.run(None, "Show me a robot.")
    robot_id = agent.ctx.scene.digest()["selected_id"]
    behind = agent.run(None, "Put the robot behind the house.")
    assert "place" in _ops(behind)
    objects = {item["id"]: item for item in agent.ctx.scene.snapshot()["objects"]}
    assert objects[robot_id]["position"][2] > objects[house_id]["position"][2]
    front = agent.run(None, "Put the robot in front of the house.")
    assert "place" in _ops(front)
    objects = {item["id"]: item for item in agent.ctx.scene.snapshot()["objects"]}
    assert objects[robot_id]["position"][2] < objects[house_id]["position"][2]
    prev = agent.run(None, "Select the previous object.")
    assert prev["execution"]["status"] == "complete"
    graph = agent.ctx.scene
    graph.edit("select", target="previous")
    assert graph.digest()["selected_id"] in {house_id, robot_id}
    graph.edit("select", target="new")
    assert graph.digest()["selected_id"] == graph.digest()["last_spawned_id"]


def test_final_unsupported_component_stays_honest(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "Show me a chair.")
    denied = agent.run(None, "Change the engine.")
    results = [call.get("result") or {} for call in denied["tool_calls"] if call.get("name") == "edit_3d_scene"]
    assert any(item.get("status") == "unsupported" for item in results)
    chair = agent.ctx.scene.snapshot()["selected"]
    assert chair["kind"] == "chair"
    assert "engine" not in (chair.get("parts") or {})


def test_final_search_failure_and_invalid_model(tmp_path: Path) -> None:
    empty = search_3d_assets(
        "unicorn sculpture",
        search_enabled=True,
        web_search=lambda query, limit=5: {
            "status": "ok",
            "results": [{"title": "Blog", "url": "https://example.com/post", "snippet": "pictures"}],
        },
    )
    assert empty["hits"] == []
    assert empty["fallback"] == "procedural"
    assert empty["status"] in {"ok", "no_compatible_asset"}

    class HtmlClient:
        def get(self, url: str) -> object:
            class Response:
                headers = {"content-type": "text/html"}
                content = b"<!doctype html><html><body>not a model</body></html>"

                def raise_for_status(self) -> None:
                    return None

            return Response()

        def close(self) -> None:
            return None

    fetched = fetch_model_asset("https://example.com/fake.glb", client=HtmlClient())
    assert fetched["ok"] is False
    assert fetched["reason"] == "invalid_file"
    agent = make_agent(tmp_path)
    imported = agent.ctx.scene.import_asset("https://example.com/fake.glb", name="turbine", client=HtmlClient())
    assert imported["imported"] is False
    assert imported["fallback"] is True
    assert imported["kind"] == "turbine"


def test_final_scene_survives_agent_restart(tmp_path: Path) -> None:
    first = make_agent(tmp_path)
    first.run(None, "Show me a turbine.")
    first.run(None, "Make it bigger.")
    selected = first.ctx.scene.digest()["selected_id"]
    scale = first.ctx.scene.snapshot()["selected"]["scale"][0]
    second = make_agent(tmp_path)
    assert second.ctx.scene.digest()["selected_id"] == selected
    assert second.ctx.scene.digest()["selected_kind"] == "turbine"
    assert second.ctx.scene.snapshot()["selected"]["scale"][0] == scale


def test_final_continuous_voice_and_hologram_contracts() -> None:
    root = Path(__file__).resolve().parent.parent
    voice = (root / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt").read_text(encoding="utf-8")
    activity = (root / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    app_js = (root / "frontend/app.js").read_text(encoding="utf-8")
    signal = (root / "frontend/js/signal.js").read_text(encoding="utf-8")
    manifest = (root / "android/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    assert "SpeechRecognizer" in voice
    assert "TextToSpeech" in voice
    assert "UtteranceProgressListener" in voice
    assert "after-tts" in voice
    assert "ERROR_INSUFFICIENT_PERMISSIONS" in voice
    assert "KryptonAndroidVoice" in activity
    assert "voice.destroy()" in activity
    assert "RECORD_AUDIO" in manifest
    assert "android.speech.RecognitionService" in manifest
    assert "KryptonAndroidVoice" in app_js
    assert "KryptonNativeVoice" in app_js
    assert "onSpeakDone" in app_js
    assert "handleHeardTranscript" in app_js
    assert "nativeVoiceActive" in app_js
    assert "RENDER_QUALITY" in signal
    assert '"HIGH"' in signal or "return \"HIGH\"" in signal
    assert '"MEDIUM"' in signal or "return \"MEDIUM\"" in signal
    assert '"LOW"' in signal or "return \"LOW\"" in signal
    assert "uQuality" in signal
    assert "pushBox(triangles" in signal
    assert "pushSphere" in signal
    assert "spaceship" in signal and "dinosaur" in signal and "phone" in signal
    assert "weakGpu" in signal and "mali-4" in signal
    assert "not-allowed" in app_js
    assert "text composer" in app_js.lower()
    assert "processing = false" in voice
    assert classify_modality("Show me a phone.") == "visual_3d"
    assert classify_modality("Show me a dinosaur.") == "visual_3d"


def test_final_select_previous_via_language(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "Show me a train.")
    train_id = agent.ctx.scene.digest()["selected_id"]
    agent.run(None, "Show me a car.")
    selected = agent.run(None, "Select the previous object.")
    assert "select" in _ops(selected)
    assert agent.ctx.scene.digest()["selected_id"] == train_id


def test_final_android_bridge_failure() -> None:
    unbound = RealAndroidPlatform(driver=UnboundDriver())
    missing = unbound.control("flashlight", on=True)
    assert missing["status"] == "unavailable"
    assert missing["executed"] is False

    class BoomDriver:
        def is_bound(self) -> bool:
            return True

        def execute(self, command: dict) -> dict:
            raise RuntimeError("bridge socket closed")

    boom = RealAndroidPlatform(driver=BoomDriver())
    failed = boom.control("volume", percent=20)
    assert failed["status"] == "unavailable"
    assert failed["executed"] is False
    assert "bridge" in (failed.get("reason") or failed.get("message") or "").lower()


def test_final_solar_system_is_generic(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Create a solar system.")
    kind = agent.ctx.scene.digest()["selected_kind"]
    assert kind == "solar_system"
    assert created["execution"]["status"] == "complete"


def test_final_visibility_orbit_zoom(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Show me a robot.")
    hidden = agent.run(created["session"]["id"], "Hide it.")
    assert "hide" in _ops(hidden)
    assert agent.ctx.scene.snapshot()["selected"]["visible"] is False
    orbit = agent.run(created["session"]["id"], "Orbit.")
    assert "camera" in _ops(orbit)
    zoomed = agent.run(created["session"]["id"], "Zoom in.")
    assert "camera" in _ops(zoomed)
    assert agent.ctx.scene.snapshot()["camera"]["distance"] < 3.15

