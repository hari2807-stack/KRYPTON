from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.intent import CALCULATOR, CODING, NEWS, PYTHON, SCENE_3D, WEB, is_local_fast_intent, route_intent
from backend.agent.preview import (
    html_button_preview_fixture,
    html_preview_path,
    inline_preview_document,
    preview_script_is_inlined,
    simulate_preview_button_click,
)
from backend.agent.projects import (
    detect_project_kind,
    scaffold_project,
    simulate_calculator_keys,
)
from backend.agent.scene import default_object, plan_scene_steps
from backend.config import Settings
from backend.main import create_app
from backend.news import article_identity, fetch_research, normalize_news_title
from tests.test_phase31 import SAMPLE_ATOM, SAMPLE_RSS

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
ANDROID = ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt"


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


def make_agent(tmp_path: Path, **kwargs) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False, **kwargs)
    return KryptonAgent(AgentContext(settings))


def test_phase34_version_is_consistent(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "34.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "versionCode = 34" in gradle
    assert 'versionName = "34.0.0"' in gradle
    assert "VERSION 34.0.0" in html
    assert "v=34.0.0" in html
    assert "krypton-34.0.0-debug.apk" in workflow
    assert 'applicationId = "com.krypton.jarvis"' in gradle
    assert "VERSION 33.0.0" not in html
    assert "krypton-33.0.0-debug.apk" not in workflow


def test_phase34_send_box_never_restores_draft() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "function submitMessage(" in app
    assert "function clearDrafts(" in app
    assert "state.draftMessage" in app
    assert "els.prompt.value = message" not in app
    assert "clearDrafts();" in app
    assert "state.submitLock" in app
    assert "await submitMessage();" in app
    assert "await sendMessage(els.prompt.value)" not in app


def test_phase34_ui_phase_is_exclusive() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    assert 'id="state-rate-limited"' in html
    assert "function canonicalUiPhase(" in app
    assert 'setAvatarState("rate_limited")' in app
    assert "#state-rate-limited.active" in css
    assert "Gemini is rate limited. I stopped retrying" in app


def test_phase34_intent_router_local_fast() -> None:
    assert route_intent("calculate 12*8") == CALCULATOR
    assert route_intent("Create a Python calculator") == PYTHON
    assert route_intent("Create a website") == WEB
    assert route_intent("Create a portfolio website") == WEB
    assert route_intent("Create a React TypeScript project") == WEB
    assert route_intent("what is today's latest news") == NEWS
    assert route_intent("create a train hologram") == SCENE_3D
    assert route_intent("Create a headphone") == SCENE_3D
    assert route_intent("Create a calculator") == CODING
    assert is_local_fast_intent("Create a headphone") is True
    assert is_local_fast_intent("Say hello") is False


def test_phase34_html_preview_inlines_script_and_button_clicks() -> None:
    html, css, js = html_button_preview_fixture()
    doc = inline_preview_document(html, css, js)
    assert 'src="app.js"' not in doc
    assert 'href="styles.css"' not in doc
    assert preview_script_is_inlined(doc)
    assert simulate_preview_button_click(doc) == "clicked"
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "function inlinePreviewDocument(" in app
    assert "function projectDirFor(" in app
    files = [
        {"kind": "file", "path": "projects/python_calculator/calculator.py"},
        {"kind": "file", "path": "projects/calculator/index.html"},
    ]
    assert html_preview_path(files, "projects/python_calculator/calculator.py") is None
    assert html_preview_path(files, "projects/calculator/app.js") == "projects/calculator/index.html"


def test_phase34_visual_calculator_operations() -> None:
    files = scaffold_project("calculator")["files"]
    js = files["projects/calculator/app.js"]
    html = files["projects/calculator/index.html"]
    assert 'data-op="pow"' in html
    assert "Cannot divide by zero" in js
    assert simulate_calculator_keys(["1", "2", "mul", "8", "eq"]) == "96"
    assert simulate_calculator_keys(["1", "0", "add", "5", "eq"]) == "15"
    assert simulate_calculator_keys(["2", "0", "div", "4", "eq"]) == "5"
    assert simulate_calculator_keys(["2", "pow", "3", "eq"]) == "8"
    assert simulate_calculator_keys(["1", "0", "mod", "3", "eq"]) == "1"
    assert simulate_calculator_keys(["1", "dot", "5", "add", "2", "dot", "5", "eq"]) == "4"
    assert simulate_calculator_keys(["1", "0", "div", "0", "eq"]) == "Error"
    preview = inline_preview_document(html, files["projects/calculator/styles.css"], js)
    assert preview_script_is_inlined(preview)
    assert 'src="app.js"' not in preview
    assert 'href="styles.css"' not in preview


def test_phase34_python_calculator_execution(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    created = agent.run(None, "Create a Python calculator")
    assert any(call["name"] == "scaffold_project" for call in created["tool_calls"])
    ran = agent._execute_tool("run_python", {"path": "projects/python_calculator/calculator.py", "args": "12*8"})
    out = ((ran.get("result") or {}).get("stdout") or "") + ((ran.get("result") or {}).get("output") or "")
    assert "12*8 = 96" in out
    mod = agent._execute_tool("run_python", {"path": "projects/python_calculator/calculator.py", "args": "10%3"})
    mod_out = ((mod.get("result") or {}).get("stdout") or "") + ((mod.get("result") or {}).get("output") or "")
    assert "10%3 = 1" in mod_out


def test_phase34_multi_language_project_routing() -> None:
    assert detect_project_kind("Create a Python calculator") == "python_calculator"
    assert detect_project_kind("Create a website") == "webapp"
    assert detect_project_kind("Create a React TypeScript project") == "typescript"
    assert detect_project_kind("Create a SQL query") == "sql"
    assert detect_project_kind("Write a bash script") == "shell"
    assert detect_project_kind("Create a JSON config") == "json"
    ts = scaffold_project("typescript")
    assert "projects/typescript_app/app.ts" in ts["files"]
    assert "projects/typescript_app/app.js" in ts["files"]
    sql = scaffold_project("sql")
    assert "unsupported" in sql["files"]["projects/sql_query/README.md"].lower() or "does not" in sql["files"]["projects/sql_query/README.md"].lower()


def test_phase34_news_dedup_fresh_refresh_and_failure(monkeypatch, tmp_path: Path) -> None:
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
    dup_url = {"title": "AI safety framework announced", "url": "https://www.bbc.com/news/technology-krypton-1?utm_source=x", "source": "BBC News"}
    same_title = {"title": "AI safety  framework announced!", "url": "https://www.bbc.com/news/other", "source": "BBC News"}
    assert article_identity(dup_url) == article_identity({"title": "x", "url": "https://bbc.com/news/technology-krypton-1", "source": "BBC"})
    assert normalize_news_title(same_title["title"]) == normalize_news_title("AI safety framework announced")
    first = fetch_research("artificial intelligence", timeout=1.0)
    assert first["status"] == "ok"
    keys = [article_identity(item) for item in first["items"]]
    again = fetch_research("artificial intelligence", timeout=1.0, exclude_seen=keys)
    assert again["status"] == "no_new"
    assert again["items"] == []
    empty = fetch_research("zzzz-no-such-topic-krypton", timeout=1.0)
    assert empty["status"] == "empty"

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
    failed = fetch_research("top stories", timeout=1.0)
    assert failed["status"] == "unavailable"
    assert failed["items"] == []

    monkeypatch.setattr("backend.news.httpx.Client", FakeClient)
    client = make_client(tmp_path)
    page = client.get("/api/news", params={"q": "artificial intelligence"}).json()
    assert page["status"] == "ok"
    assert page["items"]
    refresh = client.get("/api/news", params={"q": "artificial intelligence", "refresh": True}).json()
    assert refresh["status"] == "no_new"
    assert refresh["items"] == []


def test_phase34_3d_unique_ids_and_headphone_parts(tmp_path: Path) -> None:
    steps = plan_scene_steps("Create a headphone")
    assert steps
    assert steps[0]["arguments"].get("kind") == "headphone" or steps[0]["arguments"].get("name") in {"headphone", "headphones"}
    one = default_object("headphone", kind="headphone")
    two = default_object("headphone", kind="headphone")
    assert one["id"] != two["id"]
    for part in ("band", "left_cup", "right_cup", "cushions", "hinge"):
        assert part in one["parts"]
        assert one["parts"][part]["id"] != two["parts"][part]["id"]
    agent = make_agent(tmp_path)
    result = agent.run(None, "Create a headphone")
    assert any(call["name"] == "display_3d_object" for call in result["tool_calls"])
    digest = agent.ctx.scene.digest()
    assert digest["selected_kind"] == "headphone"
    signal = (FRONTEND / "js/signal.js").read_text(encoding="utf-8")
    assert 'typeHas("headphone"' in signal


def test_phase34_hand_mapping_and_deadzone() -> None:
    hands = (FRONTEND / "js/hands.js").read_text(encoding="utf-8")
    assert "function mapWorldDelta(dx, dy, mirrored)" in hands
    assert "dx: flip ? -dx : dx" in hands
    dead = hands.split("Math.hypot(rawDx, rawDy) < DEAD_ZONE)")[1].split("smoothDx")[0]
    assert "lastPinch" not in dead
    assert "config:" in hands
    assert "deadZone: DEAD_ZONE" in hands
    signal = (FRONTEND / "js/signal.js").read_text(encoding="utf-8")
    assert "obj.position[1] -= dy" in signal


def test_phase34_tts_and_voice_off() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "function pickMaleVoice(utterance, text)" in app
    assert 'NativeVoice.setLanguage(hindi ? "hi-IN" : "en-US")' in app
    assert "VoiceProvider.stopSpeaking()" in app
    assert "function jarvisSpeakText(reply)" in app


def test_phase34_abort_timeout_and_webview() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    android = ANDROID.read_text(encoding="utf-8")
    assert 'timeoutErr.code = "TIMEOUT"' in app
    assert 'skip.code = "SUPERSEDED"' in app
    assert "javaScriptEnabled = true" in android
    assert "allowFileAccess = false" in android
    assert "allowFileAccessFromFileURLs = false" in android
    assert "KryptonApiClient" in app


def test_phase34_image_attachment_still_unique(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    first = client.post(
        "/api/attachments",
        json={"filename": "one.png", "mime": "image/png", "content_base64": "iVBORw0KGgo="},
    )
    second = client.post(
        "/api/attachments",
        json={"filename": "two.png", "mime": "image/png", "content_base64": "iVBORw0KGgo="},
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["path"] != second.json()["path"]
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "payload.attachment_path = state.attachment.path" in app
    assert "payload.attachment_id" in app
