from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent.api_config import (
    CLOUD_AUTH_ERROR,
    CLOUD_CONNECTED,
    CLOUD_MODEL_ERROR,
    CLOUD_NETWORK_ERROR,
    CLOUD_NOT_CONFIGURED,
    CLOUD_RATE_LIMITED,
    INVALID_BASE_URL,
    sanitize_llm_base_url,
    validate_llm_base_url,
)
from backend.agent.events import redact
from backend.agent.gemini import (
    DEFAULT_GEMINI_BASE,
    GeminiProvider,
    generate_content_url,
    openai_messages_to_gemini,
)
from backend.agent.intel import describe_image_with_cloud
from backend.agent.providers import infer_llm_error_kind, raise_for_llm_response
from backend.agent import AgentContext, KryptonAgent
from backend.config import Settings
from backend.main import create_app
from tests.test_phase27 import FakeGeminiClient, FakeResponse
from tests.test_phase28 import StreamingErrorResponse

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
CURL_BASE = (
    'curl "https://generativelanguage.googleapis.com/v1beta/models/'
    "gemini-flash-latest:generateContent\" \\\n -H 'Content-Type: application/json' "
    "-H 'x-goog-api-key: AIzaSyFakeGeminiTestKey0000001' "
    "-d '{\"contents\":[{\"parts\":[{\"text\":\"hello\"}]}]}'"
)
FAKE_KEY = "AIzaSyFakeGeminiTestKey0000001"


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


def test_phase30_clean_gemini_base_url() -> None:
    cleaned, error = validate_llm_base_url("https://generativelanguage.googleapis.com/v1beta")
    assert error is None
    assert cleaned == "https://generativelanguage.googleapis.com/v1beta"


def test_phase30_malformed_curl_is_extracted_or_rejected() -> None:
    cleaned = sanitize_llm_base_url(CURL_BASE)
    assert cleaned == "https://generativelanguage.googleapis.com/v1beta"
    assert "curl" not in cleaned
    assert "-H" not in cleaned
    assert "generateContent" not in cleaned
    assert "AIza" not in cleaned
    assert "key=" not in cleaned
    rejected, error = validate_llm_base_url("not a url at all; curl -H 'Content-Type: application/json'")
    assert rejected == ""
    assert error == INVALID_BASE_URL


def test_phase30_malformed_schemes_are_rejected() -> None:
    for raw in (
        "javascript:alert(1)",
        "data:text/html,hi",
        "file:///etc/passwd",
        "http://generativelanguage.googleapis.com/v1beta/models/x:generateContent -H foo",
    ):
        cleaned, error = validate_llm_base_url(raw)
        if "generativelanguage.googleapis.com" in raw:
            assert error is None
            assert cleaned.startswith("https://generativelanguage.googleapis.com")
            assert "curl" not in cleaned
            assert "-H" not in cleaned
        else:
            assert cleaned == ""
            assert error == INVALID_BASE_URL


def test_phase30_model_url_never_uses_curl_or_openai_shim() -> None:
    url = generate_content_url(CURL_BASE, "gemini-3.5-flash")
    assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent"
    assert url.count("/v1beta") == 1
    assert "/openai" not in url
    assert "curl" not in url


def test_phase30_put_rejects_invalid_url_and_never_stores_curl(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    bad = client.put("/api/settings", json={"llm_provider": "gemini", "llm_base_url": "javascript:alert(1)"})
    assert bad.status_code == 400
    assert INVALID_BASE_URL in bad.json()["detail"]
    saved = client.put(
        "/api/settings",
        json={"llm_provider": "gemini", "llm_model": "gemini-3.5-flash", "llm_base_url": CURL_BASE},
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["llm_base_url"] == DEFAULT_GEMINI_BASE
    assert "curl" not in body["llm_base_url"]
    disk = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert disk["llm_base_url"] == DEFAULT_GEMINI_BASE
    assert "curl" not in disk["llm_base_url"]


def test_phase30_key_presence_is_not_connected(tmp_path: Path) -> None:
    client = make_client(
        tmp_path,
        llm_api_key="present-but-untested",
        llm_provider="gemini",
        llm_base_url=DEFAULT_GEMINI_BASE,
        llm_model="gemini-3.5-flash",
    )
    health = client.get("/health").json()
    assert health["llm_configured"] is True
    assert health["cloud_state"] != CLOUD_CONNECTED
    assert health["cloud_state"] == CLOUD_NOT_CONFIGURED
    settings = client.get("/api/settings").json()
    assert settings["cloud_state"] != CLOUD_CONNECTED


def test_phase30_valid_auth_sets_connected_only_after_real_request(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        if "streamGenerateContent" in url:
            return 200, ['data: {"candidates":[{"content":{"parts":[{"text":"pong"}]}}]}']
        if str(url).endswith(":generateContent"):
            assert headers["x-goog-api-key"] == FAKE_KEY
            assert "/models/gemini-3.5-flash:generateContent" in url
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
    assert "CLOUD AI CONNECTED" in result["message"]
    health = client.get("/health").json()
    assert health["cloud_state"] == CLOUD_CONNECTED
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["cloud_last_state"] == CLOUD_CONNECTED
    assert saved["llm_api_key"] == FAKE_KEY


def test_phase30_http_429_is_rate_limited_and_keeps_key(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        return 429, {
            "error": {
                "code": 429,
                "message": (
                    "You exceeded your current quota, please check your plan and billing details. "
                    "Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
                    "limit: 20, model: gemini-3.5-flash"
                ),
                "status": "RESOURCE_EXHAUSTED",
            }
        }

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    failed = client.post(
        "/api/settings/test",
        json={
            "llm_provider": "gemini",
            "llm_api_key": FAKE_KEY,
            "llm_model": "gemini-3.5-flash",
            "llm_base_url": CURL_BASE,
        },
    ).json()
    assert failed["ok"] is False
    assert failed["kind"] == "quota"
    assert failed["state"] == CLOUD_RATE_LIMITED
    assert "quota/rate limit" in failed["message"].lower()
    assert "API is not working" not in failed["message"]
    assert "create a new API key" not in failed["message"].lower()
    assert "generate_content_free_tier_requests" not in failed["message"]
    assert "curl" not in (failed.get("base_url") or "")
    settings = client.get("/api/settings").json()
    assert settings["llm_api_key_set"] is True
    assert settings["llm_configured"] is True
    assert settings["cloud_state"] == CLOUD_RATE_LIMITED
    assert settings["llm_base_url"] == DEFAULT_GEMINI_BASE
    disk = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert disk["llm_api_key"] == FAKE_KEY
    assert disk["cloud_ai_enabled"] is True
    assert disk["cloud_last_state"] == CLOUD_RATE_LIMITED
    health = client.get("/health").json()
    assert health["cloud_state"] == CLOUD_RATE_LIMITED
    assert health["cloud_state"] != CLOUD_CONNECTED


def test_phase30_http_403_is_auth_error(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        return 403, {"error": {"code": 403, "message": "API key not valid", "status": "PERMISSION_DENIED"}}

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    failed = client.post(
        "/api/settings/test",
        json={
            "llm_provider": "gemini",
            "llm_api_key": "bad-key",
            "llm_model": "gemini-3.5-flash",
            "llm_base_url": DEFAULT_GEMINI_BASE,
        },
    ).json()
    assert failed["kind"] == "auth"
    assert failed["state"] == CLOUD_AUTH_ERROR
    assert "Authentication" in failed["message"]
    settings = client.get("/api/settings").json()
    assert settings["llm_api_key_set"] is True
    assert settings["cloud_state"] == CLOUD_AUTH_ERROR


def test_phase30_http_404_is_model_error(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        return 404, {"error": {"code": 404, "message": "models/gemini-missing is not found", "status": "NOT_FOUND"}}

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
    assert failed["kind"] == "not_found"
    assert failed["state"] == CLOUD_MODEL_ERROR
    settings = client.get("/api/settings").json()
    assert settings["llm_api_key_set"] is True
    assert settings["llm_configured"] is True


def test_phase30_network_failure(tmp_path: Path, monkeypatch) -> None:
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
    assert "Network error" in failed["message"]
    settings = client.get("/api/settings").json()
    assert settings["llm_api_key_set"] is True


def test_phase30_successful_gemini_chat_is_not_local_fake(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key=FAKE_KEY,
        llm_provider="gemini",
        llm_base_url=DEFAULT_GEMINI_BASE,
        llm_model="gemini-3.5-flash",
        search_enabled=False,
    )
    agent = KryptonAgent(AgentContext(settings))

    def handler(method, url, headers, payload):
        if "streamGenerateContent" in url:
            raise httpx.ConnectError("no stream")
        assert str(url).endswith("/models/gemini-3.5-flash:generateContent")
        user_parts = [part.get("text", "") for msg in payload["contents"] for part in msg.get("parts", [])]
        assert any("KRYPTON CLOUD TEST PASSED" in text for text in user_parts)
        return 200, {
            "candidates": [{"content": {"parts": [{"text": "KRYPTON CLOUD TEST PASSED"}], "role": "model"}}]
        }

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    result = agent.run(None, "Reply with exactly: KRYPTON CLOUD TEST PASSED")
    assert result["mode"] == "llm"
    assert result["reply"].strip() == "KRYPTON CLOUD TEST PASSED"


def test_phase30_streaming_response_is_consumed_before_json() -> None:
    response = StreamingErrorResponse(429, {"error": {"message": "quota"}})
    try:
        raise_for_llm_response(response, provider="Gemini")
    except Exception as exc:
        assert getattr(exc, "kind", "") == "quota"
        assert response.is_stream_consumed is True
    else:
        raise AssertionError("expected LLMError")


def test_phase30_vision_request_contains_image_bytes() -> None:
    system, contents = openai_messages_to_gemini(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "describe this"},
                    {"inlineData": {"mimeType": "image/png", "data": "aGVsbG8="}},
                ],
            }
        ]
    )
    parts = contents[0]["parts"]
    inline = [part["inlineData"] for part in parts if "inlineData" in part]
    assert inline
    assert inline[0]["data"] == "aGVsbG8="
    assert inline[0]["mimeType"] == "image/png"
    assert any(part.get("text") == "describe this" for part in parts)


def test_phase30_vision_unsupported_is_reported(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        llm_api_key=FAKE_KEY,
        llm_provider="gemini",
        llm_base_url=DEFAULT_GEMINI_BASE,
        llm_model="gemini-3.5-flash",
        search_enabled=False,
    )
    ctx = AgentContext(settings)

    def boom(*args, **kwargs):
        raise RuntimeError("Inline data is not supported for this model")

    monkeypatch.setattr("backend.agent.llm.LLMClient.chat", boom)
    result = describe_image_with_cloud(ctx, "photo.png", b"\x89PNG", "image/png")
    assert result is not None
    assert result["vision"] == "unsupported"
    assert "does not support image understanding" in result["summary"]


def test_phase30_api_key_never_appears_in_redacted_logs() -> None:
    blob = redact(
        {
            "llm_api_key": FAKE_KEY,
            "message": f"Gemini HTTP 403 using {FAKE_KEY}",
            "url": f"{DEFAULT_GEMINI_BASE}/models/x:generateContent?key={FAKE_KEY}",
        }
    )
    dumped = json.dumps(blob)
    assert FAKE_KEY not in dumped
    assert "AIzaSyFakeGeminiTestKey0000001" not in dumped
    assert blob["llm_api_key"] == "[redacted]"


def test_phase30_frontend_rewrites_curl_and_classifies_quota() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "Invalid Base URL. Enter only the Gemini API base URL." in app
    assert "sanitizePastedUrl" in app
    assert "changeApiKey" in app
    assert "RATE LIMITED" in app
    assert "Change API" in html
    assert "gemini-flash-latest" in html
    assert "llm_configured ? \"CONNECTED\"" not in app
    assert "health.llm_configured ? \"CONNECTED\"" not in app


def test_phase30_error_kind_mapping() -> None:
    assert infer_llm_error_kind("quota", 429) == ("quota", False)
    assert infer_llm_error_kind("forbidden", 403) == ("auth", False)
    assert infer_llm_error_kind("not found", 404) == ("not_found", True)
    assert infer_llm_error_kind("offline timeout", None)[0] == "network"
    assert infer_llm_error_kind("boom", 503) == ("server", True)
