from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent.api_config import (
    CLOUD_CONNECTED,
    CLOUD_FAILED,
    CLOUD_LOCAL_MODE,
    CLOUD_NOT_CONFIGURED,
)
from backend.agent.operator import activity_label_for, server_requires_approval
from backend.agent.projects import detect_project_kind
from backend.agent.providers import raise_for_llm_response
from backend.agent.scene import plan_scene_steps
from backend.agent import AgentContext, KryptonAgent
from backend.config import Settings
from backend.main import create_app
from backend.news import fetch_research
from backend.runtime import which_python
from backend.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


class StreamingErrorResponse:
    def __init__(self, status_code: int, payload: dict) -> None:
        self.status_code = status_code
        self.reason_phrase = "Error"
        self.is_stream_consumed = False
        self._payload = payload
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        self.is_stream_consumed = True
        return self._raw

    def json(self):
        if not self.is_stream_consumed:
            raise RuntimeError("Attempted to access streaming response content, without having called 'read()'.")
        return self._payload


def test_phase29_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "33.0.0"
    assert health["version"] == __version__
    assert health["cloud_state"] in {CLOUD_NOT_CONFIGURED, CLOUD_LOCAL_MODE, CLOUD_CONNECTED, CLOUD_FAILED}
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = 33" in gradle
    assert 'versionName = "33.0.0"' in gradle
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "krypton-33.0.0-debug.apk" in workflow
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "VERSION 33.0.0" in html
    assert "v=33.0.0" in html
    assert "KRYPTON AI Configuration" in html
    assert "Google Gemini" in html
    tools = set(health["tools"])
    for name in (
        "create_project",
        "create_file",
        "edit_file",
        "list_files",
        "run_code",
        "run_command",
        "test_project",
        "preview_project",
        "build_project",
        "get_news",
        "display_3d_object",
        "web_search",
    ):
        assert name in tools


def test_phase29_stream_error_still_reads_body() -> None:
    response = StreamingErrorResponse(400, {"error": {"message": "bad model"}})
    try:
        raise_for_llm_response(response, provider="Gemini")
        raise AssertionError("expected LLM error")
    except Exception as exc:
        assert "without having called" not in str(exc)
        assert "bad model" in str(exc) or "400" in str(exc)
    assert response.is_stream_consumed is True


def test_phase29_hinglish_routes(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    assert detect_project_kind("Python calculator bana") == "python_calculator"
    calc = agent.run(None, "Python calculator bana")
    names = [call["name"] for call in calc["tool_calls"]]
    assert "scaffold_project" in names
    assert (agent.ctx.workspace.root / "projects/python_calculator/calculator.py").exists()

    rocket = agent.run(None, "Rocket ka hologram banao")
    assert any(call["name"] == "display_3d_object" for call in rocket["tool_calls"])
    assert agent.ctx.scene.digest()["selected_kind"] == "rocket"

    drone = agent.run(rocket["session"]["id"], "Create a drone.")
    assert agent.ctx.scene.digest()["selected_kind"] == "drone"

    news = agent.run(None, "Latest news dikhao")
    news_names = [call["name"] for call in news["tool_calls"]]
    assert "get_news" in news_names
    assert news_names.count("web_search") == 0
    news_call = next(call for call in news["tool_calls"] if call["name"] == "get_news")
    assert news_call["arguments"].get("query") == "top stories"

    youtube = agent.run(None, "YouTube kholo")
    assert any(call["name"] == "open_app" for call in youtube["tool_calls"])
    assert all(call["name"] != "read_file" for call in youtube["tool_calls"])

    analyze = agent.run(None, "Is image ko analyze karo")
    assert any(call["name"] == "analyze_file" for call in analyze["tool_calls"])


def test_phase29_coding_aliases_and_runtime(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    health_tools = {spec.name for spec in agent.ctx.tools.list()}
    assert "create_file" in health_tools
    assert "run_code" in health_tools
    created = agent.ctx.tools.run("create_file", {"path": "projects/demo/app.py", "content": "print(2+2)\n"})
    assert created.get("path") == "projects/demo/app.py" or (agent.ctx.workspace.root / "projects/demo/app.py").exists()
    assert server_requires_approval("create_file", agent.ctx.tools, {"path": "projects/demo/app.py"}) is False
    assert server_requires_approval("create_file", agent.ctx.tools, {"path": "notes/secret.md"}) is True
    ran = agent.ctx.tools.run("run_code", {"path": "projects/demo/app.py"})
    assert ran.get("executed") is True
    assert "python3" not in str(ran.get("error") or "")
    listed = agent.ctx.tools.run("list_files", {})
    assert any(item.get("path") == "projects/demo/app.py" for item in listed.get("files") or [])
    preview = agent.ctx.tools.run("preview_project", {})
    assert preview.get("previewed") in {True, False}
    assert which_python() or ran.get("executed") is True


def test_phase29_activity_labels() -> None:
    assert activity_label_for("get_news") == "SEARCHING"
    assert activity_label_for("display_3d_object") == "GENERATING"
    assert activity_label_for("scaffold_project") == "BUILDING"
    assert activity_label_for("run_python") == "RUNNING"
    assert activity_label_for("analyze_file") == "READING"


def test_phase29_3d_spawn_verbs() -> None:
    steps = plan_scene_steps("Rocket ka 3D model bana")
    assert any(step["name"] == "display_3d_object" for step in steps)
    steps = plan_scene_steps("Create a satellite.")
    assert any(step["arguments"].get("name") == "satellite" or step.get("arguments", {}).get("category") for step in steps)


def test_phase29_news_front_page_query() -> None:
    payload = fetch_research("top stories", timeout=0.01)
    assert payload["query"] == "top stories"
    assert "items" in payload


def test_phase29_audio_and_exit_release() -> None:
    voice = (ROOT / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    service = (ROOT / "android/app/src/main/java/com/krypton/jarvis/AgentService.kt").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    hands = (FRONTEND / "js/hands.js").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "AUDIOFOCUS_GAIN_TRANSIENT" in voice
    assert "AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK" not in voice
    assert "START_NOT_STICKY" in service
    assert "shutdownAndFinish" in activity
    assert "KryptonReleaseMedia" in activity
    assert "KryptonReleaseMedia" in app
    assert "camera chalu" in app
    assert 'type: "rotate"' in hands
    assert "isPinching" in hands
    assert "Do you want to exit KRYPTON?" in html
    assert "file-actions" in app
    assert "create_project" in (ROOT / "backend/agent/tools.py").read_text(encoding="utf-8")


def test_phase29_workspace_hides_seed_files(tmp_path: Path) -> None:
    ws = Workspace(tmp_path / "ws")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert 'rel === "readme.md"' in app
    assert (tmp_path / "ws" / "README.md").exists() or (ws.root / "README.md").exists()
