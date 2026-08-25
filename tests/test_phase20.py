from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend import __version__
from backend.agent import AgentContext, KryptonAgent
from backend.agent.android import CAMERA_PERMISSION, WRITE_SETTINGS_PERMISSION, plan_device_steps
from backend.agent.android_platform import (
    APP_PACKAGES,
    DEFAULT_INSTALLED_APPS,
    RealAndroidPlatform,
    UnboundDriver,
    detect_android_runtime,
    select_platform,
)
from backend.agent.dispatch import classify_modality
from backend.agent.operator import classify_tool
from backend.agent.verify import verify_subgoal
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

ANDROID_ROOT = Path(__file__).resolve().parent.parent / "android"
BRIDGE_KT = ANDROID_ROOT / "app/src/main/java/com/krypton/jarvis/AndroidDeviceBridge.kt"
MANIFEST = ANDROID_ROOT / "app/src/main/AndroidManifest.xml"

BANNED_ANDROID_APIS = (
    "setWifiEnabled",
    "BluetoothAdapter.getDefaultAdapter",
    ".enable()",
    "Runtime.getRuntime()",
    "su ",
    "\"su\"",
    "magisk",
    "AccessibilityService",
    "WRITE_SECURE_SETTINGS",
)


class FakeOfficialAndroidDriver:
    """In-process stand-in for official Android APIs. Not a real device and not the host simulator."""

    def __init__(self) -> None:
        self.camera_granted = False
        self.write_settings = False
        self.flashlight = False
        self.volume_percent = 40
        self.brightness_percent = 40
        self.wifi_enabled = True
        self.bluetooth_enabled = False
        self.hotspot_enabled = False
        self.installed_apps = set(DEFAULT_INSTALLED_APPS)
        self.intents: list[dict[str, Any]] = []
        self.permission_prompts: list[str] = []

    def is_bound(self) -> bool:
        return True

    def simulate_user_grant(self, permission: str) -> None:
        if permission == CAMERA_PERMISSION:
            self.camera_granted = True
        elif permission == WRITE_SETTINGS_PERMISSION:
            self.write_settings = True

    def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        op = str(command.get("op") or "")
        if op == "permission_status":
            name = str(command.get("permission") or "")
            granted = self.camera_granted if name == CAMERA_PERMISSION else self.write_settings if name == WRITE_SETTINGS_PERMISSION else False
            return {"status": "ok", "permission": name, "granted": granted}
        if op == "request_permission":
            name = str(command.get("permission") or "")
            self.permission_prompts.append(name)
            if name == CAMERA_PERMISSION and self.camera_granted:
                return {"status": "ok", "permission": name, "granted": True}
            if name == WRITE_SETTINGS_PERMISSION:
                return self._settings("request_permission", "android.settings.action.MANAGE_WRITE_SETTINGS", "Android requires the user to grant WRITE_SETTINGS in the official Settings panel.", permission=name)
            return {
                "status": "needs_permission",
                "capability": "request_permission",
                "permission": name,
                "granted": False,
                "executed": False,
                "message": "Waiting for the user to confirm the Android permission dialog.",
            }
        if op == "flashlight":
            if not self.camera_granted:
                return {
                    "status": "needs_permission",
                    "capability": "flashlight",
                    "direct": True,
                    "executed": False,
                    "permission": CAMERA_PERMISSION,
                    "permission_intent": CAMERA_PERMISSION,
                    "flashlight": self.flashlight,
                    "message": "Grant Camera permission to control the flashlight.",
                }
            if str(command.get("mode") or "").lower() == "toggle":
                self.flashlight = not self.flashlight
            else:
                self.flashlight = True if command.get("on") is None else bool(command.get("on"))
            return {
                "status": "executed",
                "capability": "flashlight",
                "direct": True,
                "executed": True,
                "flashlight": self.flashlight,
                "on": self.flashlight,
                "message": f"Flashlight {'on' if self.flashlight else 'off'}.",
            }
        if op == "volume":
            percent = command.get("percent")
            if percent is None and command.get("on") is False:
                percent = 0
            if percent is None:
                percent = self.volume_percent
            self.volume_percent = max(0, min(100, int(percent)))
            return {
                "status": "executed",
                "capability": "volume",
                "direct": True,
                "executed": True,
                "stream": "STREAM_MUSIC",
                "volume_percent": self.volume_percent,
                "message": f"Media volume set to {self.volume_percent} percent.",
            }
        if op == "brightness":
            if not self.write_settings:
                result = self._settings(
                    "brightness",
                    "android.settings.action.MANAGE_WRITE_SETTINGS",
                    "WRITE_SETTINGS is required to change brightness. Opening the official grant panel.",
                )
                result["requested_percent"] = command.get("percent")
                return result
            percent = command.get("percent")
            if percent is None:
                percent = self.brightness_percent
            self.brightness_percent = max(0, min(100, int(percent)))
            return {
                "status": "executed",
                "capability": "brightness",
                "direct": True,
                "executed": True,
                "brightness_percent": self.brightness_percent,
                "android_value": round(self.brightness_percent * 255 / 100),
                "message": f"Brightness set to {self.brightness_percent} percent.",
            }
        if op == "wifi":
            return self._settings("wifi", "android.settings.WIFI_SETTINGS", "Android 10+ blocks third-party Wi-Fi toggles. Opening official Wi-Fi settings.", requested=command.get("on"))
        if op == "bluetooth":
            return self._settings("bluetooth", "android.settings.BLUETOOTH_SETTINGS", "Modern Android APIs do not allow a normal app to silently enable Bluetooth. Opening official Bluetooth settings.", requested=command.get("on"))
        if op == "hotspot":
            return self._settings("hotspot", "android.settings.TETHER_SETTINGS", "Hotspot/tethering is privileged. Opening official tethering settings.", requested=command.get("on"))
        if op == "open_settings":
            panel = str(command.get("panel") or "settings")
            action = {
                "wifi": "android.settings.WIFI_SETTINGS",
                "wi-fi": "android.settings.WIFI_SETTINGS",
                "bluetooth": "android.settings.BLUETOOTH_SETTINGS",
                "hotspot": "android.settings.TETHER_SETTINGS",
            }.get(panel, "android.settings.SETTINGS")
            return self._settings("open_settings", action, f"Opening official Android settings panel `{action}`.", panel=panel)
        if op == "open_app":
            label = str(command.get("name") or "")
            pkg = str(command.get("package") or "") or APP_PACKAGES.get(label) or label
            if pkg not in self.installed_apps:
                return {
                    "status": "not_installed",
                    "capability": "open_app",
                    "direct": True,
                    "executed": False,
                    "app": label,
                    "package": pkg,
                    "message": f"App `{label}` is not installed.",
                }
            intent = {"action": "android.intent.action.MAIN", "category": "android.intent.category.LAUNCHER", "package": pkg}
            self.intents.append(intent)
            return {
                "status": "executed",
                "capability": "open_app",
                "direct": True,
                "executed": True,
                "app": label,
                "package": pkg,
                "intent": intent,
                "message": f"Opened `{pkg}`.",
            }
        if op == "open_url":
            url = str(command.get("url") or "")
            intent = {"action": "android.intent.action.VIEW", "url": url}
            self.intents.append(intent)
            return {
                "status": "executed",
                "capability": "open_url",
                "direct": True,
                "executed": True,
                "url": url,
                "intent": intent,
                "browsed": False,
                "autonomous": False,
                "message": f"Opened {url} in the device browser. No further site actions were taken.",
            }
        if op == "device_status":
            return {
                "status": "executed",
                "capability": "device_status",
                "direct": True,
                "executed": True,
                "runtime": "android",
                "android_bound": True,
                "bridge": "android-native",
                "model": "Pixel Test",
                "manufacturer": "Google",
                "android_version": "14",
                "sdk": 34,
                "battery_percent": 71,
                "charging": True,
                "flashlight": self.flashlight,
                "volume_percent": self.volume_percent,
                "brightness_percent": self.brightness_percent,
                "wifi_enabled": self.wifi_enabled,
                "bluetooth_enabled": self.bluetooth_enabled,
                "hotspot_enabled": self.hotspot_enabled,
                "permissions": {CAMERA_PERMISSION: self.camera_granted, WRITE_SETTINGS_PERMISSION: self.write_settings},
                "installed_apps": sorted(self.installed_apps),
                "message": "Read permitted device information only.",
            }
        return {"status": "denied", "capability": op, "executed": False, "reason": f"Unknown op `{op}`."}

    def _settings(self, capability: str, action: str, reason: str, **extra: Any) -> dict[str, Any]:
        intent = {"action": action}
        if extra.get("panel"):
            intent["panel"] = extra["panel"]
        self.intents.append(intent)
        payload = {
            "status": "opens_system_ui",
            "capability": capability,
            "direct": False,
            "executed": False,
            "settings_action": action,
            "intent": intent,
            "reason": reason,
            "message": reason,
        }
        payload.update({k: v for k, v in extra.items() if v is not None})
        return payload


def make_agent(tmp_path: Path) -> KryptonAgent:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return KryptonAgent(AgentContext(settings))


def make_real_agent(tmp_path: Path, driver: FakeOfficialAndroidDriver | None = None) -> tuple[KryptonAgent, FakeOfficialAndroidDriver]:
    driver = driver or FakeOfficialAndroidDriver()
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    agent = KryptonAgent(AgentContext(settings, android_platform=RealAndroidPlatform(driver=driver)))
    return agent, driver


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, llm_api_key="", search_enabled=False)
    return TestClient(create_app(settings))


def test_phase20_health_apk_foundation_and_host_is_simulator(tmp_path: Path) -> None:
    client = make_client(tmp_path)
    health = client.get("/health").json()
    assert health["version"] == __version__
    assert health["version"] == "32.0.0"
    assert health["android_control"] is True
    assert health["apk_foundation"] is True
    assert health["android_bound"] is False
    assert health["android_runtime"] == "simulator"
    assert health["local_first"] is True
    assert health["local_inference"] is False
    assert "device_control" in health["tools"]
    listed = client.get("/api/android").json()
    assert listed["runtime"] == "simulator"
    assert listed["android_bound"] is False
    assert listed["bridge"] == "host-simulator"


def test_phase20_unbound_real_platform_is_not_simulator() -> None:
    platform = RealAndroidPlatform(driver=UnboundDriver())
    assert platform.runtime == "android-unbound"
    assert platform.android_bound is False
    flashlight = platform.control("flashlight", on=True)
    assert flashlight["status"] == "unavailable"
    assert flashlight["executed"] is False
    assert platform.state.flashlight is False
    assert "not bound" in flashlight["reason"].lower() or "not bound" in flashlight["message"].lower()
    volume = platform.control("volume", percent=10)
    assert volume["status"] == "unavailable"
    wifi = platform.control("wifi", on=True)
    assert wifi["status"] == "unavailable"
    assert wifi.get("settings_action") is None


def test_phase20_real_flashlight_volume_brightness_and_radios(tmp_path: Path) -> None:
    agent, driver = make_real_agent(tmp_path)
    blocked = agent.run(None, "Turn on the flashlight.")
    call = next(item for item in blocked["tool_calls"] if item["name"] == "device_control")
    assert call["result"]["status"] == "needs_permission"
    assert call["result"]["permission"] == CAMERA_PERMISSION
    assert driver.flashlight is False

    silent = agent.ctx.android.set_permission(CAMERA_PERMISSION, True)
    assert silent.get("granted") is not True
    assert driver.flashlight is False
    driver.simulate_user_grant(CAMERA_PERMISSION)
    enabled = agent.run(blocked["session"]["id"], "Turn on the flashlight.")
    call = next(item for item in enabled["tool_calls"] if item["name"] == "device_control")
    assert call["result"]["status"] == "executed"
    assert call["result"]["flashlight"] is True
    assert agent.ctx.android.runtime == "android"
    assert agent.ctx.android.android_bound is True

    volume = agent.run(None, "Set volume to 50 percent.")
    vol = next(item for item in volume["tool_calls"] if item["name"] == "device_control")
    assert vol["result"]["status"] == "executed"
    assert vol["result"]["stream"] == "STREAM_MUSIC"
    assert vol["result"]["volume_percent"] == 50

    pending = agent.run(None, "Set brightness to 80 percent.")
    bright = next(item for item in pending["tool_calls"] if item["name"] == "device_control")
    assert bright["result"]["status"] == "opens_system_ui"
    assert "WRITE_SETTINGS" in bright["result"]["settings_action"]
    assert driver.brightness_percent != 80
    driver.simulate_user_grant(WRITE_SETTINGS_PERMISSION)
    done = agent.run(None, "Set brightness to 80 percent.")
    bright = next(item for item in done["tool_calls"] if item["name"] == "device_control")
    assert bright["result"]["status"] == "executed"
    assert driver.brightness_percent == 80

    wifi_before = driver.wifi_enabled
    wifi = agent.run(None, "Turn on Wi-Fi.")
    radio = next(item for item in wifi["tool_calls"] if item["name"] == "device_control")
    assert radio["result"]["status"] == "opens_system_ui"
    assert radio["result"]["settings_action"] == "android.settings.WIFI_SETTINGS"
    assert driver.wifi_enabled == wifi_before
    bluetooth = agent.run(None, "Turn on Bluetooth.")
    assert next(item for item in bluetooth["tool_calls"] if item["name"] == "device_control")["result"]["settings_action"] == "android.settings.BLUETOOTH_SETTINGS"
    hotspot = agent.run(None, "Enable the hotspot.")
    assert next(item for item in hotspot["tool_calls"] if item["name"] == "device_control")["result"]["settings_action"] == "android.settings.TETHER_SETTINGS"


def test_phase20_real_apps_urls_status_and_settings(tmp_path: Path) -> None:
    agent, driver = make_real_agent(tmp_path)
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
    assert url_call["result"]["autonomous"] is False
    assert agent.ctx.android.open_url("javascript:alert(1)")["status"] == "denied"

    panel = agent.run(None, "Open Wi-Fi settings.")
    assert any(item["name"] == "open_settings" for item in panel["tool_calls"])
    status = agent.run(None, "Show my device status.")
    info = next(item for item in status["tool_calls"] if item["name"] == "device_status")
    assert info["result"]["model"] == "Pixel Test"
    assert info["result"]["android_bound"] is True
    assert "battery" in status["reply"].lower()
    assert classify_modality("Turn on the flashlight.") == "device"


def test_phase20_apk_sources_use_official_apis() -> None:
    assert BRIDGE_KT.exists()
    assert MANIFEST.exists()
    source = BRIDGE_KT.read_text(encoding="utf-8")
    manifest = MANIFEST.read_text(encoding="utf-8")
    for required in (
        "CameraManager",
        "setTorchMode",
        "AudioManager",
        "STREAM_MUSIC",
        "Settings.System",
        "ACTION_WIFI_SETTINGS",
        "ACTION_BLUETOOTH_SETTINGS",
        "ACTION_MANAGE_WRITE_SETTINGS",
        "ACTION_VIEW",
        "requestPermissions",
        "canWrite",
    ):
        assert required in source
    for banned in BANNED_ANDROID_APIS:
        assert banned not in source
    assert "android.permission.CAMERA" in manifest
    assert "setWifiEnabled" not in source
    assert (ANDROID_ROOT / "app/build.gradle.kts").exists()
    assert (ANDROID_ROOT / "settings.gradle.kts").exists()
    gradle = (ANDROID_ROOT / "app/build.gradle.kts").read_text(encoding="utf-8")
    assert 'applicationId = "com.krypton.jarvis"' in gradle
    assert "versionName = \"32.0.0\"" in gradle


def test_phase20_command_planning_and_verification() -> None:
    assert plan_device_steps("Turn on the flashlight.")[0]["name"] == "device_control"
    assert plan_device_steps("factory reset this phone")[0]["name"] == "deny_sensitive_action"
    result = {"status": "unavailable", "capability": "flashlight", "reason": "not bound"}
    verified = verify_subgoal({"capability": "device_control", "expected_result": "device"}, {"ok": True, "result": result})
    assert verified["passed"] is True
    assert classify_tool("device_control") == "LOW_RISK"
    assert detect_android_runtime() is False
    assert select_platform().runtime == "simulator"


def test_phase20_preserves_phase19_memory_coding_and_approvals(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    remembered = agent.run(None, "remember that owner is Agni")
    recalled = agent.run(remembered["session"]["id"], "what is my owner")
    assert "Agni" in recalled["reply"]
    calc = agent.run(None, "calculate 12 * 8 + 4")
    assert "100" in calc["reply"]
    pending = agent.run(None, "write notes/phase20-safety.md with gated")
    assert pending["execution"]["status"] == "awaiting_approval"
    target = agent.ctx.workspace.root / "notes" / "phase20-safety.md"
    assert not target.exists()
    approved = agent.resolve_approval(pending["execution"]["id"], True)
    assert approved["execution"]["status"] == "complete"
    assert target.read_text(encoding="utf-8") == "gated"
    conn = sqlite3.connect(agent.ctx.memory.db_path)
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'") if not str(row[0]).startswith("sqlite_")}
    conn.close()
    assert names == EXPECTED_TABLES
