from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.intel import analyze_bytes, conversational_reply
from backend.agent.projects import detect_project_kind
from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x00\x03\x00\x01"
    b"\x00\x05\x00\x01\x0d\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase23_version_and_run_python_tool(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "25.0.0"
    assert health["version"] == __version__
    assert "run_python" in health["tools"]
    assert "scaffold_project" in health["tools"]
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = 25" in gradle
    assert 'versionName = "25.0.0"' in gradle


def test_phase23_python_calculator_is_real_project(tmp_path: Path) -> None:
    assert detect_project_kind("Build me a calculator.") == "calculator"
    assert detect_project_kind("Create a Python calculator.") == "python_calculator"
    assert detect_project_kind("Create a phyton code for calculating number") == "python_calculator"
    agent = make_agent(tmp_path)
    result = agent.run(None, "Create a Python calculator.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "scaffold_project" in names
    assert "run_python" in names
    assert "display_3d_object" not in names
    calc = agent.ctx.workspace.root / "projects/python_calculator/calc.py"
    assert calc.is_file()
    run = next(call for call in result["tool_calls"] if call["name"] == "run_python")
    assert run.get("ok") is not False
    stdout = (run.get("result") or {}).get("stdout") or ""
    assert "99" in stdout or "12" in stdout
    assert "here is some code" not in result["reply"].lower()


def test_phase23_images_are_processed_not_rejected() -> None:
    jpeg = analyze_bytes("shot.jpg", b"\xff\xd8\xff", "image/jpeg")
    assert jpeg["status"] == "ok"
    assert jpeg["kind"] == "image"
    assert jpeg["vision"] == "metadata"
    png = analyze_bytes("photo.png", PNG_1X1, "image/png")
    assert png["status"] == "ok"
    assert png["width"] == 1
    assert png["height"] == 1
    assert "I don't have on-device vision" not in (png.get("summary") or "")


def test_phase23_attachment_api_stores_image_bytes(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    payload = base64.b64encode(PNG_1X1).decode("ascii")
    attached = client.post(
        "/api/attachments",
        json={"filename": "camera.jpg", "mime": "image/png", "content_base64": payload},
    ).json()
    assert attached["status"] == "ok"
    assert attached["kind"] == "image"
    assert attached["path"].startswith("uploads/")
    assert attached["width"] == 1
    assert attached["height"] == 1
    stored = tmp_path / "workspace" / attached["path"]
    assert stored.is_file()
    assert stored.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_phase23_capability_replies_are_natural() -> None:
    english = conversational_reply("What can you do?")
    hindi = conversational_reply("Tum क्या-क्या kar sakte ho")
    hinglish = conversational_reply("kya kar sakte ho")
    for reply in (english, hindi, hinglish):
        assert "What would you like to do?" not in reply
        assert "I can help you with" not in reply
    assert "hologram" in english.lower() or "code" in english.lower()
    assert "कोड" in hindi or "hologram" in hindi.lower() or "वेब" in hindi
    assert "hoon" in hinglish.lower() or "sakta" in hinglish.lower()


def test_phase23_frontend_voice_layout_and_camera() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    voice = (ROOT / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt").read_text(encoding="utf-8")
    assert 'id="voice-output-toggle"' in html
    assert "Voice Off" in html
    assert 'id="camera-front"' in html
    assert 'id="camera-rear"' in html
    assert "home-only" in html
    assert 'id="scene-command"' in html
    assert "body:not([data-view=\"chat\"]) .system-widget" in css
    assert "grid-template-columns: var(--nav) 1fr;" in css
    assert "var(--nav) 1fr 220px" not in css
    assert "no-preview" in css
    assert "#camera-preview.mirror" in css
    assert "toggleVoiceInput" in app
    assert "state.voiceOutput = true" not in app
    assert "startCamera" in app
    assert "showAttachChip" in app
    assert "setTtsEnabled" in app
    assert "onShowFileChooser" in activity
    assert "ACTION_OPEN_DOCUMENT" in activity
    assert "setTtsEnabled" in voice
    assert "ttsEnabled && !voiceMode" in voice or "!ttsEnabled && !voiceMode" in voice
