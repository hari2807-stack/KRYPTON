from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.scene import normalize_kind, plan_scene_steps
from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase25_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "34.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = 34" in gradle
    assert 'versionName = "34.0.0"' in gradle
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "krypton-34.0.0-debug.apk" in workflow


def test_phase25_kind_tokens_do_not_collide() -> None:
    assert normalize_kind("rocket") == "rocket"
    assert normalize_kind("earth") == "earth"
    assert normalize_kind("spacecraft") == "spaceship"
    assert normalize_kind("spaceship") == "spaceship"
    assert normalize_kind("pen") == "pen"
    assert normalize_kind("open") != "pen"
    assert normalize_kind("satellite") == "satellite"
    assert normalize_kind("saturn") == "earth"
    assert normalize_kind("brain") == "brain"
    assert normalize_kind("moon") == "moon"
    assert normalize_kind("heart") == "heart"
    assert normalize_kind("atom") == "molecule"


def test_phase25_holograms_and_duplicate(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    first = agent.run(None, "Create a rocket hologram.")
    assert any(call["name"] == "display_3d_object" for call in first["tool_calls"])
    digest = agent.ctx.scene.digest()
    assert digest.get("object_count", 0) >= 1
    assert digest.get("selected_kind") == "rocket"
    session = first["session"]["id"]
    bigger = agent.run(session, "Make it bigger.")
    assert any(call["name"] == "edit_3d_scene" for call in bigger["tool_calls"])
    after = agent.ctx.scene.digest()
    assert after.get("object_count") == digest.get("object_count")
    dup = agent.run(session, "Duplicate the selected object.")
    assert any((call.get("result") or {}).get("op") == "duplicate" or call["name"] == "edit_3d_scene" for call in dup["tool_calls"])
    assert agent.ctx.scene.digest().get("object_count", 0) >= digest.get("object_count", 0)
    earth = agent.run(None, "Create an Earth hologram.")
    assert any(call["name"] == "display_3d_object" for call in earth["tool_calls"])
    assert agent.ctx.scene.digest().get("selected_kind") in {"earth", "planet"}


def test_phase25_youtube_and_calculator_still_work(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    yt = agent.run(None, "Open YouTube.")
    names = [call["name"] for call in yt["tool_calls"]]
    assert "open_app" in names
    assert "read_file" not in names
    calc = agent.run(None, "Create a Python calculator.")
    assert any(call["name"] == "scaffold_project" for call in calc["tool_calls"])
    assert (agent.ctx.workspace.root / "projects/python_calculator/calculator.py").is_file()


def test_phase25_audio_keystore_and_avatar() -> None:
    voice = (ROOT / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    store = (ROOT / "android/app/src/main/java/com/krypton/jarvis/SecureStore.kt").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    signal = (FRONTEND / "js/signal.js").read_text(encoding="utf-8")
    create_body = voice.split("fun create()")[1].split("fun onResume")[0]
    assert "TextToSpeech(" not in create_body
    assert "SpeechRecognizer.createSpeechRecognizer" not in create_body
    assert "ensureTts" in voice
    assert "releaseTtsIfIdle" in voice
    assert "AUDIOFOCUS_GAIN_TRANSIENT" in voice
    assert "AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK" not in voice
    assert "SecureStore.put" in activity
    assert "AndroidKeyStore" in store
    assert "AES/GCM/NoPadding" in store
    assert "avatar-mouth" in html
    assert "speakMouth" in css
    assert "function typeHas" in signal
    assert 'typeHas("car", "vehicle")' in signal
    assert 'typeHas("satellite")' in signal
    assert "nudgeSelected" in signal
    assert "VERSION 34.0.0" in html
    assert plan_scene_steps("Create a spacecraft hologram.")[0]["arguments"]["name"] in {"spaceship", "spacecraft"}
