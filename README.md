# KRYPTON

KRYPTON is a local-first AI agent application. It includes a FastAPI backend, a control-room web UI, tool calling, SQLite memory, configuration, and a built-in local reasoner so the app works even without an LLM API key.

## Features

- Chat UI with sessions and live health status
- Agent loop with optional OpenAI-compatible LLM tool calling
- Local reasoner fallback for calculate, memory, time, planning, and search
- Persistent SQLite memory for conversations and long-term facts
- Install/start scripts and automated tests

## Setup

```bash
./scripts/install.sh
./scripts/start.sh
```

Open `http://127.0.0.1:8000`.

Optional LLM configuration lives in `.env`:

```bash
KRYPTON_LLM_API_KEY=sk-...
KRYPTON_LLM_BASE_URL=https://api.openai.com/v1
KRYPTON_LLM_MODEL=gpt-4o-mini
```

## Tests

```bash
source .venv/bin/activate
pytest
```

## API

- `GET /health`
- `GET /api/config`
- `GET /api/tools`
- `POST /api/chat`
- `GET /api/sessions`
- `GET /api/memory`
