from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.api_config import (
    CLOUD_AUTH_ERROR,
    CLOUD_CONNECTED,
    CLOUD_MODEL_ERROR,
    CLOUD_NETWORK_ERROR,
    CLOUD_RATE_LIMITED,
)
from backend.agent.gemini import DEFAULT_GEMINI_BASE
from backend.agent.llm import LLMError
from backend.agent.scene import SceneGraph, plan_scene_steps
from backend.config import Settings
from backend.main import create_app
from backend.runtime import (
    ERROR,
    SUCCESS,
    TIMEOUT,
    attach_execution_state,
    embedded_android,
    execute_python_file,
    execute_python_source,
    which_python,
)
from backend.workspace import Workspace
from tests.test_phase27 import FakeGeminiClient
from tests.test_phase30 import FAKE_KEY

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
ANDROID_VOICE = ROOT / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt"


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


def make_agent(tmp_path: Path, **kwargs) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False, **kwargs)
    return KryptonAgent(AgentContext(settings))


def test_phase32_version_is_consistent(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "34.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "versionCode = 34" in gradle
    assert 'versionName = "34.0.0"' in gradle
    assert 'applicationId = "com.krypton.jarvis"' in gradle
    assert "VERSION 34.0.0" in html
    assert "v=34.0.0" in html
    assert "krypton-34.0.0-debug.apk" in workflow


def test_phase32_gemini_200_sets_connected_only_after_success(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        if str(url).endswith(":generateContent"):
            assert headers["x-goog-api-key"] == FAKE_KEY
            return 200, {"candidates": [{"content": {"parts": [{"text": "pong"}], "role": "model"}}]}
        return 200, {"models": []}

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    before = client.get("/health").json()
    assert before["cloud_state"] != CLOUD_CONNECTED
    result = client.post(
        "/api/settings/test",
        json={
            "llm_provider": "gemini",
            "llm_api_key": FAKE_KEY,
            "llm_model": "gemini-3.5-flash",
            "llm_base_url": DEFAULT_GEMINI_BASE,
        },
    ).json()
    assert result["ok"] is True
    assert result["state"] == CLOUD_CONNECTED
    health = client.get("/health").json()
    assert health["cloud_state"] == CLOUD_CONNECTED
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["cloud_last_state"] == CLOUD_CONNECTED
    assert saved["llm_api_key"] == FAKE_KEY


def test_phase32_gemini_status_matrix_keeps_key(tmp_path: Path, monkeypatch) -> None:
    cases = [
        (429, CLOUD_RATE_LIMITED, "quota"),
        (401, CLOUD_AUTH_ERROR, "auth"),
        (403, CLOUD_AUTH_ERROR, "auth"),
        (404, CLOUD_MODEL_ERROR, "not_found"),
    ]
    for status, state, kind in cases:
        client = make_client(tmp_path / str(status))

        def handler(method, url, headers, payload, status=status):
            return status, {"error": {"code": status, "message": f"http {status}"}}

        monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
        failed = client.post(
            "/api/settings/test",
            json={
                "llm_provider": "gemini",
                "llm_api_key": FAKE_KEY,
                "llm_model": "gemini-3.5-flash",
                "llm_base_url": DEFAULT_GEMINI_BASE,
            },
        ).json()
        assert failed["ok"] is False
        assert failed["kind"] == kind
        assert failed["state"] == state
        settings = client.get("/api/settings").json()
        assert settings["llm_api_key_set"] is True
        assert settings["cloud_state"] == state
        assert settings["cloud_state"] != CLOUD_CONNECTED
        disk = json.loads((tmp_path / str(status) / "settings.json").read_text(encoding="utf-8"))
        assert disk["llm_api_key"] == FAKE_KEY


def test_phase32_gemini_network_failure(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    class BoomClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, *args, **kwargs):
            raise httpx.ConnectError("offline")

        def stream(self, *args, **kwargs):
            raise httpx.ConnectError("offline")

        def get(self, *args, **kwargs):
            raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "Client", BoomClient)
    failed = client.post(
        "/api/settings/test",
        json={
            "llm_provider": "gemini",
            "llm_api_key": FAKE_KEY,
            "llm_model": "gemini-3.5-flash",
            "llm_base_url": DEFAULT_GEMINI_BASE,
        },
    ).json()
    assert failed["kind"] == "network"
    assert failed["state"] == CLOUD_NETWORK_ERROR
    settings = client.get("/api/settings").json()
    assert settings["llm_api_key_set"] is True
    assert settings["cloud_state"] != CLOUD_CONNECTED


def test_phase32_rate_limited_skips_llm_and_does_not_dump_quota(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key=FAKE_KEY,
        llm_provider="gemini",
        llm_model="gemini-3.5-flash",
        llm_base_url=DEFAULT_GEMINI_BASE,
        search_enabled=False,
    )
    ctx = AgentContext(settings)
    ctx.settings_file.save({**ctx.settings_file.load(), "llm_api_key": FAKE_KEY, "cloud_last_state": CLOUD_RATE_LIMITED, "cloud_ai_enabled": True})
    calls: list[int] = []

    def fail(*_args, **_kwargs):
        calls.append(1)
        raise LLMError("Gemini HTTP 429: quota", status_code=429, kind="quota")

    monkeypatch.setattr("backend.agent.core.LLMClient.chat_stream", fail)
    agent = KryptonAgent(ctx)
    result = agent.run(None, "Create a hologram of a mobile phone")
    assert calls == []
    assert result["execution"]["status"] == "complete"
    assert any(call["name"] == "display_3d_object" for call in result["tool_calls"])
    assert agent.ctx.scene.digest()["selected_kind"] == "phone"
    reply = result["reply"]
    assert "generate_content_free_tier_requests" not in reply
    assert "You exceeded your current quota" not in reply
    saved = ctx.settings_file.load()
    assert saved["llm_api_key"] == FAKE_KEY
    assert saved["cloud_last_state"] == CLOUD_RATE_LIMITED


def test_phase32_request_lifecycle_reaches_terminal_states(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    success = agent.run(None, "What time is it?")
    assert success["execution"]["status"] == "complete"
    assert success["execution"]["status"] != "planning"
    error = execute_python_source("raise RuntimeError('boom')")
    assert error["ok"] is False
    assert error["code"] == 1
    assert "RuntimeError" in error["stderr"]
    timed = execute_python_source("while True:\n    pass\n", timeout=0.2)
    assert timed["timed_out"] is True
    assert timed["code"] == 124
    assert timed["state"] == TIMEOUT
    assert timed["ok"] is False
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert 'timeoutErr.code = "TIMEOUT"' in app
    assert "would not stay in WORKING" in app
    assert "function canonicalUiPhase(" in app
    assert "detail.textContent = phase" in app
    assert "try { await loadHealth(); }" in app
    assert "setCodingStatus(\"RUNNING\")" in app
    assert "setCodingStatus(\"SUCCESS\")" in app
    assert "setCodingStatus(\"ERROR\")" in app
    assert "setCodingStatus(\"TIMEOUT\")" in app
    assert "function pythonExecutionState(result)" in app
    assert "function applyPythonRunResult(result, token)" in app
    assert "if (token !== state.codeRunToken) return false;" in app
    assert "if (state.codingRunSettled && text === \"RUNNING\") return false;" in app
    assert "Fixing..." not in app
    assert "setCodingStatus(\"Writing...\")" not in app


def test_phase32_python_calculator_really_runs(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Create a Python calculator in calculator.py")
    assert created["execution"]["status"] == "complete"
    root = agent.ctx.workspace.root
    calc = next(path for path in root.rglob("calculator.py"))
    rel = str(calc.relative_to(root)).replace("\\", "/")
    ran = execute_python_file(root, rel, ["12*8"], timeout=4.0)
    assert ran["executed"] is True
    assert ran["ok"] is True
    assert ran["code"] == 0
    assert ran["state"] == SUCCESS
    assert "12*8 = 96" in (ran["stdout"] or "")
    assert (ran["stderr"] or "") == ""
    boom = execute_python_file(root, rel, ["not-a-sum"], timeout=4.0)
    assert boom["ok"] is False
    assert boom["code"] != 0
    assert boom["stderr"]
    missing = execute_python_file(root, "projects/missing.py", ["12*8"])
    assert missing["executed"] is False
    assert missing["code"] == 2
    assert "File not found" in missing["stderr"]
    ws = Workspace(root)
    term = ws.run(f"python {rel} 12*8", timeout=4.0)
    assert term["code"] == 0
    assert "12*8 = 96" in (term["stdout"] or "")
    ran_tool = agent.run(created["session"]["id"], "run the python calculator")
    run_call = next(call for call in ran_tool["tool_calls"] if call["name"] == "run_python")
    assert run_call["result"].get("code") is not None
    assert "96" in json.dumps(run_call["result"]) or "12" in json.dumps(run_call["result"])


def test_phase32_android_python_never_subprocesses_chaquopy(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KRYPTON_EMBEDDED", "1")
    assert embedded_android() is True
    assert which_python() is None
    from backend.agent.projects import scaffold_project

    ws = Workspace(tmp_path / "ws")
    files = scaffold_project("python_calculator")["files"]
    ws.write_file("calculator.py", files["projects/python_calculator/calculator.py"])
    monkeypatch.setattr("backend.workspace.which_python", lambda: "/data/data/com.krypton.jarvis/files/chaquopy/python")
    monkeypatch.setattr("backend.workspace.embedded_android", lambda: True)
    result = ws.run("python calculator.py 12*8", timeout=4.0)
    assert "dalvik-cache" not in (result.get("stderr") or "")
    assert result.get("runtime") == "in-process" or result.get("binary") == "in-process"
    assert result["code"] == 0
    assert "12*8 = 96" in (result["stdout"] or "")


def test_phase32_python_runtime_error_and_nonzero_exit(tmp_path: Path) -> None:
    ws = Workspace(tmp_path / "ws")
    ws.write_file("boom.py", "import sys\nprint('going')\nprint('bad', file=sys.stderr)\nsys.exit(7)\n")
    result = execute_python_file(ws.root, "boom.py", timeout=4.0)
    assert result["ok"] is False
    assert result["code"] == 7
    assert result["state"] == ERROR
    assert "going" in result["stdout"]
    assert "bad" in result["stderr"]
    timed = execute_python_source("while True:\n    pass\n", timeout=0.2)
    assert timed["timed_out"] is True
    assert timed["code"] == 124
    assert timed["state"] == TIMEOUT
    assert timed["ok"] is False


def _simulate_coding_status_machine():
    """Mirror frontend applyCodingRunStatus token + settled guards."""
    ui = {"token": 0, "settled": False, "status": ""}

    def apply(label: str, token: int) -> None:
        if token != ui["token"]:
            return
        if ui["settled"] and label == "RUNNING":
            return
        if label == "RUNNING":
            ui["settled"] = False
            ui["status"] = "RUNNING"
            return
        if label in {SUCCESS, ERROR, TIMEOUT, "CANCELLED"}:
            ui["settled"] = True
            ui["status"] = label

    return ui, apply


def test_phase32_python_timeout_sets_terminal_state(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KRYPTON_EMBEDDED", "1")
    hang_src = "while True:\n    pass\n"
    source = execute_python_source(hang_src, timeout=0.25)
    assert source["code"] == 124
    assert source["timed_out"] is True
    assert source["state"] == TIMEOUT
    assert source["ok"] is False
    assert source["state"] != "RUNNING"

    ws = Workspace(tmp_path / "ws")
    ws.write_file("hang.py", hang_src)
    file_res = execute_python_file(ws.root, "hang.py", timeout=0.25)
    assert file_res["code"] == 124
    assert file_res["timed_out"] is True
    assert file_res["state"] == TIMEOUT
    assert file_res["ok"] is False

    term = ws.run("python hang.py", timeout=0.25)
    assert term["code"] == 124
    assert term["timed_out"] is True
    assert term["state"] == TIMEOUT
    assert term["ok"] is False
    assert "dalvik-cache" not in (term.get("stderr") or "")

    client = make_client(tmp_path / "http")
    written = client.put("/api/workspace/file", json={"path": "hang.py", "content": hang_src})
    assert written.status_code == 200
    http_res = client.post(
        "/api/workspace/terminal",
        json={"command": "python hang.py", "timeout": 0.25},
    ).json()
    assert http_res["code"] == 124
    assert http_res["timed_out"] is True
    assert http_res["state"] == TIMEOUT
    assert http_res["ok"] is False

    stamped = attach_execution_state(
        {"ok": False, "code": 124, "timed_out": True, "executed": True, "stdout": "", "stderr": ""}
    )
    assert stamped["state"] == TIMEOUT
    assert stamped["ok"] is False
    success = attach_execution_state({"ok": True, "code": 0, "executed": True, "stdout": "ok", "stderr": ""})
    assert success["state"] == SUCCESS

    ui, apply = _simulate_coding_status_machine()
    ui["token"] += 1
    token = ui["token"]
    apply("RUNNING", token)
    assert ui["status"] == "RUNNING"
    apply(http_res["state"], token)
    assert ui["status"] == TIMEOUT
    apply("RUNNING", token)
    assert ui["status"] == TIMEOUT
    apply("SUCCESS", token - 1)
    apply("RUNNING", token - 1)
    assert ui["status"] == TIMEOUT
    assert ui["status"] != "RUNNING"

    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "codeRunToken" in app
    assert "codingRunSettled" in app
    assert "applyPythonRunResult(result, token)" in app
    assert "pythonExecutionState(result)" in app
    assert "if (state.codingRunSettled && text === \"RUNNING\") return;" in app

    agent = make_agent(tmp_path / "agent")
    agent.ctx.workspace.write_file("hang.py", hang_src)
    monkeypatch.setattr(
        "backend.runtime.execute_python_file",
        lambda *args, **kwargs: attach_execution_state(
            {
                "ok": False,
                "code": 124,
                "timed_out": True,
                "executed": True,
                "stdout": "",
                "stderr": "Execution timed out.",
                "path": "hang.py",
            }
        ),
    )
    executed = agent._execute_tool("run_python", {"path": "hang.py"})
    assert executed["ok"] is False
    assert executed["result"]["state"] == TIMEOUT
    assert executed["result"]["code"] == 124


def test_phase32_3d_geometry_is_recognizable() -> None:
    signal = (FRONTEND / "js/signal.js").read_text(encoding="utf-8")
    assert 'typeHas("phone", "smartphone", "mobile", "cellphone")' in signal
    assert "pushCylinderZ(triangles, s * 0.055" in signal
    assert 'typeHas("rocket", "missile")' in signal
    assert "pushConeY(triangles, s * 0.2, s * 0.42, s * 1.12" in signal
    assert 'typeHas("drone", "quadcopter", "uav")' in signal
    assert "blade * Math.PI" in signal
    assert 'typeHas("train", "locomotive")' in signal
    assert 'typeHas("car", "vehicle")' in signal
    assert "pushCylinderZ(triangles, wr" in signal
    assert "const s = 1.08 * scale" in signal


def test_phase32_object_switching_and_multi_spawn(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    rocket = agent.run(None, "Create a rocket")
    assert any(call["name"] == "display_3d_object" for call in rocket["tool_calls"])
    assert agent.ctx.scene.digest()["selected_kind"] == "rocket"
    session = rocket["session"]["id"]
    phone = agent.run(session, "Now create a mobile phone")
    assert any(call["name"] == "display_3d_object" for call in phone["tool_calls"])
    digest = agent.ctx.scene.digest()
    assert digest["selected_kind"] == "phone"
    kinds = digest["kinds"]
    assert "rocket" in kinds and "phone" in kinds
    objects = {item["kind"]: item for item in agent.ctx.scene.snapshot()["objects"]}
    assert objects["phone"]["position"] != objects["rocket"]["position"]
    both = plan_scene_steps("Create a phone and a rocket")
    names = [step["arguments"].get("name") for step in both if step["name"] == "display_3d_object"]
    assert "phone" in names and "rocket" in names
    select = plan_scene_steps("Select the phone", agent.ctx.scene)
    assert any(step["name"] == "edit_3d_scene" and step["arguments"].get("op") == "select" for step in select)
    scaled = agent.run(session, "Make the phone bigger")
    assert any((call.get("result") or {}).get("op") == "scale" or call["name"] == "edit_3d_scene" for call in scaled["tool_calls"])
    assert agent.ctx.scene.snapshot()["selected"]["kind"] == "phone"
    rotated = agent.run(session, "Rotate the rocket")
    assert agent.ctx.scene.snapshot()["selected"]["kind"] == "rocket"
    graph = SceneGraph()
    graph.spawn("rocket", kind="rocket")
    graph.edit("transform", position=[0.1, 0.2, 0.3], rotation=[0, 15, 0], scale=[1.2, 1.2, 1.2])
    obj = graph.snapshot()["selected"]
    assert obj["position"] == [0.1, 0.2, 0.3]
    assert obj["rotation"][1] == 15
    assert obj["scale"][0] == 1.2


def test_phase32_voice_male_selection_and_off_stop() -> None:
    voice = ANDROID_VOICE.read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert 'name.contains("tpd")' in voice
    assert 'name.contains("sfg")' in voice
    assert "fun setTtsEnabled(on: Boolean)" in voice
    assert "stopSpeakingInternal(emitDone = true)" in voice
    assert "(!ttsEnabled && !force)" in voice
    assert "en-us-x-tpd" in app
    assert "en-us-x-sfg" in app
    assert "if (!state.voiceOutput)" in app
    assert "NativeVoice.stopSpeaking()" in app
    assert "Male voice output" in html
    assert "Voice Off" in html


def test_phase32_existing_features_still_wired() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    hands = (FRONTEND / "js/hands.js").read_text(encoding="utf-8")
    assert "code-workspace" in app
    assert "sanitize" in (ROOT / "backend/agent/api_config.py").read_text(encoding="utf-8").lower() or "sanitize_llm_base_url" in (ROOT / "backend/agent/api_config.py").read_text(encoding="utf-8")
    assert "HAND TRACKING: ON" in app
    assert 'type: "pinch-drag"' in hands
    assert 'id="state-working"' in html
    assert 'id="state-detail"' in html
    assert "Ask KRYPTON" in app
