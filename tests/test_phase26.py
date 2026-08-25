from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase26_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "31.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = 31" in gradle
    assert 'versionName = "31.0.0"' in gradle


def test_phase26_api_onboarding_ui_is_in_the_apk_html() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    android = (ROOT / "android/app/src/main/python/krypton_android.py").read_text(encoding="utf-8")
    assert 'id="api-setup"' in html
    assert 'id="api-setup-form"' in html
    assert 'name="llm_api_key"' in html
    assert "Paste API Key" in html
    assert "Save &amp; Activate" in html
    assert "Use Local Mode" in html
    assert 'id="cloud-banner"' in html
    assert "Cloud AI is not configured" in html
    assert 'id="settings-form"' in html
    assert 'id="settings-key"' in html
    assert "maybeShowApiSetup" in app
    assert "testAndActivate" in app
    assert "API_PRESETS" in app
    assert "gemini-3.5-flash" in app
    assert 'provider: "gemini"' in app
    assert "generativelanguage.googleapis.com/v1beta/openai" not in app
    assert "api-setup-card" in css
    assert "cloud-banner" in css
    assert 'llm_provider="auto"' in android
    assert "local-reasoner" not in android.split("Settings(")[1].split(")")[0]


def test_phase26_test_connection_without_key_asks_for_api(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    probed = client.post("/api/settings/test", json={}).json()
    assert probed["ok"] is False
    assert "Enter your provider, API key and model" in probed["message"]
    skipped = client.post("/api/settings/test", json={"skip": "local"}).json()
    assert skipped["ok"] is True
    assert skipped["mode"] == "local"
    settings = client.get("/api/settings").json()
    assert settings["llm_configured"] is False
    assert settings["llm_provider"] == "local-reasoner"


def test_phase26_invalid_api_is_disabled(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)
    from backend.agent import llm as llm_mod

    def boom(*_args, **_kwargs):
        from backend.agent.llm import LLMError

        raise LLMError("401 unauthorized")

    monkeypatch.setattr(llm_mod.LLMClient, "chat", boom)
    failed = client.post(
        "/api/settings/test",
        json={
            "llm_provider": "openai-compatible",
            "llm_api_key": "sk-test-not-real",
            "llm_model": "gpt-4o-mini",
            "llm_base_url": "https://api.openai.com/v1",
        },
    ).json()
    assert failed["ok"] is False
    assert failed["state"] == "AUTH_ERROR"
    assert "Authentication" in failed["message"] or "rejected" in failed["message"].lower()
    assert "API is not working. Please provide another API." != failed["message"]
    settings = client.get("/api/settings").json()
    assert settings["llm_configured"] is False
    assert settings["cloud_ai_enabled"] is False
