# KRYPTON

Minimal Node.js starter for Cloud Agent development.

## Development

Install dependencies:

```bash
./scripts/install.sh
```

Run the dev server:

```bash
npm run dev
```

Open `http://localhost:3000` and post a message to verify the API.

Run tests:

```bash
npm test
```

## API

- `GET /api/health` — health check
- `GET /api/messages` — list messages
- `POST /api/messages` — create a message with JSON body `{ "text": "..." }`
