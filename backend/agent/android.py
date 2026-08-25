"""Permission-based Android device control for KRYPTON.

Phase 19 added the host-side JARVIS control pipeline. Phase 20 binds that
pipeline to official Android APIs through the APK bridge when a device is
present, and keeps the labeled host simulator for desktop tests.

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
from typing import Any

from .android_platform import (
    ALLOWED_URL_SCHEMES,
    APP_PACKAGES,
    CAMERA_PERMISSION,
    DEFAULT_INSTALLED_APPS,
    KNOWN_WEBSITES,
    SETTINGS_ACTIONS,
    SimulatedDeviceState,
    WRITE_SETTINGS_PERMISSION,
    AndroidPlatform,
    HostSimulatorPlatform,
    RealAndroidPlatform,
    normalize_url,
    select_platform,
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


class AndroidController:
    """Permission-gated device control used by JARVIS tools."""

    def __init__(self, platform: AndroidPlatform | None = None, state: SimulatedDeviceState | None = None) -> None:
        if platform is not None:
            self.platform = platform
        elif state is not None:
            self.platform = HostSimulatorPlatform(state=state)
        else:
            self.platform = select_platform()

    @property
    def state(self) -> Any:
        return self.platform.state

    @property
    def last_intents(self) -> list[dict[str, Any]]:
        return self.platform.last_intents

    @last_intents.setter
    def last_intents(self, value: list[dict[str, Any]]) -> None:
        self.platform.last_intents = value

    @property
    def android_bound(self) -> bool:
        return bool(getattr(self.platform, "android_bound", False))

    @property
    def runtime(self) -> str:
        return str(getattr(self.platform, "runtime", "simulator"))

    def snapshot(self) -> dict[str, Any]:
        return self.platform.snapshot()

    def permission_granted(self, permission: str) -> bool:
        return self.platform.permission_granted(permission)

    def set_permission(self, permission: str, granted: bool = True) -> dict[str, Any]:
        return self.platform.set_permission(permission, granted)

    def control(self, capability: str, on: bool | None = None, percent: int | None = None, mode: str = "") -> dict[str, Any]:
        return self.platform.control(capability, on=on, percent=percent, mode=mode)

    def open_settings(self, panel: str = "settings") -> dict[str, Any]:
        return self.platform.open_settings(panel)

    def open_app(self, name: str = "", package: str = "") -> dict[str, Any]:
        return self.platform.open_app(name=name, package=package)

    def open_url(self, url: str) -> dict[str, Any]:
        return self.platform.open_url(url)

    def device_status(self) -> dict[str, Any]:
        return self.platform.device_status()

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
                "flashlight": "Camera torch when CAMERA is granted (CameraManager.setTorchMode)",
                "volume": "Media stream volume 0-100 (AudioManager STREAM_MUSIC)",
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

    hindi_open = re.search(
        r"\b(open|launch|start|kholo|khol|chalao|play)\b", lower
    )
    hindi_yt = re.search(r"\b(youtube|yt)\b", lower) and hindi_open
    if hindi_yt and not re.search(r"\bfile\b", lower) and not any(step["name"] == "open_app" for step in steps):
        steps.append({"name": "open_app", "arguments": {"name": "youtube"}})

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


__all__ = [
    "ALLOWED_URL_SCHEMES",
    "APP_PACKAGES",
    "AndroidController",
    "BLOCKED_REASON",
    "CAMERA_PERMISSION",
    "DEFAULT_INSTALLED_APPS",
    "HostSimulatorPlatform",
    "KNOWN_WEBSITES",
    "RealAndroidPlatform",
    "SETTINGS_ACTIONS",
    "SimulatedDeviceState",
    "WRITE_SETTINGS_PERMISSION",
    "blocked_device_request",
    "normalize_url",
    "plan_device_steps",
    "select_platform",
]
