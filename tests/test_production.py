from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.attachments import from_client
from backend.agent.coding import build_project, detect_project_request
from backend.agent.conversation import conversational_reply, detect_language
from backend.agent.dispatch import classify_modality
from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
ANDROID = ROOT / "android" / "app" / "src" / "main"


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)))


def test_production_version() -> None:
    assert __version__ == "22.0.0"


def test_official_logo_and_avatar_are_bundled() -> None:
    logo = FRONTEND / "krypton-logo.png"
    avatar = FRONTEND / "krypton-avatar.png"
    assert logo.is_file() and logo.stat().st_size > 1000
    assert avatar.is_file() and avatar.stat().st_size > 1000
    assert logo.read_bytes().startswith(b"\x89PNG")
    assert avatar.read_bytes().startswith(b"\x89PNG")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "/assets/krypton-logo.png" in html
    assert "/assets/krypton-avatar.png" in html
    assert 'id="prompt"' in html
    assert 'id="composer"' in html
    assert 'id="attach-btn"' in html
    assert 'id="chat-voice-btn"' in html
    assert 'id="startup"' in html
    assert "Do you want to exit KRyPTON?" in html
    assert "KRYPTON" in html
    app_js = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "stream_end" in app_js
    assert "AbortController" in app_js
    assert "KryptonAndroidVoice" in app_js
    assert "maleVoice" in app_js
    signal = (FRONTEND / "js" / "signal.js").read_text(encoding="utf-8")
    assert "pen" in signal and "heart" in signal and "atom" in signal
    assert "KryptonStudioDecor" in signal


def test_no_canned_tool_refusal(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    hello = agent.run(None, "Hello KRyPTON.")
    assert hello["execution"]["status"] == "complete"
    assert "did not need a tool" not in hello["reply"].lower()
    assert "krypton" in hello["reply"].lower()
    follow = agent.run(hello["session"]["id"], "How are you?")
    assert "did not need a tool" not in follow["reply"].lower()
    assert "ready" in follow["reply"].lower() or "good" in follow["reply"].lower() or "online" in follow["reply"].lower()


def test_english_hindi_hinglish_language() -> None:
    assert detect_language("Hello KRyPTON") == "en"
    assert detect_language("भाई कुछ interesting बता") == "hi"
    assert detect_language("Bhai latest AI news search kar") == "hinglish"
    en = conversational_reply("Hello KRyPTON")
    hi = conversational_reply("भाई कुछ interesting बता")
    hing = conversational_reply("Bhai mujhe kuch interesting bata")
    assert "KRyPTON" in en or "krypton" in en.lower()
    assert any("\u0900" <= ch <= "\u097F" for ch in hi)
    assert "bhai" in hing.lower() or "interesting" in hing.lower() or "octopus" in hing.lower() or "venus" in hing.lower()


def test_pen_heart_and_follow_up_edit(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    pen = agent.run(None, "Create a hologram of a pen.")
    assert agent.ctx.scene.digest()["selected_kind"] == "pen"
    assert "pen" in pen["reply"].lower()
    session = pen["session"]["id"]
    scaled = agent.run(session, "Make it bigger.")
    assert any(
        (call.get("result") or {}).get("op") == "scale"
        for call in scaled["tool_calls"]
        if call["name"] == "edit_3d_scene"
    )
    heart = agent.run(session, "Create a human heart.")
    assert agent.ctx.scene.digest()["selected_kind"] == "heart"


def test_calculator_website_is_built(tmp_path: Path) -> None:
    assert detect_project_request("Build me a calculator website.")["kind"] == "calculator"
    agent = make_agent(tmp_path)
    result = agent.run(None, "Build me a calculator website.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "build_project" in names
    preview = next(call["result"] for call in result["tool_calls"] if call["name"] == "build_project")
    index = agent.ctx.workspace.root / preview["preview"]
    assert index.is_file()
    html = index.read_text(encoding="utf-8")
    assert "Calculator" in html
    css = (agent.ctx.workspace.root / "projects" / preview["name"] / "styles.css").read_text(encoding="utf-8")
    assert "#234c70" in css
    server = (agent.ctx.workspace.root / "projects" / preview["name"] / "server.py").read_text(encoding="utf-8")
    assert "/api/calculate" in server


def test_attachment_reads_actual_text(tmp_path: Path) -> None:
    parsed = from_client(
        {
            "name": "notes.txt",
            "mime": "text/plain",
            "data": base64.b64encode(b"Project KRyPTON ships as a personal assistant.").decode("ascii"),
        }
    )
    assert parsed["ok"] is True
    assert "personal assistant" in parsed["text"]
    client = make_client(tmp_path)
    chat = client.post(
        "/api/chat",
        json={
            "message": "Summarize the attached file.",
            "attachments": [
                {
                    "name": "brief.txt",
                    "mime": "text/plain",
                    "content": "Remember that the launch name is Aurora.",
                }
            ],
        },
    )
    assert chat.status_code == 200
    assert "aurora" in chat.json()["reply"].lower()


def test_scene_clear_and_vitals(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    client.post("/api/chat", json={"message": "Create a hologram of a pen."})
    scene = client.get("/api/scene").json()
    assert scene["selected"]["kind"] == "pen"
    cleared = client.post("/api/scene/clear")
    assert cleared.status_code == 200
    assert cleared.json()["digest"]["object_count"] == 0
    status = client.get("/api/status").json()
    assert "vitals" in status
    assert status["vitals"]["ai"] in {"Local", "Connected"}


def test_android_exit_and_male_voice() -> None:
    strings = (ANDROID / "res" / "values" / "strings.xml").read_text(encoding="utf-8")
    assert "Do you want to exit KRyPTON?" in strings
    activity = (ANDROID / "java" / "com" / "krypton" / "jarvis" / "MainActivity.kt").read_text(encoding="utf-8")
    assert "onBackPressed" in activity
    assert "exit_prompt" in activity
    assert "onShowFileChooser" in activity
    voice = (ANDROID / "java" / "com" / "krypton" / "jarvis" / "VoiceController.kt").read_text(encoding="utf-8")
    assert "pickMaleVoice" in voice
    assert "DEVANAGARI" in voice
    stream = (ROOT / "backend" / "agent" / "stream.py").read_text(encoding="utf-8")
    assert "stream_end" in stream


def test_coding_not_classified_as_hologram() -> None:
    assert classify_modality("Build me a calculator website.") == "code"
    assert classify_modality("Create a hologram of a pen.") == "visual_3d"


def test_sandbox_build_helper(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    built = build_project(agent.ctx.workspace, "calculator", "calc-demo")
    assert built["preview"].endswith("index.html")
    assert any(path.endswith("server.py") for path in built["files"])
