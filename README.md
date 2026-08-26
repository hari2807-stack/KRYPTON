# KRYPTON

KRYPTON is a local-first personal AI operating system. Phase 1 delivered the agent, tools, memory, and sessions. Phase 2 adds an OS shell: command center, coding workspace, interactive 3D signal space, live research, plans, systems, and settings — without replacing the original agent APIs. Phase 14 adds governed policy rate limits, system checkpoint export and import, and telemetry diagnostics. Phase 15 adds structured persistent memory with scope separation and secret protection. Phase 16 adds operational tool sandboxing, health telemetry, and consecutive-failure circuit breaker guardrails. Phase 17 adds a user-facing Jarvis interaction layer (3D workspace, voice I/O, coding agent, news reader, animated avatar). Phase 18 adds system-wide operational resilience, unified multi-modal dispatch, and diagnostic telemetry. Phase 19 adds a local-first on-device inference interface and permission-based Android device control (flashlight, volume, brightness, settings, apps, URLs, and official Wi-Fi/Bluetooth/hotspot Settings panels) without a KRYPTON cloud server or a paid AI API for normal operation. Phase 20 binds those controls to official Android APIs in a buildable APK (CameraManager, AudioManager, Settings.System, and public Settings/VIEW intents) while keeping user permission and Settings confirmation mandatory. Phase 21 is the final integration: one Jarvis command pipeline for voice and text, a holographic 3D creator with natural-language editing, code-driven scene updates, GLB/GLTF search with honest procedural fallback, and the existing Android control surface.

## Setup

```bash
./scripts/install.sh
./scripts/start.sh
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

Optional OpenAI-compatible model settings are in `.env` or the Settings module. KRYPTON does not impose credits or usage caps.

## Tests

```bash
source .venv/bin/activate
pytest
```

## Android APK

```bash
./scripts/build-apk.sh
```

The APK is the on-device execution layer: CameraManager torch, AudioManager media volume, Settings.System brightness (after WRITE_SETTINGS), launcher/VIEW intents, and official Settings panels. JARVIS commands still go through the existing local agent. Wi-Fi, Bluetooth, and hotspot open Android Settings for user confirmation. Desktop tests keep the labeled host simulator and do not claim it as a real device.

## OPEN CAFE

The immersive 3D restaurant platform lives in [`open-cafe/`](open-cafe/README.md). It is a separate Vite app with Supabase auth, a persistent Three.js café, and a 3D admin control room.
