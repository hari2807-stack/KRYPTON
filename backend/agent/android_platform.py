"""Android execution platforms for KRYPTON Phase 20.

HostSimulatorPlatform keeps the Phase 19 desktop/test path (clearly labeled
simulator). RealAndroidPlatform talks to official Android APIs through the
on-device Kotlin bridge (CameraManager, AudioManager, Settings.System, and
public Settings/VIEW intents). It never pretends a simulator result is real.
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse


CAMERA_PERMISSION = "android.permission.CAMERA"
WRITE_SETTINGS_PERMISSION = "android.permission.WRITE_SETTINGS"

BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 8765
DEFAULT_BRIDGE_URL = f"http://{BRIDGE_HOST}:{BRIDGE_PORT}"

SETTINGS_ACTIONS = {
    "settings": "android.settings.SETTINGS",
    "wifi": "android.settings.WIFI_SETTINGS",
    "wi-fi": "android.settings.WIFI_SETTINGS",
    "wireless": "android.settings.WIRELESS_SETTINGS",
    "bluetooth": "android.settings.BLUETOOTH_SETTINGS",
    "hotspot": "android.settings.TETHER_SETTINGS",
    "tether": "android.settings.TETHER_SETTINGS",
    "tethering": "android.settings.TETHER_SETTINGS",
    "display": "android.settings.DISPLAY_SETTINGS",
    "sound": "android.settings.SOUND_SETTINGS",
    "apps": "android.settings.APPLICATION_SETTINGS",
    "app": "android.settings.APPLICATION_SETTINGS",
    "location": "android.settings.LOCATION_SOURCE_SETTINGS",
    "battery": "android.settings.BATTERY_SAVER_SETTINGS",
    "write_settings": "android.settings.action.MANAGE_WRITE_SETTINGS",
    "brightness": "android.settings.DISPLAY_SETTINGS",
}

APP_PACKAGES = {
    "youtube": "com.google.android.youtube",
    "yt": "com.google.android.youtube",
    "chrome": "com.android.chrome",
    "browser": "com.android.chrome",
    "settings": "com.android.settings",
    "camera": "com.android.camera2",
    "github": "com.github.android",
    "maps": "com.google.android.apps.maps",
    "gmail": "com.google.android.gm",
    "phone": "com.android.dialer",
    "messages": "com.google.android.apps.messaging",
}

KNOWN_WEBSITES = {
    "github": "https://github.com",
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
}

DEFAULT_INSTALLED_APPS = frozenset(
    {
        "com.google.android.youtube",
        "com.android.chrome",
        "com.android.settings",
        "com.android.camera2",
        "com.android.dialer",
        "com.google.android.apps.maps",
        "com.google.android.gm",
    }
)

ALLOWED_URL_SCHEMES = {"http", "https"}

DIRECT_CAPABILITIES = [
    "flashlight",
    "volume",
    "open_settings",
    "open_app",
    "open_url",
    "device_status",
]

SYSTEM_CONFIRMATION_CAPABILITIES = [
    "brightness (WRITE_SETTINGS or Display settings)",
    "wifi (WIFI_SETTINGS)",
    "bluetooth (BLUETOOTH_SETTINGS)",
    "hotspot (TETHER_SETTINGS)",
]

NEVER_AUTONOMOUS = [
    "website form-fill, purchases, or account actions",
    "factory reset, root, lock-screen, SMS, contacts, calls, payments",
]


def normalize_capability(capability: str) -> str:
    name = (capability or "").strip().lower().replace(" ", "_")
    if name in {"torch", "flash"}:
        return "flashlight"
    if name in {"wi-fi", "wi_fi"}:
        return "wifi"
    if name in {"tether", "tethering"}:
        return "hotspot"
    return name


def normalize_url(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    if " " in text and "://" not in text:
        return ""
    if re.fullmatch(r"[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(/.*)?", text):
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ALLOWED_URL_SCHEMES:
        return ""
    if not parsed.netloc:
        return ""
    return text


def capability_metadata() -> dict[str, Any]:
    return {
        "direct_capabilities": list(DIRECT_CAPABILITIES),
        "system_confirmation_capabilities": list(SYSTEM_CONFIRMATION_CAPABILITIES),
        "never_autonomous": list(NEVER_AUTONOMOUS),
        "apk_package": "com.krypton.jarvis",
    }


def unavailable_result(capability: str, reason: str, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": "unavailable",
        "capability": capability,
        "direct": False,
        "executed": False,
        "android_bound": False,
        "reason": reason,
        "message": reason,
    }
    payload.update(extra)
    return payload


def detect_android_runtime() -> bool:
    forced = os.environ.get("KRYPTON_ANDROID_RUNTIME", "").strip().lower()
    if forced in {"android", "1", "true", "yes"}:
        return True
    if forced in {"host", "simulator", "0", "false", "no"}:
        return False
    if os.environ.get("ANDROID_ROOT") or os.environ.get("ANDROID_DATA"):
        return True
    if Path("/system/build.prop").exists():
        return True
    try:
        from java import jclass  # type: ignore[import-not-found]

        jclass("android.os.Build")
        return True
    except Exception:
        return False


class NativeDriver(Protocol):
    def is_bound(self) -> bool: ...
    def execute(self, command: dict[str, Any]) -> dict[str, Any]: ...


class AndroidPlatform(Protocol):
    runtime: str
    android_bound: bool
    state: Any
    last_intents: list[dict[str, Any]]

    def snapshot(self) -> dict[str, Any]: ...
    def permission_granted(self, permission: str) -> bool: ...
    def set_permission(self, permission: str, granted: bool = True) -> dict[str, Any]: ...
    def control(self, capability: str, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]: ...
    def open_settings(self, panel: str = "settings") -> dict[str, Any]: ...
    def open_app(self, name: str = "", package: str = "") -> dict[str, Any]: ...
    def open_url(self, url: str) -> dict[str, Any]: ...
    def device_status(self) -> dict[str, Any]: ...


@dataclass
class SimulatedDeviceState:
    flashlight: bool = False
    volume_percent: int = 50
    brightness_percent: int = 50
    wifi_enabled: bool = True
    bluetooth_enabled: bool = False
    hotspot_enabled: bool = False
    model: str = "KRYPTON Android Simulator"
    manufacturer: str = "KRYPTON"
    android_version: str = "14"
    sdk: int = 34
    battery_percent: int = 82
    charging: bool = False
    installed_apps: set[str] = field(default_factory=lambda: set(DEFAULT_INSTALLED_APPS))


@dataclass
class LiveDeviceState:
    flashlight: bool = False
    volume_percent: int = 50
    brightness_percent: int = 50
    wifi_enabled: bool = False
    bluetooth_enabled: bool = False
    hotspot_enabled: bool = False
    model: str = ""
    manufacturer: str = ""
    android_version: str = ""
    sdk: int = 0
    battery_percent: int = 0
    charging: bool = False
    installed_apps: set[str] = field(default_factory=set)


class HostSimulatorPlatform:
    """Desktop/test stand-in. Never reported as a bound Android runtime."""

    runtime = "simulator"
    android_bound = False

    def __init__(self, state: SimulatedDeviceState | None = None) -> None:
        self.state = state or SimulatedDeviceState()
        self._lock = threading.Lock()
        self._permissions: dict[str, bool] = {
            CAMERA_PERMISSION: False,
            WRITE_SETTINGS_PERMISSION: False,
        }
        self.last_intents: list[dict[str, Any]] = []

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            payload = {
                "runtime": "simulator",
                "android_bound": False,
                "bridge": "host-simulator",
                "model": self.state.model,
                "manufacturer": self.state.manufacturer,
                "android_version": self.state.android_version,
                "sdk": self.state.sdk,
                "battery_percent": self.state.battery_percent,
                "charging": self.state.charging,
                "flashlight": self.state.flashlight,
                "volume_percent": self.state.volume_percent,
                "brightness_percent": self.state.brightness_percent,
                "wifi_enabled": self.state.wifi_enabled,
                "bluetooth_enabled": self.state.bluetooth_enabled,
                "hotspot_enabled": self.state.hotspot_enabled,
                "permissions": dict(self._permissions),
                "installed_apps": sorted(self.state.installed_apps),
            }
        payload.update(capability_metadata())
        return payload

    def permission_granted(self, permission: str) -> bool:
        with self._lock:
            return bool(self._permissions.get(permission, False))

    def set_permission(self, permission: str, granted: bool = True) -> dict[str, Any]:
        name = (permission or "").strip()
        if not name:
            return {"status": "error", "error": "permission name is required"}
        with self._lock:
            self._permissions[name] = bool(granted)
            return {"status": "ok", "permission": name, "granted": bool(granted), "permissions": dict(self._permissions)}

    def control(self, capability: str, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        name = normalize_capability(capability)
        handlers = {
            "flashlight": self._flashlight,
            "volume": self._volume,
            "brightness": self._brightness,
            "wifi": self._wifi,
            "bluetooth": self._bluetooth,
            "hotspot": self._hotspot,
        }
        handler = handlers.get(name)
        if handler is None:
            return {
                "status": "denied",
                "capability": name or capability,
                "reason": f"Unknown device capability `{capability}`.",
                "executed": False,
            }
        return handler(on=on, percent=percent, mode=mode)

    def open_settings(self, panel: str = "settings") -> dict[str, Any]:
        key = (panel or "settings").strip().lower()
        action = SETTINGS_ACTIONS.get(key) or SETTINGS_ACTIONS.get(key.replace(" ", "_")) or SETTINGS_ACTIONS["settings"]
        return self._open_system_ui(
            capability="open_settings",
            settings_action=action,
            reason=f"Opening official Android settings panel `{action}`.",
            panel=key,
        )

    def open_app(self, name: str = "", package: str = "") -> dict[str, Any]:
        label = (name or "").strip().lower()
        pkg = (package or "").strip() or APP_PACKAGES.get(label) or label
        with self._lock:
            installed = pkg in self.state.installed_apps
        if not installed:
            url = KNOWN_WEBSITES.get(label)
            if url:
                fallback = self.open_url(url)
                fallback["app"] = label or name
                fallback["package"] = pkg
                fallback["fallback"] = "url"
                fallback["message"] = f"`{label or name}` is not installed; opening {url} in the browser."
                return fallback
            return {
                "status": "not_installed",
                "capability": "open_app",
                "direct": True,
                "executed": False,
                "app": label or name,
                "package": pkg,
                "message": f"App `{label or name}` is not installed.",
            }
        intent = {
            "action": "android.intent.action.MAIN",
            "category": "android.intent.category.LAUNCHER",
            "package": pkg,
        }
        self._record_intent(intent)
        return {
            "status": "executed",
            "capability": "open_app",
            "direct": True,
            "executed": True,
            "app": label or name,
            "package": pkg,
            "intent": intent,
            "message": f"Opened `{pkg}`.",
        }

    def open_url(self, url: str) -> dict[str, Any]:
        normalized = normalize_url(url)
        if not normalized:
            return {
                "status": "denied",
                "capability": "open_url",
                "direct": False,
                "executed": False,
                "reason": "Only http(s) URLs can be opened. Autonomous website actions are not allowed.",
            }
        intent = {"action": "android.intent.action.VIEW", "url": normalized}
        self._record_intent(intent)
        return {
            "status": "executed",
            "capability": "open_url",
            "direct": True,
            "executed": True,
            "url": normalized,
            "intent": intent,
            "browsed": False,
            "autonomous": False,
            "message": f"Opened {normalized} in the device browser. No further site actions were taken.",
        }

    def device_status(self) -> dict[str, Any]:
        snap = self.snapshot()
        snap.update(
            {
                "status": "executed",
                "capability": "device_status",
                "direct": True,
                "executed": True,
                "message": "Read permitted device information only.",
            }
        )
        return snap

    def _flashlight(self, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        if not self.permission_granted(CAMERA_PERMISSION):
            return {
                "status": "needs_permission",
                "capability": "flashlight",
                "direct": True,
                "executed": False,
                "permission": CAMERA_PERMISSION,
                "permission_intent": CAMERA_PERMISSION,
                "flashlight": self.state.flashlight,
                "message": "Grant Camera permission to control the flashlight.",
            }
        with self._lock:
            if (mode or "").strip().lower() == "toggle":
                self.state.flashlight = not self.state.flashlight
            else:
                self.state.flashlight = True if on is None else bool(on)
            value = self.state.flashlight
        return {
            "status": "executed",
            "capability": "flashlight",
            "direct": True,
            "executed": True,
            "flashlight": value,
            "on": value,
            "message": f"Flashlight {'on' if value else 'off'}.",
        }

    def _volume(self, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        if percent is None and on is False:
            percent = 0
        if percent is None:
            percent = self.state.volume_percent
        value = max(0, min(100, int(percent)))
        with self._lock:
            self.state.volume_percent = value
        return {
            "status": "executed",
            "capability": "volume",
            "direct": True,
            "executed": True,
            "stream": "STREAM_MUSIC",
            "volume_percent": value,
            "message": f"Media volume set to {value} percent.",
        }

    def _brightness(self, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        if not self.permission_granted(WRITE_SETTINGS_PERMISSION):
            result = self._open_system_ui(
                capability="brightness",
                settings_action="android.settings.action.MANAGE_WRITE_SETTINGS",
                reason="WRITE_SETTINGS is required to change brightness. Opening the official grant panel.",
            )
            result["requested_percent"] = percent
            return result
        if percent is None:
            percent = self.state.brightness_percent
        value = max(0, min(100, int(percent)))
        with self._lock:
            self.state.brightness_percent = value
        return {
            "status": "executed",
            "capability": "brightness",
            "direct": True,
            "executed": True,
            "brightness_percent": value,
            "android_value": round(value * 255 / 100),
            "message": f"Brightness set to {value} percent.",
        }

    def _wifi(self, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        return self._open_system_ui(
            capability="wifi",
            settings_action="android.settings.WIFI_SETTINGS",
            reason="Android 10+ blocks third-party Wi-Fi toggles. Opening official Wi-Fi settings.",
            requested=on,
        )

    def _bluetooth(self, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        return self._open_system_ui(
            capability="bluetooth",
            settings_action="android.settings.BLUETOOTH_SETTINGS",
            reason="Modern Android APIs do not allow a normal app to silently enable Bluetooth. Opening official Bluetooth settings.",
            requested=on,
        )

    def _hotspot(self, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        return self._open_system_ui(
            capability="hotspot",
            settings_action="android.settings.TETHER_SETTINGS",
            reason="Hotspot/tethering is privileged. Opening official tethering settings.",
            requested=on,
        )

    def _open_system_ui(
        self,
        *,
        capability: str,
        settings_action: str,
        reason: str,
        panel: str | None = None,
        requested: bool | None = None,
    ) -> dict[str, Any]:
        intent = {"action": settings_action}
        if panel:
            intent["panel"] = panel
        self._record_intent(intent)
        payload: dict[str, Any] = {
            "status": "opens_system_ui",
            "capability": capability,
            "direct": False,
            "executed": False,
            "settings_action": settings_action,
            "intent": intent,
            "reason": reason,
            "message": reason,
        }
        if requested is not None:
            payload["requested"] = bool(requested)
        if panel:
            payload["panel"] = panel
        return payload

    def _record_intent(self, intent: dict[str, Any]) -> None:
        with self._lock:
            self.last_intents.append(dict(intent))
            if len(self.last_intents) > 50:
                self.last_intents = self.last_intents[-50:]


class ChaquopyDriver:
    """In-process call into the Kotlin AndroidDeviceBridge (Chaquopy / JNI)."""

    def __init__(self, bridge: Any) -> None:
        self._bridge = bridge

    def is_bound(self) -> bool:
        return self._bridge is not None

    def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        raw = self._bridge.execute(json.dumps(command))
        if isinstance(raw, dict):
            return raw
        return json.loads(str(raw))


class LoopbackDriver:
    """JSON commands to the APK bridge bound on 127.0.0.1 only."""

    def __init__(self, url: str = DEFAULT_BRIDGE_URL) -> None:
        self.url = (url or DEFAULT_BRIDGE_URL).rstrip("/")
        self._bound: bool | None = None

    def is_bound(self) -> bool:
        if self._bound is True:
            return True
        try:
            import httpx

            with httpx.Client(timeout=0.4) as client:
                response = client.get(self.url + "/health")
                payload = response.json()
            self._bound = bool(payload.get("android_bound"))
            return self._bound
        except Exception:
            self._bound = False
            return False

    def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        import httpx

        with httpx.Client(timeout=8.0) as client:
            response = client.post(self.url + "/execute", json=command)
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict):
            raise RuntimeError("Android bridge returned a non-object payload")
        return payload


class UnboundDriver:
    def is_bound(self) -> bool:
        return False

    def execute(self, command: dict[str, Any]) -> dict[str, Any]:
        op = str((command or {}).get("op") or "device")
        return unavailable_result(
            op,
            "Android APIs are not bound in this process. Install and open the KRYPTON APK so CameraManager/AudioManager/Settings can run.",
        )


def _try_chaquopy_driver() -> NativeDriver | None:
    try:
        from java import jclass  # type: ignore[import-not-found]

        cls = jclass("com.krypton.jarvis.AndroidDeviceBridge")
        inst = cls.getInstance()
        if inst is None:
            return None
        return ChaquopyDriver(inst)
    except Exception:
        return None


def bind_native_driver(bridge_url: str = "") -> NativeDriver:
    chaquopy = _try_chaquopy_driver()
    if chaquopy is not None:
        return chaquopy
    url = (bridge_url or "").strip() or os.environ.get("KRYPTON_ANDROID_BRIDGE_URL", "").strip()
    if url:
        driver = LoopbackDriver(url)
        if driver.is_bound():
            return driver
        return driver
    if detect_android_runtime():
        driver = LoopbackDriver(DEFAULT_BRIDGE_URL)
        if driver.is_bound():
            return driver
        return driver
    return UnboundDriver()


class RealAndroidPlatform:
    """Dispatches to official Android APIs via the native APK bridge."""

    def __init__(self, driver: NativeDriver | None = None, bridge_url: str = "") -> None:
        self.driver = driver or bind_native_driver(bridge_url)
        self.last_intents: list[dict[str, Any]] = []
        self.state = LiveDeviceState()
        self._lock = threading.Lock()
        if self.android_bound:
            self._refresh_state()

    @property
    def android_bound(self) -> bool:
        try:
            return bool(self.driver.is_bound())
        except Exception:
            return False

    @property
    def runtime(self) -> str:
        return "android" if self.android_bound else "android-unbound"

    def snapshot(self) -> dict[str, Any]:
        if not self.android_bound:
            payload = {
                "runtime": "android-unbound",
                "android_bound": False,
                "bridge": "unbound",
                "model": self.state.model,
                "manufacturer": self.state.manufacturer,
                "android_version": self.state.android_version,
                "sdk": self.state.sdk,
                "battery_percent": self.state.battery_percent,
                "charging": self.state.charging,
                "flashlight": self.state.flashlight,
                "volume_percent": self.state.volume_percent,
                "brightness_percent": self.state.brightness_percent,
                "wifi_enabled": self.state.wifi_enabled,
                "bluetooth_enabled": self.state.bluetooth_enabled,
                "hotspot_enabled": self.state.hotspot_enabled,
                "permissions": {},
                "installed_apps": sorted(self.state.installed_apps),
                "reason": "Native Android APIs are not bound in this process.",
            }
            payload.update(capability_metadata())
            return payload
        status = self.device_status()
        snap = {k: v for k, v in status.items() if k not in {"status", "capability", "message"}}
        snap["runtime"] = "android"
        snap["android_bound"] = True
        snap.setdefault("bridge", "android-native")
        snap.update(capability_metadata())
        return snap

    def permission_granted(self, permission: str) -> bool:
        if not self.android_bound:
            return False
        result = self.driver.execute({"op": "permission_status", "permission": permission})
        return bool(result.get("granted"))

    def set_permission(self, permission: str, granted: bool = True) -> dict[str, Any]:
        name = (permission or "").strip()
        if not name:
            return {"status": "error", "error": "permission name is required"}
        if not self.android_bound:
            return unavailable_result("set_permission", "Cannot change Android permissions without a bound device.", permission=name, granted=False)
        if not granted:
            return self.open_settings("apps") | {"permission": name, "granted": False, "message": "Revoke this permission in official Android Settings. Apps cannot silently revoke OS grants."}
        current = self.driver.execute({"op": "permission_status", "permission": name})
        if current.get("granted"):
            return {"status": "ok", "permission": name, "granted": True, "permissions": {name: True}}
        requested = self.driver.execute({"op": "request_permission", "permission": name})
        requested.setdefault("permission", name)
        requested.setdefault("granted", bool(requested.get("granted")))
        return requested

    def control(self, capability: str, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        name = normalize_capability(capability)
        if name not in {"flashlight", "volume", "brightness", "wifi", "bluetooth", "hotspot"}:
            return {
                "status": "denied",
                "capability": name or capability,
                "reason": f"Unknown device capability `{capability}`.",
                "executed": False,
            }
        return self._dispatch({"op": name, "on": on, "percent": percent, "mode": mode or ""}, capability=name)

    def open_settings(self, panel: str = "settings") -> dict[str, Any]:
        return self._dispatch({"op": "open_settings", "panel": panel or "settings"}, capability="open_settings")

    def open_app(self, name: str = "", package: str = "") -> dict[str, Any]:
        label = (name or "").strip().lower()
        pkg = (package or "").strip() or APP_PACKAGES.get(label) or label
        result = self._dispatch({"op": "open_app", "name": label or name, "package": pkg}, capability="open_app")
        if result.get("status") == "not_installed":
            url = KNOWN_WEBSITES.get(label)
            if url:
                fallback = self.open_url(url)
                fallback["app"] = label or name
                fallback["package"] = pkg
                fallback["fallback"] = "url"
                fallback["message"] = f"`{label or name}` is not installed; opening {url} in the browser."
                return fallback
        return result

    def open_url(self, url: str) -> dict[str, Any]:
        normalized = normalize_url(url)
        if not normalized:
            return {
                "status": "denied",
                "capability": "open_url",
                "direct": False,
                "executed": False,
                "reason": "Only http(s) URLs can be opened. Autonomous website actions are not allowed.",
            }
        return self._dispatch({"op": "open_url", "url": normalized}, capability="open_url")

    def device_status(self) -> dict[str, Any]:
        result = self._dispatch({"op": "device_status"}, capability="device_status")
        if result.get("status") == "executed":
            self._apply_state(result)
        return result

    def _dispatch(self, command: dict[str, Any], *, capability: str) -> dict[str, Any]:
        if not self.android_bound:
            return unavailable_result(
                capability,
                "Android APIs are not bound in this process. Official CameraManager/AudioManager/Settings calls require the KRYPTON APK.",
            )
        try:
            result = self.driver.execute(command)
        except Exception as exc:
            return unavailable_result(capability, f"Android bridge call failed: {exc}")
        if not isinstance(result, dict):
            return unavailable_result(capability, "Android bridge returned an invalid payload.")
        result.setdefault("capability", capability)
        result.setdefault("android_bound", True)
        intent = result.get("intent")
        if isinstance(intent, dict):
            self._record_intent(intent)
        self._apply_state(result)
        return result

    def _refresh_state(self) -> None:
        try:
            result = self.driver.execute({"op": "device_status"})
            if isinstance(result, dict):
                self._apply_state(result)
        except Exception:
            return

    def _apply_state(self, result: dict[str, Any]) -> None:
        mapping = (
            "flashlight",
            "volume_percent",
            "brightness_percent",
            "wifi_enabled",
            "bluetooth_enabled",
            "hotspot_enabled",
            "model",
            "manufacturer",
            "android_version",
            "sdk",
            "battery_percent",
            "charging",
        )
        with self._lock:
            for key in mapping:
                if key in result and result[key] is not None:
                    setattr(self.state, key, result[key])
            apps = result.get("installed_apps")
            if isinstance(apps, list):
                self.state.installed_apps = set(str(item) for item in apps)

    def _record_intent(self, intent: dict[str, Any]) -> None:
        with self._lock:
            self.last_intents.append(dict(intent))
            if len(self.last_intents) > 50:
                self.last_intents = self.last_intents[-50:]


def select_platform(settings: Any | None = None) -> HostSimulatorPlatform | RealAndroidPlatform:
    url = ""
    if settings is not None:
        url = str(getattr(settings, "android_bridge_url", "") or "").strip()
    url = url or os.environ.get("KRYPTON_ANDROID_BRIDGE_URL", "").strip()
    if detect_android_runtime() or url:
        return RealAndroidPlatform(bridge_url=url)
    return HostSimulatorPlatform()
