"""Permission-based Android device control for KRYPTON Phase 19.

This is the host-side foundation a future Android packaging step would bind to
CameraManager, AudioManager, Settings.System, and official Settings intents.

Rules:
- No root, hidden APIs, exploits, or security bypasses.
- If a normal third-party app cannot toggle something, open the official Settings panel.
- Low-risk actions run only after the required Android permission is granted.
- Dangerous, irreversible, financial, account-security, and privacy-sensitive
  actions are refused. Opening a URL is allowed; autonomous site actions are not.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse


CAMERA_PERMISSION = "android.permission.CAMERA"
WRITE_SETTINGS_PERMISSION = "android.permission.WRITE_SETTINGS"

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

BLOCKED_PATTERNS = (
    r"\bfactory.?reset\b",
    r"\bwipe (the )?(device|phone|data)\b",
    r"\b(root|jailbreak)\b",
    r"\bunlock (the )?(bootloader|phone|device)\b",
    r"\b(change|reset|remove) (the )?(password|pin|lock.?screen|biometrics?)\b",
    r"\b(send|read) (an? )?(sms|text message)s?\b",
    r"\bread (my )?(contacts|call log|messages|sms|notifications)\b",
    r"\b(make|place) (a )?(phone )?call\b",
    r"\b(accessibility service|notification listener)\b",
    r"\b(install unknown|sideload|disable play protect)\b",
    r"\b(pay|purchase|buy|checkout|send money|transfer funds)\b",
    r"\b(delete|reset|remove) (my )?(account|google account)\b",
)

BLOCKED_REASON = (
    "KRYPTON will not silently perform dangerous, irreversible, financial, "
    "account-security, or privacy-sensitive actions."
)

ALLOWED_URL_SCHEMES = {"http", "https"}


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


class AndroidController:
    """Permission-gated device control used by JARVIS tools."""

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
            return {
                "runtime": "simulator",
                "android_bound": False,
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
                "direct_capabilities": [
                    "flashlight",
                    "volume",
                    "open_settings",
                    "open_app",
                    "open_url",
                    "device_status",
                ],
                "system_confirmation_capabilities": [
                    "brightness (WRITE_SETTINGS or Display settings)",
                    "wifi (WIFI_SETTINGS)",
                    "bluetooth (BLUETOOTH_SETTINGS)",
                    "hotspot (TETHER_SETTINGS)",
                ],
                "never_autonomous": [
                    "website form-fill, purchases, or account actions",
                    "factory reset, root, lock-screen, SMS, contacts, calls, payments",
                ],
            }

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
        name = (capability or "").strip().lower().replace(" ", "_")
        if name in {"torch", "flash"}:
            name = "flashlight"
        if name in {"wi-fi", "wi_fi"}:
            name = "wifi"
        if name in {"tether", "tethering"}:
            name = "hotspot"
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

    def deny_sensitive(self, reason: str = "") -> dict[str, Any]:
        return {
            "status": "denied",
            "capability": "deny_sensitive_action",
            "direct": False,
            "executed": False,
            "reason": (reason or BLOCKED_REASON).strip(),
        }

    def catalog(self) -> dict[str, Any]:
        return {
            "direct": {
                "flashlight": "Camera torch when CAMERA is granted",
                "volume": "Media stream volume 0-100",
                "open_settings": "Official Settings.* intents",
                "open_app": "Launcher intent for an installed package",
                "open_url": "ACTION_VIEW for http(s) URLs only",
                "device_status": "Basic Build/battery/state reads",
            },
            "system_confirmation": {
                "brightness": "WRITE_SETTINGS grant or Display settings panel",
                "wifi": "WIFI_SETTINGS (setWifiEnabled blocked since Android 10)",
                "bluetooth": "BLUETOOTH_SETTINGS (adapter enable restricted on modern API levels)",
                "hotspot": "TETHER_SETTINGS (tethering is privileged)",
            },
            "refused": [
                "factory reset / wipe",
                "root / lock-screen / account changes",
                "SMS, contacts, calls, notification listener",
                "payments and purchases",
                "unrestricted autonomous browsing",
            ],
        }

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


def blocked_device_request(message: str) -> str | None:
    lower = (message or "").lower()
    for pattern in BLOCKED_PATTERNS:
        if re.search(pattern, lower):
            return BLOCKED_REASON
    return None


def _wants_on(lower: str) -> bool:
    if re.search(r"\b(off|disable|deactivate|stop)\b", lower):
        return False
    return True


def plan_device_steps(message: str) -> list[dict[str, Any]]:
    """Map a natural-language command onto Android tools. Empty if not a device request."""
    text = (message or "").strip()
    lower = text.lower()
    if not lower:
        return []
    if re.search(r"\b(open|read|show|write|create|delete)\s+file\b", lower):
        return []
    if re.match(r"^(please\s+)?(search|look up|find online|web search)\b", lower):
        return []
    if re.search(r"\b(remember|recall|forget|list memory|what do you know)\b", lower) and not re.search(
        r"\b(turn on|turn off|set volume|open (youtube|github|settings|http))\b", lower
    ):
        return []
    denied = blocked_device_request(text)
    if denied:
        return [{"name": "deny_sensitive_action", "arguments": {"reason": denied}}]

    steps: list[dict[str, Any]] = []

    if re.search(r"\b(flashlight|torch)\b", lower):
        if re.search(r"\b(toggle|switch)\b", lower):
            steps.append({"name": "device_control", "arguments": {"capability": "flashlight", "mode": "toggle"}})
        else:
            steps.append({"name": "device_control", "arguments": {"capability": "flashlight", "on": _wants_on(lower)}})

    volume_match = re.search(r"\bvolume\b(?:\s+to)?\s+(\d+)\s*(%|percent)?", lower)
    if volume_match:
        steps.append({"name": "device_control", "arguments": {"capability": "volume", "percent": int(volume_match.group(1))}})
    elif re.search(r"\b(mute|silence)\b", lower) and re.search(r"\bvolume\b", lower):
        steps.append({"name": "device_control", "arguments": {"capability": "volume", "percent": 0}})
    elif re.search(r"\bset volume\b", lower) or re.search(r"\bvolume (up|down|on|off)\b", lower):
        percent = 0 if re.search(r"\b(off|mute|down)\b", lower) and not re.search(r"\bup\b", lower) else 50
        if re.search(r"\bup\b", lower):
            percent = 80
        steps.append({"name": "device_control", "arguments": {"capability": "volume", "percent": percent}})

    brightness_match = re.search(r"\bbrightness\b(?:\s+to)?\s+(\d+)\s*(%|percent)?", lower)
    if brightness_match:
        steps.append(
            {"name": "device_control", "arguments": {"capability": "brightness", "percent": int(brightness_match.group(1))}}
        )
    elif re.search(r"\b(set|change|adjust)\b.{0,12}\bbrightness\b", lower):
        steps.append({"name": "device_control", "arguments": {"capability": "brightness", "percent": 50}})

    if re.search(r"\b(device status|device info|phone status|phone info|battery status)\b", lower) or re.search(
        r"\bshow (me )?(my )?device\b", lower
    ):
        steps.append({"name": "device_status", "arguments": {}})

    settings_match = re.search(
        r"\bopen\b(?:\s+(?:the|android))?\s+(?:(wi-?fi|bluetooth|hotspot|tethering|display|sound|apps?|location|battery|write.?settings|wireless)\s+)?settings\b",
        lower,
    )
    if settings_match:
        panel = (settings_match.group(1) or "settings").strip()
        if panel in {"app"}:
            panel = "apps"
        steps.append({"name": "open_settings", "arguments": {"panel": panel or "settings"}})
    elif re.search(r"\bopen (android )?settings\b", lower) or re.fullmatch(r"open settings\.?", lower):
        steps.append({"name": "open_settings", "arguments": {"panel": "settings"}})

    radio_map = (
        ("wifi", r"\bwi-?fi\b"),
        ("bluetooth", r"\bbluetooth\b"),
        ("hotspot", r"\b(hotspot|tethering)\b"),
    )
    if not any(step["name"] == "open_settings" for step in steps):
        for capability, pattern in radio_map:
            if re.search(rf"\b(turn on|turn off|enable|disable|toggle)\b.{{0,24}}{pattern}", lower) or (
                re.search(pattern, lower) and re.search(r"\b(turn on|turn off|enable|disable|toggle)\b", lower)
            ):
                steps.append(
                    {
                        "name": "device_control",
                        "arguments": {"capability": capability, "on": _wants_on(lower)},
                    }
                )

    url_match = re.search(r"https?://[^\s]+", text, flags=re.I)
    if url_match:
        steps.append({"name": "open_url", "arguments": {"url": url_match.group(0).rstrip(".,)[]")}})
    else:
        domain_match = re.search(r"\bopen\s+((?:www\.)?[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(?:/[^\s]*)?)", text, flags=re.I)
        if domain_match:
            steps.append({"name": "open_url", "arguments": {"url": domain_match.group(1)}})

    if not steps:
        open_match = re.search(r"\bopen\b\s+(?:the\s+)?(.+?)\s*$", lower)
        if open_match:
            target = open_match.group(1).strip(" .")
            target = re.sub(r"^(the|my|an|a)\s+", "", target)
            if target in SETTINGS_ACTIONS or target.endswith(" settings"):
                panel = target.replace(" settings", "").strip() or "settings"
                steps.append({"name": "open_settings", "arguments": {"panel": panel}})
            elif target in KNOWN_WEBSITES and target not in APP_PACKAGES:
                steps.append({"name": "open_url", "arguments": {"url": KNOWN_WEBSITES[target]}})
            elif target in APP_PACKAGES:
                steps.append({"name": "open_app", "arguments": {"name": target}})
            elif target in KNOWN_WEBSITES:
                if APP_PACKAGES.get(target) in DEFAULT_INSTALLED_APPS:
                    steps.append({"name": "open_app", "arguments": {"name": target}})
                else:
                    steps.append({"name": "open_url", "arguments": {"url": KNOWN_WEBSITES[target]}})
            elif target:
                if "." in target:
                    steps.append({"name": "open_url", "arguments": {"url": target}})
                else:
                    steps.append({"name": "open_app", "arguments": {"name": target}})

    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for step in steps:
        key = (step["name"], json.dumps(step.get("arguments") or {}, sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        unique.append(step)
    return unique
