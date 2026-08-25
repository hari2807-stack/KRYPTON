from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.intel import analyze_bytes, conversational_reply, detect_language, fetch_webpage
from backend.agent.projects import detect_project_kind, scaffold_project
from backend.agent.scene import SceneGraph, normalize_kind
from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def make_agent(tmp_path: Path, search_enabled: bool = False) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=search_enabled)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase22_version_and_health(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "30.0.0"
    assert health["version"] == __version__
    for tool in ("read_webpage", "read_article", "analyze_file", "scaffold_project", "clear_memory"):
        assert tool in health["tools"]


def test_phase22_natural_conversation_languages(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    hello = agent.run(None, "Hello KRYPTON")
    assert hello["tool_calls"] == []
    assert "hey" in hello["reply"].lower()
    assert "I understood your message" not in hello["reply"]
    assert "UNDERSTOOD" not in hello["reply"]
    assert "INTENT" not in hello["reply"]
    assert "PLAN" not in hello["reply"]

    speak = agent.run(hello["session"]["id"], "Say something.")
    assert speak["tool_calls"] == []
    assert "krypton" in speak["reply"].lower() or "assistant" in speak["reply"].lower()

    how = agent.run(hello["session"]["id"], "How are you?")
    assert "ready" in how["reply"].lower() or "well" in how["reply"].lower()

    hindi = agent.run(hello["session"]["id"], "नमस्ते")
    assert detect_language("नमस्ते") == "hi"
    assert "नमस्ते" in hindi["reply"] or "KRYPTON" in hindi["reply"]

    hinglish = agent.run(hello["session"]["id"], "kaise ho bhai")
    assert detect_language("kaise ho bhai") == "hinglish"
    assert "hoon" in hinglish["reply"].lower() or "theek" in hinglish["reply"].lower()

    assert conversational_reply("this is a candidate update")
    assert "Hello" not in conversational_reply("this is a candidate update")


def test_phase22_holograms_are_not_train_only(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    session = agent.run(None, "Create a hologram of a heart.")["session"]["id"]
    assert agent.ctx.scene.digest()["selected_kind"] == "heart"
    agent.run(session, "Create a hologram of a molecule.")
    assert agent.ctx.scene.digest()["selected_kind"] == "molecule"
    agent.run(session, "Create a hologram of a satellite.")
    assert agent.ctx.scene.digest()["selected_kind"] == "satellite"
    agent.run(session, "Create a hologram of Earth.")
    assert agent.ctx.scene.digest()["selected_kind"] == "earth"
    agent.run(session, "Create a hologram of a car.")
    assert agent.ctx.scene.digest()["selected_kind"] == "car"
    agent.run(session, "Create a hologram of a banana.")
    assert normalize_kind("banana") == "banana"
    assert agent.ctx.scene.digest()["selected_kind"] == "banana"
    kinds = agent.ctx.scene.digest()["kinds"]
    assert "heart" in kinds and "car" in kinds
    graph = SceneGraph()
    graph.spawn("lamp", kind="lamp")
    assert graph.digest()["selected_kind"] == "lamp"


def test_phase22_coding_scaffold_calculator(tmp_path: Path) -> None:
    assert detect_project_kind("Build me a calculator.") == "calculator"
    assert detect_project_kind("Create a hologram of a calculator.") is None
    agent = make_agent(tmp_path)
    result = agent.run(None, "Build me a calculator.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "scaffold_project" in names
    assert "display_3d_object" not in names
    root = agent.ctx.workspace.root
    assert (root / "projects/calculator/index.html").is_file()
    assert (root / "projects/calculator/app.js").is_file()
    assert (root / "projects/calculator/api.py").is_file()
    html = (root / "projects/calculator/index.html").read_text(encoding="utf-8")
    assert "Calculator" in html
    files = scaffold_project("api")
    assert any(path.endswith("server.py") for path in files["files"])


def test_phase22_settings_local_fallback_and_attachments(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    settings = client.get("/api/settings").json()
    assert settings["llm_configured"] is False
    assert settings["cloud_ai_enabled"] is True
    probed = client.post("/api/settings/test").json()
    assert probed["ok"] is False
    assert probed["mode"] == "local"
    saved = client.put("/api/settings", json={"developer_mode": True, "llm_temperature": 0.4, "cloud_ai_enabled": False}).json()
    assert saved["developer_mode"] is True
    assert saved["cloud_ai_enabled"] is False
    csv = analyze_bytes("sample.csv", b"name,value\nalpha,1\nbeta,2\n", "text/csv")
    assert csv["kind"] == "csv"
    assert "name" in csv["summary"]
    image = analyze_bytes("shot.jpg", b"\xff\xd8\xff", "image/jpeg")
    assert image["status"] == "ok"
    assert image["kind"] == "image"
    attached = client.post(
        "/api/attachments",
        json={"filename": "notes.txt", "mime": "text/plain", "content": "Krypton remembers this file."},
    ).json()
    assert attached["status"] == "ok"
    assert "Krypton remembers" in attached["summary"]
    blocked = fetch_webpage("file:///etc/passwd")
    assert blocked["status"] == "blocked"


def test_phase22_frontend_is_assistant_not_dashboard() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    hands = (FRONTEND / "js" / "hands.js").read_text(encoding="utf-8")
    assert 'data-view="chat"' in html
    assert "startup" in html
    assert "/assets/logo.svg" in html
    assert "/assets/avatar.jpg" in html
    assert "hands.js" in html
    assert "Do you want to exit KRYPTON?" in html
    assert "Command center" not in html.split("view-command")[0]
    assert "INTENT" not in html
    assert (FRONTEND / "avatar.jpg").is_file()
    assert (FRONTEND / "logo.svg").is_file()
    assert "MediaPipe" in hands or "Hands" in hands
    assert "getUserMedia" in hands
    assert "KryptonHands" in hands
    assert "playStartup" in app
    assert "openCameraCapture" in app
    assert "pickMaleVoice" in app
    assert "sendToken" in app
    assert "#4fd2ff" in css
    source = "\n".join(
        [
            html,
            css,
            app,
            (ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8"),
        ]
    )
    assert "sk-" not in source or "sk-secret" not in source
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert 'versionName = "30.0.0"' in gradle
    activity = (ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    assert "RESOURCE_VIDEO_CAPTURE" in activity
    assert "KryptonAndroid" in activity
    assert "onBackPressed" in activity
    voice = (ROOT / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt").read_text(encoding="utf-8")
    assert "applyTtsVoice" in voice
    assert "hi" in voice
