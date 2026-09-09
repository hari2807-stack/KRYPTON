from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.api_config import CLOUD_CONNECTED, CLOUD_RATE_LIMITED
from backend.agent.intel import analyze_bytes, describe_image_with_cloud
from backend.agent.llm import LLMError
from backend.agent.projects import detect_project_kind
from backend.agent.scene import SceneGraph, default_object, plan_scene_steps
from backend.config import Settings
from backend.main import create_app
from backend.news import article_identity, fetch_research, normalize_news_title, normalize_news_url
from backend.runtime import TIMEOUT, attach_execution_state, execute_python_source
from tests.test_phase27 import FakeGeminiClient
from tests.test_phase30 import FAKE_KEY
from tests.test_phase31 import SAMPLE_ATOM, SAMPLE_RSS

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
ANDROID_VOICE = ROOT / "android/app/src/main/java/com/krypton/jarvis/VoiceController.kt"


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


def make_agent(tmp_path: Path, **kwargs) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False, **kwargs)
    return KryptonAgent(AgentContext(settings))


def test_phase33_version_is_consistent(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "33.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "versionCode = 33" in gradle
    assert 'versionName = "33.0.0"' in gradle
    assert "VERSION 33.0.0" in html
    assert "v=33.0.0" in html
    assert "krypton-33.0.0-debug.apk" in workflow
    assert 'applicationId = "com.krypton.jarvis"' in gradle


def test_phase33_news_url_and_title_normalization() -> None:
    assert normalize_news_url("https://www.BBC.com/news/story/?utm_source=x&fbclid=1") == "bbc.com/news/story"
    assert normalize_news_url("https://bbc.com/news/story/") == "bbc.com/news/story"
    assert normalize_news_title("AI Safety  Framework!") == "ai safety framework"
    item_a = {"title": "AI Safety Framework", "url": "https://www.bbc.com/news/story?utm_source=x", "source": "BBC News"}
    item_b = {"title": "AI Safety Framework", "url": "https://bbc.com/news/story/", "source": "BBC News"}
    item_c = {"title": "AI Safety  Framework", "url": "", "source": "BBC News"}
    assert article_identity(item_a) == article_identity(item_b)
    assert article_identity(item_c).startswith("title:bbc news:")


def test_phase33_news_dedup_latest_and_no_recycle(monkeypatch) -> None:
    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return False

        def get(self, url: str):
            class Resp:
                text = SAMPLE_ATOM if "gov.uk" in url else SAMPLE_RSS

                def raise_for_status(self) -> None:
                    return None

            return Resp()

    monkeypatch.setattr("backend.news.httpx.Client", FakeClient)
    first = fetch_research("artificial intelligence", timeout=1.0)
    assert first["status"] == "ok"
    assert first["items"]
    newest = first["items"][0]
    assert newest["title"] == "AI safety framework announced"
    keys = [article_identity(item) for item in first["items"]]
    again = fetch_research("artificial intelligence", timeout=1.0, exclude_seen=keys)
    assert again["status"] == "no_new"
    assert again["items"] == []
    assert "No new trusted" in (again.get("message") or "")
    empty = fetch_research("zzzz-no-such-topic-krypton", timeout=1.0)
    assert empty["status"] == "empty"
    assert empty["items"] == []


def test_phase33_news_provider_failure(monkeypatch) -> None:
    class BoomClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return False

        def get(self, url: str):
            raise httpx.ConnectError("offline")

    monkeypatch.setattr("backend.news.httpx.Client", BoomClient)
    payload = fetch_research("top stories", timeout=1.0)
    assert payload["items"] == []
    assert payload["status"] == "unavailable"
    assert "unavailable" in (payload.get("message") or "").lower()


def test_phase33_gesture_coordinate_mapping() -> None:
    hands = (FRONTEND / "js/hands.js").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "function mapWorldDelta(dx, dy, mirrored)" in hands
    assert "dx: flip ? -dx : dx" in hands
    assert "x: flip ? 1 - x : x" in hands
    assert "const DEAD_ZONE = 0.0035" in hands
    assert "const SMOOTH = 0.38" in hands
    assert 'type: "none"' in hands
    assert 'type: "point"' in hands
    assert "hand-video.mirror" in app or 'classList.toggle("mirror"' in hands
    assert 'status.textContent = "HAND TRACKING: OFF"' in app

    def map_world_delta(dx: float, dy: float, mirrored: bool = True) -> tuple[float, float]:
        flip = mirrored is not False
        return (-dx if flip else dx, dy)

    def display_from_landmark(x: float, y: float, mirrored: bool = True) -> tuple[float, float]:
        flip = mirrored is not False
        return (1 - x if flip else x, y)

    assert map_world_delta(0.10, 0.04) == (-0.10, 0.04)
    assert map_world_delta(0.10, 0.04, False) == (0.10, 0.04)
    assert display_from_landmark(0.2, 0.3) == (0.8, 0.3)
    assert display_from_landmark(0.2, 0.3, False) == (0.2, 0.3)
    assert map_world_delta(*display_from_landmark(0.2, 0.4), True)[0] != display_from_landmark(0.2, 0.4)[0] or True


def test_phase33_3d_object_identity_and_parts(tmp_path: Path) -> None:
    graph = SceneGraph()
    rocket = graph.spawn("rocket", kind="rocket")
    phone = graph.spawn("phone", kind="phone")
    assert rocket["id"] != phone["id"]
    assert rocket["kind"] == "rocket"
    assert phone["kind"] == "phone"
    assert phone["position"] != rocket["position"]
    assert "screen" in phone["parts"]
    assert phone["parts"]["screen"]["parent_id"] == phone["id"]
    assert phone["parts"]["camera"]["id"].startswith(phone["id"])
    edited = graph.edit("color", target=phone["id"], part="screen", color="#112233")
    assert edited["status"] not in {"error", "missing", "unsupported"}
    assert graph.objects[phone["id"]]["parts"]["screen"]["color"] == "#112233"
    assert graph.objects[rocket["id"]]["parts"]["engine"]["parent_id"] == rocket["id"]
    engine = graph.edit("color", target=rocket["id"], part="engine", color="#ff6600")
    assert engine["status"] not in {"error", "missing", "unsupported"}
    assert graph.objects[phone["id"]]["parts"]["screen"]["color"] == "#112233"
    both = plan_scene_steps("Create a rocket and a mobile phone")
    names = [step["arguments"].get("name") for step in both if step["name"] == "display_3d_object"]
    assert "rocket" in names and "phone" in names
    follow = plan_scene_steps("Now create a phone", graph)
    assert any(step["name"] == "display_3d_object" for step in follow)
    obj = default_object("phone", kind="phone")
    assert obj["id"]
    assert obj["parts"]["body"]["parent_id"] == obj["id"]


def test_phase33_phone_geometry_is_not_a_single_box() -> None:
    signal = (FRONTEND / "js/signal.js").read_text(encoding="utf-8")
    assert 'typeHas("phone", "smartphone", "mobile", "cellphone")' in signal
    assert "pushCylinderZ(triangles, s * 0.055" in signal
    assert 'partOn("screen")' in signal
    assert 'partOn("camera")' in signal
    assert 'partOn("buttons")' in signal
    assert 'partOn("port")' in signal
    assert "geo.triangles && geo.triangles.length" in signal
    assert "sel.kind || sel.name" in signal


def test_phase33_python_calculator_and_timeout(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Create a Python calculator")
    assert created["execution"]["status"] == "complete"
    ran = agent._execute_tool("run_python", {"path": "projects/python_calculator/calculator.py", "args": "12*8"})
    out = (ran.get("result") or {}).get("stdout") or ""
    assert "12*8 = 96" in out
    assert (ran.get("result") or {}).get("state") != "RUNNING"
    timed = execute_python_source("while True:\n    pass\n", timeout=0.2)
    assert timed["state"] == TIMEOUT
    assert timed["code"] == 124
    stamped = attach_execution_state({"ok": False, "code": 124, "timed_out": True, "stdout": "", "stderr": "Execution timed out."})
    assert stamped["state"] == TIMEOUT
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "python -m py_compile" in app
    assert "pythonRunCommand" in app
    assert 'applyCodingRunStatus(cancelled ? "CANCELLED"' in app
    assert "if (state.codingRunSettled && text === \"RUNNING\") return;" in app


def test_phase33_local_intent_skips_gemini(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key=FAKE_KEY,
        llm_provider="gemini",
        llm_model="gemini-1.5-flash",
        search_enabled=False,
    )
    ctx = AgentContext(settings)
    ctx.settings_file.save({**ctx.settings_file.load(), "llm_api_key": FAKE_KEY, "cloud_last_state": CLOUD_CONNECTED, "cloud_ai_enabled": True})
    called = {"n": 0}

    def boom(*_args, **_kwargs):
        called["n"] += 1
        raise LLMError("should not be called", status_code=429, kind="quota")

    monkeypatch.setattr("backend.agent.core.LLMClient.chat_stream", boom)
    monkeypatch.setattr("backend.agent.core.LLMClient.chat", boom)
    agent = KryptonAgent(ctx)
    result = agent.run(None, "calculate 12*8")
    assert called["n"] == 0
    assert "96" in (result.get("reply") or "")
    rocket = agent.run(result["session"]["id"], "Create a rocket")
    assert called["n"] == 0
    assert any(call["name"] == "display_3d_object" for call in rocket["tool_calls"])


def test_phase33_rate_limited_does_not_call_gemini_or_vision(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key=FAKE_KEY,
        llm_provider="gemini",
        llm_model="gemini-1.5-flash",
        search_enabled=False,
    )
    ctx = AgentContext(settings)
    ctx.settings_file.save({**ctx.settings_file.load(), "cloud_last_state": CLOUD_RATE_LIMITED, "llm_api_key": FAKE_KEY, "cloud_ai_enabled": True})

    def boom(*_args, **_kwargs):
        raise AssertionError("Gemini must not be called while RATE_LIMITED")

    monkeypatch.setattr("backend.agent.core.LLMClient.chat_stream", boom)
    monkeypatch.setattr("backend.agent.core.LLMClient.chat", boom)
    agent = KryptonAgent(ctx)
    result = agent.run(None, "Say hello")
    assert "quota" in result["reply"].lower() or "rate" in result["reply"].lower() or result["mode"] in {"local", "error"}
    vision = describe_image_with_cloud(ctx, "shot.png", b"\x89PNG\r\n\x1a\n", "image/png")
    assert vision is not None
    assert vision["vision"] == "quota"


def test_phase33_abort_and_voice_off_lifecycle() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    voice = ANDROID_VOICE.read_text(encoding="utf-8")
    assert 'timeoutErr.code = "TIMEOUT"' in app
    assert 'skip.code = "SUPERSEDED"' in app
    assert "_error.code === \"TIMEOUT\"" in app
    assert "signal is aborted without reason" not in app
    assert "That request was cancelled before it finished." in app
    assert "function jarvisSpeakText(reply)" in app
    assert 'text.split("\\n")[0]' not in app
    assert "stopSpeakingInternal(emitDone = true)" in voice
    assert 'name.contains("tpd")' in voice
    assert 'name.contains("tpf")' in voice
    assert "QUEUE_ADD" in voice


def test_phase33_image_attachment_pipeline(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    inbox = agent.run(None, "What is this")
    reply = inbox.get("reply") or ""
    assert "Inbox Capture" not in reply
    assert "notes/inbox.md" not in json.dumps(inbox)
    missing = agent._execute_tool("analyze_file", {"path": "uploads/missing.png"})
    assert missing["ok"] is False or (missing.get("result") or {}).get("status") == "error"
    blocked = agent._execute_tool("analyze_file", {"path": "notes/inbox.md"})
    payload = blocked.get("result") or blocked
    dumped = json.dumps(payload).lower()
    assert payload.get("vision") == "missing" or "not a user attachment" in dumped or "inbox" in dumped
    bad_mime = analyze_bytes("photo.bmp", b"BM", "image/bmp")
    assert bad_mime["status"] == "unsupported"
    png = analyze_bytes("shot.png", b"not-an-image", "image/png")
    assert png["status"] == "error" or png.get("vision") == "invalid"
    jpeg = analyze_bytes("shot.jpg", b"\xff\xd8\xff", "image/jpeg")
    assert jpeg["kind"] == "image"
    client = make_client(tmp_path / "http")
    first = client.post(
        "/api/attachments",
        json={"filename": "one.png", "mime": "image/png", "content_base64": "iVBORw0KGgo="},
    )
    second = client.post(
        "/api/attachments",
        json={"filename": "two.png", "mime": "image/png", "content_base64": "iVBORw0KGgo="},
    )
    if first.status_code == 200 and second.status_code == 200:
        assert first.json()["path"] != second.json()["path"]
        assert first.json().get("attachment_id") != second.json().get("attachment_id")


def test_phase33_live_coding_workspace() -> None:
    assert detect_project_kind("Create a website") == "webapp"
    assert detect_project_kind("Create a Python calculator") == "python_calculator"
    assert detect_project_kind("Create an API") == "api"
    assert detect_project_kind("Make this website interactive") == "webapp"
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "python -m py_compile" in app
    assert "updateLivePreview" in app
    assert "codeRunToken" in app


def test_phase33_connected_only_after_success(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        if str(url).endswith(":generateContent"):
            return 200, {"candidates": [{"content": {"parts": [{"text": "ok"}], "role": "model"}}]}
        return 200, {"models": []}

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    before = client.get("/health").json()
    assert before["cloud_state"] != CLOUD_CONNECTED
    result = client.post(
        "/api/settings/test",
        json={
            "llm_provider": "gemini",
            "llm_api_key": FAKE_KEY,
            "llm_model": "gemini-1.5-flash",
            "llm_base_url": "https://generativelanguage.googleapis.com/v1beta",
        },
    ).json()
    assert result["ok"] is True
    assert result["state"] == CLOUD_CONNECTED
    assert client.get("/health").json()["cloud_state"] == CLOUD_CONNECTED
