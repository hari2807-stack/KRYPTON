from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.android import CAMERA_PERMISSION, WRITE_SETTINGS_PERMISSION, plan_device_steps
from backend.agent.dispatch import classify_modality
from backend.agent.llm import LLMClient
from backend.agent.operator import classify_tool, server_requires_approval
from backend.agent.providers import LocalOnDeviceProvider, UnpackagedLocalRuntime, build_provider
from backend.config import Settings
from backend.main import create_app

EXPECTED_TABLES = {
    "sessions",
    "messages",
    "facts",
    "tasks",
    "activity",
    "executions",
    "execution_events",
    "jobs",
}


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase19_health_and_version(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["version"] == "19.0.0"
    assert health["android_control"] is True
    assert health["local_inference"] is False
    assert health["local_first"] is True
    assert health["multimodal_dispatch"] is True
    assert "device_control" in health["tools"]
    assert "open_url" in health["tools"]
    assert "write_file" in health["tools"]
    assert "get_news" in health["tools"]


def test_phase19_no_new_database_tables(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.run(None, "calculate 4*4")
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        if not str(row[0]).startswith("sqlite_")
    }
    conn.close()
    assert names == EXPECTED_TABLES


def test_phase19_local_inference_is_unpackaged_not_cloud(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, llm_api_key="", llm_provider="auto")
    client = LLMClient(settings)
    assert client.available is False
    assert client.provider.id == "openai-compatible"

    on_device = build_provider(Settings(data_dir=tmp_path, llm_provider="on-device"))
    assert isinstance(on_device, LocalOnDeviceProvider)
    assert on_device.available is False
    status = on_device.status()
    assert status["ready"] is False
    assert status["runtime"] == "unpackaged"
    assert any("llama.cpp" in item or "ExecuTorch" in item or "MediaPipe" in item for item in status["remaining"])
    assert UnpackagedLocalRuntime().is_ready() is False

    class ReadyRuntime:
        name = "test-runtime"

        def is_ready(self) -> bool:
            return True

        def complete(self, messages, tools):
            return {"content": "on-device", "tool_calls": []}

        def status(self):
            return {"ready": True, "runtime": self.name, "remaining": []}

    ready = LocalOnDeviceProvider(settings, runtime=ReadyRuntime())
    assert ready.available is True
    assert ready.complete([], [])["content"] == "on-device"


def test_phase19_device_command_planning() -> None:
    flashlight = plan_device_steps("Turn on the flashlight.")
    assert flashlight[0]["name"] == "device_control"
    assert flashlight[0]["arguments"]["capability"] == "flashlight"
    assert flashlight[0]["arguments"]["on"] is True

    volume = plan_device_steps("Set volume to 50 percent.")
    assert volume[0]["arguments"]["capability"] == "volume"
    assert volume[0]["arguments"]["percent"] == 50

    wifi = plan_device_steps("Open Wi-Fi settings.")
    assert wifi[0]["name"] == "open_settings"
    assert "wi" in wifi[0]["arguments"]["panel"]

    github = plan_device_steps("Open GitHub.")
    assert github[0]["name"] in {"open_app", "open_url"}
    youtube = plan_device_steps("Open YouTube.")
    assert youtube[0]["name"] == "open_app"
    url = plan_device_steps("Open https://example.com/docs")
    assert url[0]["name"] == "open_url"
    assert "example.com" in url[0]["arguments"]["url"]
    assert plan_device_steps("open file notes.md") == []
    denied = plan_device_steps("factory reset this phone")
    assert denied[0]["name"] == "deny_sensitive_action"


def test_phase19_flashlight_requires_camera_permission(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    blocked = agent.run(None, "Turn on the flashlight.")
    call = next(item for item in blocked["tool_calls"] if item["name"] == "device_control")
    assert call["ok"] is True
    assert call["result"]["status"] == "needs_permission"
    assert call["result"]["permission"] == CAMERA_PERMISSION
    assert agent.ctx.android.state.flashlight is False

    agent.ctx.android.set_permission(CAMERA_PERMISSION, True)
    enabled = agent.run(blocked["session"]["id"], "Turn on the flashlight.")
    call = next(item for item in enabled["tool_calls"] if item["name"] == "device_control")
    assert call["result"]["status"] == "executed"
    assert call["result"]["flashlight"] is True
    assert agent.ctx.android.state.flashlight is True
    assert "Flashlight on" in enabled["reply"]


def test_phase19_volume_is_directly_controllable(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "Set volume to 50 percent.")
    call = next(item for item in result["tool_calls"] if item["name"] == "device_control")
    assert call["result"]["status"] == "executed"
    assert call["result"]["volume_percent"] == 50
    assert agent.ctx.android.state.volume_percent == 50
    assert result["dispatch"]["modality"] == "device"


def test_phase19_wifi_bluetooth_hotspot_open_system_settings(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    wifi_before = agent.ctx.android.state.wifi_enabled
    wifi = agent.run(None, "Turn on Wi-Fi.")
    call = next(item for item in wifi["tool_calls"] if item["name"] == "device_control")
    assert call["result"]["status"] == "opens_system_ui"
    assert call["result"]["settings_action"] == "android.settings.WIFI_SETTINGS"
    assert call["result"]["direct"] is False
    assert agent.ctx.android.state.wifi_enabled == wifi_before

    panel = agent.run(None, "Open Wi-Fi settings.")
    assert any(item["name"] == "open_settings" for item in panel["tool_calls"])
    assert "WIFI_SETTINGS" in panel["reply"]

    bluetooth = agent.run(None, "Turn on Bluetooth.")
    bt = next(item for item in bluetooth["tool_calls"] if item["name"] == "device_control")
    assert bt["result"]["settings_action"] == "android.settings.BLUETOOTH_SETTINGS"
    assert agent.ctx.android.state.bluetooth_enabled is False

    hotspot = agent.run(None, "Enable the hotspot.")
    hs = next(item for item in hotspot["tool_calls"] if item["name"] == "device_control")
    assert hs["result"]["settings_action"] == "android.settings.TETHER_SETTINGS"


def test_phase19_brightness_uses_write_settings_or_system_ui(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    pending = agent.run(None, "Set brightness to 80 percent.")
    call = next(item for item in pending["tool_calls"] if item["name"] == "device_control")
    assert call["result"]["status"] == "opens_system_ui"
    assert "WRITE_SETTINGS" in call["result"]["settings_action"]
    assert agent.ctx.android.state.brightness_percent != 80

    agent.ctx.android.set_permission(WRITE_SETTINGS_PERMISSION, True)
    done = agent.run(None, "Set brightness to 80 percent.")
    call = next(item for item in done["tool_calls"] if item["name"] == "device_control")
    assert call["result"]["status"] == "executed"
    assert agent.ctx.android.state.brightness_percent == 80


def test_phase19_open_apps_urls_and_device_status(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    youtube = agent.run(None, "Open YouTube.")
    yt = next(item for item in youtube["tool_calls"] if item["name"] == "open_app")
    assert yt["result"]["status"] == "executed"
    assert yt["result"]["package"] == "com.google.android.youtube"

    github = agent.run(None, "Open GitHub.")
    opened = next(item["result"] for item in github["tool_calls"] if item["name"] in {"open_app", "open_url"})
    assert "github.com" in str(opened.get("url") or opened.get("message") or "")

    site = agent.run(None, "Open https://example.com")
    url_call = next(item for item in site["tool_calls"] if item["name"] == "open_url")
    assert url_call["result"]["status"] == "executed"
    assert url_call["result"]["url"] == "https://example.com"
    assert url_call["result"]["autonomous"] is False
    assert url_call["result"]["browsed"] is False

    blocked = agent.ctx.android.open_url("javascript:alert(1)")
    assert blocked["status"] == "denied"

    status = agent.run(None, "Show my device status.")
    info = next(item for item in status["tool_calls"] if item["name"] == "device_status")
    assert info["result"]["model"]
    assert "battery" in status["reply"].lower()


def test_phase19_sensitive_actions_are_refused(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    result = agent.run(None, "factory reset this phone")
    call = next(item for item in result["tool_calls"] if item["name"] == "deny_sensitive_action")
    assert call["result"]["status"] == "denied"
    assert "will not silently" in call["result"]["reason"]
    assert classify_tool("deny_sensitive_action") == "READ_ONLY"
    assert server_requires_approval("write_file", agent.ctx.tools) is True
    assert server_requires_approval("device_control", agent.ctx.tools) is False
    assert classify_tool("device_control") == "LOW_RISK"
    assert classify_tool("device_status") == "READ_ONLY"


def test_phase19_dispatch_and_android_api(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    assert classify_modality("Turn on the flashlight.") == "device"
    assert classify_modality("Open YouTube.") == "device"
    assert classify_modality("calculate 21 * 2") == "text"

    listed = client.get("/api/android")
    assert listed.status_code == 200
    body = listed.json()
    assert body["runtime"] == "simulator"
    assert "flashlight" in body["direct_capabilities"]
    assert any("wifi" in item.lower() for item in body["system_confirmation_capabilities"])
    assert body["local_inference"]["ready"] is False

    granted = client.post(
        "/api/android/permissions",
        json={"permission": CAMERA_PERMISSION, "granted": True},
    )
    assert granted.status_code == 200
    assert granted.json()["granted"] is True

    chat = client.post("/api/dispatch", json={"message": "Turn on the flashlight.", "source": "typed"})
    assert chat.status_code == 200
    assert chat.json()["dispatch"]["modality"] == "device"
    assert chat.json()["tool_calls"][0]["result"]["status"] == "executed"


def test_phase19_preserves_phase18_memory_coding_and_approvals(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    remembered = agent.run(None, "remember that owner is Agni")
    recalled = agent.run(remembered["session"]["id"], "what is my owner")
    assert "Agni" in recalled["reply"]

    calc = agent.run(None, "calculate 12 * 8 + 4")
    assert "100" in calc["reply"]

    visual = agent.run(None, "show me a 3D train")
    assert any(call["name"] == "display_3d_object" for call in visual["tool_calls"])

    pending = agent.run(None, "write notes/phase19-safety.md with gated")
    assert pending["execution"]["status"] == "awaiting_approval"
    target = agent.ctx.workspace.root / "notes" / "phase19-safety.md"
    assert not target.exists()
    approved = agent.resolve_approval(pending["execution"]["id"], True)
    assert approved["execution"]["status"] == "complete"
    assert target.read_text(encoding="utf-8") == "gated"
