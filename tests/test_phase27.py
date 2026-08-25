from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.gemini import (
    DEFAULT_GEMINI_BASE,
    DEFAULT_GEMINI_MODEL,
    GeminiProvider,
    canonicalize_gemini_model,
    generate_content_url,
    is_obsolete_gemini_model,
    normalize_gemini_base,
    openai_messages_to_gemini,
    openai_tools_to_gemini,
)
from backend.agent.llm import LLMClient
from backend.agent.providers import build_provider
from backend.config import Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
RETIRED_FLASH = "gemini-" + "2.0" + "-flash"


def make_client(tmp_path: Path, **kwargs) -> TestClient:
    settings = Settings(data_dir=tmp_path, search_enabled=False, **kwargs)
    return TestClient(create_app(settings))


def gemini_settings(tmp_path: Path, **kwargs) -> Settings:
    values = {
        "data_dir": tmp_path,
        "llm_api_key": "test-gemini-key",
        "llm_provider": "gemini",
        "llm_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "llm_model": RETIRED_FLASH,
        "search_enabled": False,
    }
    values.update(kwargs)
    return Settings(**values)


class FakeResponse:
    def __init__(self, status_code: int, payload, url: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload)
        self.reason_phrase = "OK" if status_code < 400 else "Error"
        self.request = httpx.Request("POST", url or "https://generativelanguage.googleapis.com/v1beta")

    def json(self):
        if isinstance(self._payload, str):
            return json.loads(self._payload)
        return self._payload

    def iter_lines(self):
        if isinstance(self._payload, list):
            yield from self._payload
            return
        yield f"data: {self.text}"


class StreamCM:
    def __init__(self, response: FakeResponse) -> None:
        self._response = response
        self.status_code = response.status_code
        self.text = response.text
        self.reason_phrase = response.reason_phrase

    def __enter__(self):
        return self._response

    def __exit__(self, *args) -> None:
        return None

    def json(self):
        return self._response.json()


class FakeGeminiClient:
    def __init__(self, handler, calls: list) -> None:
        self.handler = handler
        self.calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        return None

    def post(self, url, headers=None, json=None):
        self.calls.append({"method": "POST", "url": url, "headers": headers or {}, "json": json})
        status, payload = self.handler("POST", url, headers or {}, json)
        return FakeResponse(status, payload, url)

    def get(self, url, headers=None):
        self.calls.append({"method": "GET", "url": url, "headers": headers or {}, "json": None})
        status, payload = self.handler("GET", url, headers or {}, None)
        return FakeResponse(status, payload, url)

    def stream(self, method, url, headers=None, json=None):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "json": json, "stream": True})
        status, payload = self.handler(method, url, headers or {}, json)
        return StreamCM(FakeResponse(status, payload, url))


def test_phase27_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == "31.0.0"
    assert health["version"] == __version__
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert "versionCode = 31" in gradle
    assert 'versionName = "31.0.0"' in gradle
    workflow = (ROOT / ".github/workflows/build-apk.yml").read_text(encoding="utf-8")
    assert "krypton-31.0.0-debug.apk" in workflow
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "VERSION 31.0.0" in html
    assert "v=31.0.0" in html


def test_phase27_obsolete_model_is_not_a_default() -> None:
    app = (FRONTEND / "app.js").read_text(encoding="utf-8")
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    backend_init = (ROOT / "backend/__init__.py").read_text(encoding="utf-8")
    config = (ROOT / "backend/config.py").read_text(encoding="utf-8")
    assert "gemini-3.5-flash" in app
    assert 'provider: "gemini"' in app
    assert "generativelanguage.googleapis.com/v1beta/openai" not in app
    assert DEFAULT_GEMINI_MODEL == "gemini-3.5-flash"
    assert is_obsolete_gemini_model(RETIRED_FLASH)
    assert canonicalize_gemini_model(RETIRED_FLASH) == "gemini-3.5-flash"
    assert canonicalize_gemini_model("models/" + RETIRED_FLASH) == "gemini-3.5-flash"
    for blob in (html, backend_init, config):
        assert RETIRED_FLASH not in blob


def test_phase27_normalizes_base_url_and_avoids_duplicate_v1beta() -> None:
    openai_compat = "https://generativelanguage.googleapis.com/v1beta/openai"
    truncated = "https://generativelanguage.googleapis.com/v1be"
    doubled = "https://generativelanguage.googleapis.com/v1beta/v1beta/openai/chat/completions"
    assert normalize_gemini_base(openai_compat) == DEFAULT_GEMINI_BASE
    assert normalize_gemini_base(truncated) == DEFAULT_GEMINI_BASE
    assert normalize_gemini_base(doubled) == DEFAULT_GEMINI_BASE
    url = generate_content_url(openai_compat, "gemini-3.5-flash")
    assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent"
    assert url.count("/v1beta") == 1
    assert "/openai" not in url
    assert "/chat/completions" not in url


def test_phase27_build_provider_selects_native_gemini(tmp_path: Path) -> None:
    settings = gemini_settings(tmp_path, llm_provider="openai-compatible")
    provider = build_provider(settings)
    assert isinstance(provider, GeminiProvider)
    assert provider.id == "gemini"
    assert provider.available is True
    assert settings.llm_provider == "gemini"
    assert settings.llm_model == "gemini-3.5-flash"
    assert settings.llm_base_url == DEFAULT_GEMINI_BASE


def test_phase27_generate_content_request_shape(tmp_path: Path, monkeypatch) -> None:
    settings = gemini_settings(tmp_path)
    provider = GeminiProvider(settings)
    calls: list[dict] = []

    def handler(method, url, headers, payload):
        assert method == "POST"
        assert url.endswith("/models/gemini-3.5-flash:generateContent")
        assert "/openai" not in url
        assert url.count("/v1beta") == 1
        assert headers["x-goog-api-key"] == "test-gemini-key"
        assert "Authorization" not in headers
        assert payload["contents"][0]["parts"][0]["text"] == "ping"
        assert payload["contents"][0]["role"] == "user"
        return 200, {
            "candidates": [{"content": {"parts": [{"text": "pong"}], "role": "model"}}]
        }

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, calls))
    result = provider.complete([{"role": "user", "content": "ping"}], [])
    assert result["content"] == "pong"
    assert result["provider"] == "gemini"
    assert result["model"] == "gemini-3.5-flash"
    assert result["streamed"] is False
    assert calls and RETIRED_FLASH not in calls[0]["url"]


def test_phase27_tools_and_system_prompt_are_converted(tmp_path: Path, monkeypatch) -> None:
    settings = gemini_settings(tmp_path, llm_model="gemini-3.5-flash")
    provider = GeminiProvider(settings)
    calls: list[dict] = []

    def handler(method, url, headers, payload):
        assert payload["systemInstruction"]["parts"][0]["text"] == "Be brief."
        tools = payload["tools"][0]["functionDeclarations"]
        assert tools[0]["name"] == "list_workspace"
        return 200, {
            "candidates": [
                {
                    "content": {
                        "parts": [{"functionCall": {"name": "list_workspace", "args": {"path": "."}}}],
                        "role": "model",
                    }
                }
            ]
        }

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, calls))
    result = provider.complete(
        [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "list files"}],
        [{"type": "function", "function": {"name": "list_workspace", "description": "List files", "parameters": {"type": "object"}}}],
    )
    assert result["tool_calls"][0]["function"]["name"] == "list_workspace"
    assert json.loads(result["tool_calls"][0]["function"]["arguments"])["path"] == "."


def test_phase27_unavailable_model_falls_back(tmp_path: Path, monkeypatch) -> None:
    settings = gemini_settings(tmp_path, llm_model="gemini-3.5-flash")
    provider = GeminiProvider(settings)
    seen: list[str] = []

    def handler(method, url, headers, payload):
        seen.append(url)
        if url.endswith("/models"):
            return 200, {"models": []}
        if "gemini-3.5-flash:generateContent" in url:
            return 404, {
                "error": {
                    "code": 404,
                    "message": "models/gemini-3.5-flash is not found for API version v1beta",
                    "status": "NOT_FOUND",
                }
            }
        if "gemini-3.1-flash-lite:generateContent" in url:
            return 200, {"candidates": [{"content": {"parts": [{"text": "lite-ok"}], "role": "model"}}]}
        return 404, {"error": {"code": 404, "message": "not found", "status": "NOT_FOUND"}}

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    result = provider.complete([{"role": "user", "content": "hi"}], [])
    assert result["content"] == "lite-ok"
    assert result["model"] == "gemini-3.1-flash-lite"
    assert settings.llm_model == "gemini-3.1-flash-lite"
    assert any("gemini-3.5-flash" in item for item in seen)
    assert any("gemini-3.1-flash-lite" in item for item in seen)
    assert not any(RETIRED_FLASH in item for item in seen)


def test_phase27_invalid_key_is_not_treated_as_a_dead_model(tmp_path: Path, monkeypatch) -> None:
    settings = gemini_settings(tmp_path)
    provider = GeminiProvider(settings)
    seen: list[str] = []

    def handler(method, url, headers, payload):
        seen.append(url)
        return 400, {
            "error": {
                "code": 400,
                "message": "API key not valid. Please pass a valid API key.",
                "status": "INVALID_ARGUMENT",
            }
        }

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    try:
        provider.complete([{"role": "user", "content": "hi"}], [])
        raise AssertionError("expected LLMError")
    except Exception as exc:
        assert "API key not valid" in str(exc)
        assert getattr(exc, "kind", "") == "auth"
    assert len([item for item in seen if "generateContent" in item]) == 1


def test_phase27_stream_generate_content(tmp_path: Path, monkeypatch) -> None:
    settings = gemini_settings(tmp_path, llm_model="gemini-3.5-flash")
    provider = GeminiProvider(settings)
    pieces: list[str] = []

    def handler(method, url, headers, payload):
        assert "streamGenerateContent" in url
        assert "alt=sse" in url
        assert headers.get("Accept") == "text/event-stream"
        return 200, [
            'data: {"candidates":[{"content":{"parts":[{"text":"hel"}]}}]}',
            'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]}}]}',
        ]

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    result = provider.complete_stream(
        [{"role": "user", "content": "hi"}],
        [],
        on_delta=pieces.append,
    )
    assert result["streamed"] is True
    assert result["content"] == "hello"
    assert pieces == ["hel", "lo"]


def test_phase27_test_connection_activates_working_gemini(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        if "streamGenerateContent" in url:
            return 200, [
                'data: {"candidates":[{"content":{"parts":[{"text":"pong"}]}}]}',
            ]
        if url.endswith(":generateContent"):
            assert headers["x-goog-api-key"] == "device-stored-key"
            assert "gemini-3.5-flash" in url
            return 200, {"candidates": [{"content": {"parts": [{"text": "pong"}], "role": "model"}}]}
        return 200, {"models": []}

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    failed_old = client.post(
        "/api/settings/test",
        json={
            "llm_provider": "openai-compatible",
            "llm_api_key": "device-stored-key",
            "llm_model": RETIRED_FLASH,
            "llm_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        },
    ).json()
    assert failed_old["ok"] is True
    assert failed_old["mode"] == "cloud"
    assert failed_old["state"] == "CONNECTED"
    assert failed_old["provider"] == "gemini"
    assert failed_old["model"] == "gemini-3.5-flash"
    assert "CLOUD AI CONNECTED" in failed_old["message"]
    saved = client.get("/api/settings").json()
    assert saved["llm_configured"] is True
    assert saved["cloud_ai_enabled"] is True
    assert saved["llm_provider"] == "gemini"
    assert saved["llm_model"] == "gemini-3.5-flash"
    assert saved["llm_base_url"] == DEFAULT_GEMINI_BASE
    assert saved["provider"] == "gemini"


def test_phase27_test_connection_reports_real_http_error(tmp_path: Path, monkeypatch) -> None:
    client = make_client(tmp_path)

    def handler(method, url, headers, payload):
        return 403, {
            "error": {
                "code": 403,
                "message": "Permission denied for this API key.",
                "status": "PERMISSION_DENIED",
            }
        }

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
    assert failed["ok"] is False
    assert failed["kind"] == "auth"
    assert failed["state"] == "AUTH_ERROR"
    assert "Authentication" in failed["message"] or "rejected" in failed["message"].lower()
    assert "API is not working. Please provide another API." not in failed["message"]
    assert "generativelanguage.googleapis.com/generate_content_free_tier_requests" not in failed["message"]
    settings = client.get("/api/settings").json()
    assert settings["llm_configured"] is False


def test_phase27_local_fallback_still_works_when_cloud_disabled(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    skipped = client.post("/api/settings/test", json={"skip": "local"}).json()
    assert skipped["ok"] is True
    assert skipped["mode"] == "local"
    chat = client.post("/api/chat", json={"message": "calculate 3+5"}).json()
    assert chat["mode"] != "error"
    assert "8" in chat["reply"]
    settings = client.get("/api/settings").json()
    assert settings["llm_configured"] is False
    assert settings["llm_provider"] == "local-reasoner"


def test_phase27_chat_uses_gemini_generate_content(tmp_path: Path, monkeypatch) -> None:
    settings = gemini_settings(tmp_path, llm_model="gemini-3.5-flash")
    agent = KryptonAgent(AgentContext(settings))
    assert agent.llm.provider.id == "gemini"

    def handler(method, url, headers, payload):
        if "streamGenerateContent" in url:
            raise httpx.ConnectError("no stream")
        assert url.endswith("/models/gemini-3.5-flash:generateContent")
        assert headers["x-goog-api-key"] == "test-gemini-key"
        user_parts = [part.get("text", "") for msg in payload["contents"] for part in msg.get("parts", [])]
        assert any("hello from krypton" in text.lower() for text in user_parts)
        return 200, {
            "candidates": [{"content": {"parts": [{"text": "Gemini says hello back."}], "role": "model"}}]
        }

    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: FakeGeminiClient(handler, []))
    result = agent.run(None, "hello from krypton")
    assert result["mode"] == "llm"
    assert "Gemini says hello back." in result["reply"]


def test_phase27_saved_obsolete_settings_are_rewritten(tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text(
        json.dumps(
            {
                "llm_api_key": "stored-key",
                "llm_provider": "openai-compatible",
                "llm_model": RETIRED_FLASH,
                "llm_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "cloud_ai_enabled": True,
                "local_only": False,
            }
        ),
        encoding="utf-8",
    )
    ctx = AgentContext(Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False))
    assert ctx.settings.llm_provider == "gemini"
    assert ctx.settings.llm_model == "gemini-3.5-flash"
    assert ctx.settings.llm_base_url == DEFAULT_GEMINI_BASE
    saved = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert saved["llm_model"] == "gemini-3.5-flash"
    assert saved["llm_provider"] == "gemini"


def test_phase27_message_and_tool_helpers() -> None:
    system, contents = openai_messages_to_gemini(
        [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hi"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "1", "type": "function", "function": {"name": "list_workspace", "arguments": "{}"}}],
            },
            {"role": "tool", "name": "list_workspace", "content": "{\"files\": []}"},
        ]
    )
    assert system == "sys"
    assert contents[0]["role"] == "user"
    assert contents[1]["parts"][0]["functionCall"]["name"] == "list_workspace"
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "list_workspace"
    tools = openai_tools_to_gemini(
        [{"type": "function", "function": {"name": "read_file", "description": "Read", "parameters": {"type": "object"}}}]
    )
    assert tools[0]["functionDeclarations"][0]["name"] == "read_file"


def test_phase27_llm_client_available_with_gemini_key(tmp_path: Path) -> None:
    client = LLMClient(gemini_settings(tmp_path))
    assert client.available is True
    assert client.provider.id == "gemini"
    local = LLMClient(Settings(data_dir=tmp_path, llm_api_key="", llm_provider="local-reasoner"))
    assert local.available is False
