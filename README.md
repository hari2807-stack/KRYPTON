# KRYPTON

KRYPTON is a local-first personal AI operating system. Phase 1 delivered the agent, tools, memory, and sessions. Phase 2 adds an OS shell: command center, coding workspace, interactive 3D signal space, live research, plans, systems, and settings — without replacing the original agent APIs. Phase 14 adds governed policy rate limits, system checkpoint export and import, and telemetry diagnostics. Phase 15 adds structured persistent memory with scope separation and secret protection. Phase 16 adds operational tool sandboxing, health telemetry, and consecutive-failure circuit breaker guardrails. Phase 17 adds a user-facing Jarvis interaction layer (3D workspace, voice I/O, coding agent, news reader, animated avatar). Phase 18 adds system-wide operational resilience, unified multi-modal dispatch, and diagnostic telemetry.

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
