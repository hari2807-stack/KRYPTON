from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.api_config import CLOUD_RATE_LIMITED
from backend.agent.gemini import canonicalize_gemini_model
from backend.agent.llm import LLMError
from backend.agent.scene import SceneGraph
from backend.config import Settings
from backend.main import create_app
from backend.news import TRUSTED_FEEDS, _items_from_rss, fetch_research, is_trusted_news_url

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
FAKE_KEY = "AIzaSyFakeGeminiTestKey0000001"

SAMPLE_RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<title>BBC News</title>
<item>
<title>AI safety framework announced</title>
<link>https://www.bbc.com/news/technology-krypton-1</link>
<pubDate>Tue, 25 Aug 2026 10:00:00 GMT</pubDate>
<description>Official briefing on artificial intelligence rules.</description>
</item>
<item>
<title>Sports scores overnight</title>
<link>https://www.bbc.com/sport/krypton-2</link>
<pubDate>Tue, 25 Aug 2026 09:00:00 GMT</pubDate>
<description>Match report from the weekend.</description>
</item>
</channel></rss>
"""

SAMPLE_ATOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>GOV.UK</title>
  <entry>
    <title>Cabinet Office announcement</title>
    <link href="https://www.gov.uk/government/news/krypton-3"/>
    <updated>2026-08-25T08:00:00Z</updated>
    <summary>Official public authority update.</summary>
  </entry>
</feed>
"""


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


def test_phase31_version_is_consistent(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "32.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "versionCode = 32" in gradle
    assert 'versionName = "32.0.0"' in gradle
    assert "VERSION 32.0.0" in html
    assert "v=32.0.0" in html
    assert "krypton-32.0.0-debug.apk" in workflow
    assert 'applicationId = "com.krypton.jarvis"' in gradle


def test_phase31_news_has_no_hacker_news() -> None:
    news = (ROOT / "backend/news.py").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "hn.algolia" not in news
    assert "Hacker News" not in news
    assert "front_page" not in news
    assert "Hacker News" not in app
    publishers = {name for name, _url, _cat in TRUSTED_FEEDS}
    assert "BBC News" in publishers
    assert "NASA" in publishers
    assert "UK Government" in publishers
    assert "Reuters" in publishers
    assert "Hacker News" not in publishers


def test_phase31_trusted_url_allowlist() -> None:
    assert is_trusted_news_url("https://www.bbc.com/news/technology-1")
    assert is_trusted_news_url("https://www.nasa.gov/news/x")
    assert is_trusted_news_url("https://www.gov.uk/government/news/x")
    assert is_trusted_news_url("https://www.reuters.com/world/x")
    assert not is_trusted_news_url("https://news.ycombinator.com/item?id=1")
    assert not is_trusted_news_url("https://example.com/blog")


def test_phase31_parses_official_rss_and_atom() -> None:
    rss_items = _items_from_rss(SAMPLE_RSS, "BBC News", "technology")
    assert rss_items[0]["title"] == "AI safety framework announced"
    assert rss_items[0]["source"] == "BBC News"
    assert rss_items[0]["url"].startswith("https://www.bbc.com/")
    assert rss_items[0]["snippet"]
    atom_items = _items_from_rss(SAMPLE_ATOM, "UK Government", "official")
    assert atom_items[0]["title"] == "Cabinet Office announcement"
    assert "gov.uk" in atom_items[0]["url"]


def test_phase31_fetch_research_uses_trusted_feeds(monkeypatch) -> None:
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
    payload = fetch_research("artificial intelligence", timeout=1.0)
    assert payload["source_kind"] == "trusted-rss"
    assert payload["status"] == "ok"
    assert payload["items"]
    assert all("Hacker News" not in (item.get("source") or "") for item in payload["items"])
    assert any("AI safety" in item["title"] for item in payload["items"])
    assert any(item.get("source") for item in payload["items"])
    assert any(item.get("url") for item in payload["items"])


def test_phase31_chat_429_is_quota_not_connected(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key=FAKE_KEY,
        llm_provider="gemini",
        llm_model="gemini-1.5-flash",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta",
        search_enabled=False,
    )
    ctx = AgentContext(settings)
    ctx.settings_file.save(
        {
            **ctx.settings_file.load(),
            "llm_api_key": FAKE_KEY,
            "cloud_last_state": "CONNECTED",
            "cloud_ai_enabled": True,
        }
    )

    def fail(*_args, **_kwargs):
        raise LLMError(
            "Gemini HTTP 429: You exceeded your current quota, please check your plan and billing details. "
            "Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
            "limit: 20, model: gemini-1.5-flash",
            status_code=429,
            kind="quota",
        )

    monkeypatch.setattr("backend.agent.core.LLMClient.chat_stream", fail)
    agent = KryptonAgent(ctx)
    result = agent.run(None, "Say hello")
    reply = result["reply"]
    assert "LLM unavailable" not in reply
    assert "generate_content_free_tier_requests" not in reply
    assert "quota" in reply.lower() or "rate limit" in reply.lower()
    saved = ctx.settings_file.load()
    assert saved["cloud_last_state"] == CLOUD_RATE_LIMITED
    assert saved.get("llm_api_key") == FAKE_KEY
    assert saved.get("cloud_ai_enabled") is not False
    client = TestClient(create_app(settings))
    health = client.get("/health").json()
    assert health["cloud_state"] == CLOUD_RATE_LIMITED
    assert health["cloud_state"] != "CONNECTED"
    assert health["model"] == "gemini-3.5-flash"


def test_phase31_health_canonicalizes_obsolete_gemini(tmp_path: Path) -> None:
    assert canonicalize_gemini_model("gemini-1.5-flash") == "gemini-3.5-flash"
    client = make_client(
        tmp_path,
        llm_api_key=FAKE_KEY,
        llm_provider="gemini",
        llm_model="gemini-1.5-flash",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta",
    )
    health = client.get("/health").json()
    assert health["model"] == "gemini-3.5-flash"
    assert health["cloud_state"] != "CONNECTED"
    config = client.get("/api/config").json()
    assert config["model"] == "gemini-3.5-flash"


def test_phase31_coding_studio_is_ide_layout() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "code-workspace" in app
    assert "code-toolbar" in app
    assert "Explorer" in app
    assert "line-gutter" in app
    assert 'id="editor"' in app
    assert "Ask KRYPTON" in app
    assert "code-actions button" in css
    assert "height: 32px" in css
    assert "align-items: stretch" not in css.split(".code-actions")[1][:400]
    assert "grid-template-columns: 200px" in css or "grid-template-columns: 220px" in css
    assert 'id="view-code"' in html


def test_phase31_coding_can_write_and_run_python(tmp_path: Path) -> None:
    agent = KryptonAgent(AgentContext(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)))
    created = agent.run(None, "Create a Python calculator in calculator.py")
    assert created["execution"]["status"] == "complete"
    written = list((agent.ctx.workspace.root).rglob("*.py"))
    assert written, created["reply"]
    source = "\n".join(path.read_text(encoding="utf-8") for path in written)
    assert "def " in source or "print" in source or "+" in source
    ran = agent.run(created["session"]["id"], "run the python calculator")
    assert ran["execution"]["status"] == "complete"
    assert any(call["name"] == "run_python" for call in ran["tool_calls"])
    run_call = next(call for call in ran["tool_calls"] if call["name"] == "run_python")
    assert "invent" not in json.dumps(run_call["result"]).lower()
    assert "code" in run_call["result"] or "stdout" in run_call["result"] or "stderr" in run_call["result"]


def test_phase31_3d_models_and_hand_transform_wiring() -> None:
    signal = (FRONTEND / "js/signal.js").read_text(encoding="utf-8")
    hands = (FRONTEND / "js/hands.js").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "const s = 1.08 * scale" in signal
    assert "pushCylinderX" in signal
    assert 'typeHas("drone"' in signal
    assert "setHandLock" in signal
    assert "getSelectedPose" in signal
    assert "fitCameraToScene" in signal
    assert "(gap - lastTwoHand)" in hands
    assert 'type: "pinch-drag"' in hands
    assert 'type: "scale"' in hands
    assert 'type: "rotate"' in hands
    assert 'op: "transform"' in app
    assert "HAND TRACKING: ON" in app
    assert "GESTURE:" in app
    assert 'id="state-listening"' in html
    assert 'id="state-ready"' in html
    assert 'id="state-working"' in html
    assert 'id="state-speaking"' in html
    assert 'id="state-error"' in html
    assert 'id="state-detail"' in html
    assert 'src="/assets/logo.svg"' in html


def test_phase31_scene_transform_persists() -> None:
    graph = SceneGraph()
    spawned = graph.spawn("train", kind="train")
    oid = spawned.get("id") or graph.digest()["selected_id"]
    edited = graph.edit("transform", target=oid, position=[0.4, 0.1, -0.2], rotation=[0, 25, 0], scale=[1.3, 1.3, 1.3])
    assert edited["status"] == "edited"
    obj = graph.snapshot()["selected"]
    assert obj["position"] == [0.4, 0.1, -0.2]
    assert obj["rotation"][1] == 25
    assert obj["scale"][0] == 1.3


def test_phase31_natural_language_routes_to_real_tools(tmp_path: Path) -> None:
    agent = KryptonAgent(AgentContext(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)))
    rocket = agent.run(None, "Rocket ka hologram banao")
    assert any(call["name"] == "display_3d_object" for call in rocket["tool_calls"])
    assert agent.ctx.scene.digest()["selected_kind"] in {"rocket", "model"}
    news = agent.run(rocket["session"]["id"], "Latest AI news batao")
    assert any(call["name"] == "get_news" for call in news["tool_calls"])
    drone = agent.run(news["session"]["id"], "Create a drone")
    assert any(call["name"] == "display_3d_object" for call in drone["tool_calls"])
    assert agent.ctx.scene.digest()["selected_kind"] == "drone"


def test_phase31_no_hardcoded_api_key() -> None:
    scanned = []
    for path in [
        ROOT / "backend/agent/gemini.py",
        ROOT / "backend/agent/api_config.py",
        ROOT / "frontend/app.js",
        ROOT / "frontend/index.html",
        ROOT / "android/app/src/main/java/com/krypton/jarvis/MainActivity.kt",
    ]:
        text = path.read_text(encoding="utf-8")
        scanned.append(text)
        assert "AIzaSy" not in text
    blob = "\n".join(scanned)
    assert "Paste API Key" in (FRONTEND / "index.html").read_text(encoding="utf-8") or "llm_api_key" in blob
