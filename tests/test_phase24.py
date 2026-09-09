from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.projects import detect_project_kind
from backend.agent.routing import looks_like_prompt_path, remap_step
from backend.agent.scene import plan_scene_steps
from backend.config import Settings
from backend.main import create_app
from backend.workspace import WorkspaceError

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase24_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "33.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = 33" in gradle
    assert 'versionName = "33.0.0"' in gradle
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "krypton-33.0.0-debug.apk" in workflow


def test_phase24_calculator_prompt_is_not_a_filename(tmp_path: Path) -> None:
    assert looks_like_prompt_path("Create a calculator") is True
    assert looks_like_prompt_path("calculator.py") is False
    mapped = remap_step(
        {"name": "write_file", "arguments": {"path": "Create a calculator", "content": "Create a calculator"}},
        "Create a calculator",
    )
    assert mapped is not None
    assert mapped["name"] == "scaffold_project"
    assert mapped["arguments"]["kind"] == "calculator"
    agent = make_agent(tmp_path)
    result = agent.run(None, "Create a calculator.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "scaffold_project" in names
    assert "write_file" not in names
    root = agent.ctx.workspace.root
    assert not (root / "Create a calculator").exists()
    assert (root / "projects/calculator/index.html").is_file()
    assert (root / "projects/calculator/styles.css").is_file()
    assert (root / "projects/calculator/app.js").is_file()


def test_phase24_python_calculator_writes_calculator_py(tmp_path: Path) -> None:
    assert detect_project_kind("Create a Python calculator.") == "python_calculator"
    agent = make_agent(tmp_path)
    result = agent.run(None, "Create a Python calculator.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "scaffold_project" in names
    assert "run_python" in names
    calc = agent.ctx.workspace.root / "projects/python_calculator/calculator.py"
    alias = agent.ctx.workspace.root / "projects/python_calculator/calc.py"
    assert calc.is_file()
    assert alias.is_file()
    run = next(call for call in result["tool_calls"] if call["name"] == "run_python")
    stdout = (run.get("result") or {}).get("stdout") or ""
    assert "99" in stdout or "12" in stdout
    path = (run.get("result") or {}).get("path") or ""
    assert path.endswith("calculator.py") or path.endswith("calc.py")


def test_phase24_open_youtube_does_not_search_files(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "Open YouTube.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "open_app" in names
    assert "read_file" not in names
    assert "list_workspace" not in names
    opened = next(call for call in result["tool_calls"] if call["name"] == "open_app")
    assert (opened.get("result") or {}).get("package") == "com.google.android.youtube"
    hindi = agent.run(None, "Youtube kholo")
    assert any(call["name"] == "open_app" for call in hindi["tool_calls"])
    mapped = remap_step({"name": "read_file", "arguments": {"path": "YouTube"}}, "Open YouTube")
    assert mapped is not None
    assert mapped["name"] == "open_app"


def test_phase24_hologram_spawns_procedural_object(tmp_path: Path) -> None:
    steps = plan_scene_steps("Create a pen hologram.")
    names = [step["name"] for step in steps]
    assert "display_3d_object" in names
    assert "search_3d_asset" not in names
    rocket = plan_scene_steps("Create a rocket hologram.")
    assert rocket[0]["name"] == "display_3d_object"
    assert rocket[0]["arguments"]["name"] in {"rocket", "missile"}
    agent = make_agent(tmp_path)
    result = agent.run(None, "Create a rocket hologram.")
    names = [call["name"] for call in result["tool_calls"]]
    assert "display_3d_object" in names
    assert "No compatible GLB" not in (result.get("reply") or "")
    digest = agent.ctx.scene.digest()
    assert digest.get("object_count", 0) >= 1
    assert (digest.get("selected_kind") or "") in {"rocket", "model", "pen"} or digest.get("object_count", 0) >= 1
    persist = tmp_path / "scene.json"
    assert persist.is_file()
    bigger = agent.run(None, "Make it bigger.")
    assert any(call["name"] == "edit_3d_scene" for call in bigger["tool_calls"])
    after = agent.ctx.scene.digest()
    assert after.get("object_count") == digest.get("object_count")


def test_phase24_prompt_path_rejected_by_workspace(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    try:
        agent.ctx.workspace.write_file("Create a calculator", "nope")
        raised = False
    except WorkspaceError:
        raised = True
    assert raised is True
    client = make_client(tmp_path)
    response = client.put("/api/workspace/file", json={"path": "Create a calculator", "content": "nope"})
    assert response.status_code == 400


def test_phase24_frontend_viewers_audio_and_startup() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    voice = (ROOT / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    service = (ROOT / "android/app/src/main/java/com/krypton/jarvis/AgentService.kt").read_text(encoding="utf-8")
    assert "startup-logo" in html
    assert 'src="/assets/logo.svg"' in html
    assert "VERSION 33.0.0" in html
    assert "logoAssemble" in css
    assert "lightSweep" in css
    assert "speakAloud" in app
    assert "speakForced" in app
    assert "isImagePath" in app
    assert "looksLikePromptPath" in app
    assert "files-workbench" in app
    assert "AUDIOFOCUS_GAIN_TRANSIENT" in voice
    assert "AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK" not in voice
    assert "abandonAudioFocus" in voice
    assert "rebuildRecognizer()" not in voice.split("fun create()")[1].split("fun onResume")[0]
    assert "speakForced" in voice
    assert "saveSecret" in activity
    assert "mediaPlaybackRequiresUserGesture = true" in activity
    assert "IMPORTANCE_MIN" in service
    assert "setSound(null" in service
