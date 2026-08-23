# KRYPTON

KRYPTON is a local-first personal AI operating system. Phase 1 delivered the agent, tools, memory, and sessions. Phase 2 adds an OS shell: command center, coding workspace, interactive 3D signal space, live research, plans, systems, and settings — without replacing the original agent APIs. Phase 15 provides a production-grade persistent user-context and memory layer with structured records, scope separation, secret protection, validation, and audit telemetry.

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
