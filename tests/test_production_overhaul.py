from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.agent import AgentContext, KryptonAgent
from backend.agent.stream import iter_sse
from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def make_agent(tmp_path: Path, search_enabled: bool = False) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=search_enabled)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path, search_enabled: bool = False) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=search_enabled)
    return TestClient(create_app(settings))


def parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    return events


def test_hello_and_conversation_complete(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    hello = client.post("/api/chat", json={"message": "Hello Krypton"})
    assert hello.status_code == 200
    body = hello.json()
    assert body["execution"]["status"] == "complete"
    assert body["execution"]["operator_state"] == "COMPLETED"
    assert "krypton" in body["reply"].lower()
    assert "thinking" not in body["execution"]["status"]

    spoken = client.post("/api/chat", json={"message": "Krypton, say something"})
    assert spoken.status_code == 200
    assert spoken.json()["execution"]["status"] == "complete"
    assert spoken.json()["reply"].strip()

    help_me = client.post("/api/chat", json={"message": "What can you do?"})
    assert help_me.status_code == 200
    assert "hologram" in help_me.json()["reply"].lower() or "tools" in help_me.json()["reply"].lower()


def test_stream_always_terminates_with_result(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    response = client.post("/api/chat/stream", json={"message": "Tell me something"})
    assert response.status_code == 200
    assert response.headers.get("connection", "").lower() == "close"
    events = parse_sse(response.text)
    types = [item["type"] for item in events]
    assert types[-1] == "stream_end"
    result = next(item for item in events if item["type"] == "result")
    assert result["reply"]
    assert result["execution"]["status"] == "complete"


def test_iter_sse_timeout_emits_result_and_stream_end() -> None:
    def hang(_emit):
        time.sleep(8)
        return {"reply": "late", "mode": "local"}

    chunks = list(iter_sse(hang, timeout_seconds=0.2))
    events = []
    for chunk in chunks:
        for line in chunk.splitlines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))
    types = [item["type"] for item in events]
    assert "error" in types
    assert types[-1] == "stream_end"
    result = next(item for item in events if item["type"] == "result")
    assert result.get("error")
    assert result.get("reply")


def test_hologram_and_clear_workspace(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Create a hologram of a train")
    assert created["execution"]["status"] == "complete"
    assert any(call["name"] in {"import_3d_asset", "display_3d_object"} for call in created["tool_calls"])
    assert agent.ctx.scene.digest()["selected_kind"] == "train"
    assert created["reply"].strip()

    cleared = agent.run(created["session"]["id"], "Clear the current workspace")
    assert cleared["execution"]["status"] == "complete"
    assert any(call["name"] == "edit_3d_scene" and (call.get("result") or {}).get("op") == "clear" for call in cleared["tool_calls"])
    assert agent.ctx.scene.digest()["object_count"] == 0


def test_invalid_and_offline_tool_surface_errors(tmp_path: Path) -> None:
    agent = make_agent(tmp_path, search_enabled=False)
    invalid = agent.run(None, "asdfzxcv qwerty 99999 ???")
    assert invalid["execution"]["status"] == "complete"
    assert invalid["reply"].strip()

    search = agent.run(None, "Search the web for quantum foam")
    assert search["execution"]["status"] == "complete"
    assert any(call["name"] == "web_search" for call in search["tool_calls"])
    result = next(call["result"] for call in search["tool_calls"] if call["name"] == "web_search")
    assert result.get("status") in {"disabled", "error", "ok"}
    if result.get("status") != "ok":
        assert "unavailable" in search["reply"].lower() or "disabled" in str(result).lower() or "search" in search["reply"].lower()


def test_live_panel_does_not_invent_device_values(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    live = client.get("/api/live").json()
    assert live["krypton_core"] == "online"
    assert live["android_bound"] is False
    assert live["device"]["battery"] is None
    assert live["device"]["wifi"] is None
    assert live["process"]["cpu_cores"]


def test_scene_edit_reset_and_logo_packaging() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    app_js = (FRONTEND / "app.js").read_text(encoding="utf-8")
    activity = (ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    strings = (ROOT / "android/app/src/main/res/values/strings.xml").read_text(encoding="utf-8")
    assert "Do you want to exit KRYPTON?" in html
    assert "boot-overlay" in html
    assert "pipeline-status" in html
    assert "composer" in html
    assert 'data-view="command"' in html
    assert 'data-view="workspace"' in html
    assert "/assets/krypton-logo.png" in html
    assert "--accent: #5ec8ff" in css
    assert "REQUEST_TIMEOUT_MS" in app_js
    assert "AbortController" in app_js
    assert "stream_end" in app_js
    assert "setProcessing" in app_js
    assert "THINKING was cancelled" in app_js
    assert "confirmExit" in activity
    assert "Do you want to exit KRYPTON?" in strings
    logo = (FRONTEND / "krypton-logo.png").read_bytes()
    launcher = (ROOT / "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png").read_bytes()
    assert logo.startswith(PNG_MAGIC)
    assert logo == launcher
    assert hashlib.sha256(logo).hexdigest() == hashlib.sha256(launcher).hexdigest()


def test_health_watchdog_flag(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["thinking_watchdog"] is True
    assert health["dispatch_timeout_seconds"] == 90
    assert health["jarvis_pipeline"] is True
