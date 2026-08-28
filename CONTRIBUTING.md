# Contributing to ElephantTavern

## Setup

Python 3.10+, Node.js 18+, and a virtualenv:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
npm run setup
cp .env.example .env   # Windows: copy .env.example .env
npm start
```

UI: http://localhost:5173. API: http://127.0.0.1:8000.

## Tests

```bash
pytest tests -m "not live"
```

`live` tests call real LLM providers and stay off unless you set `RUN_LIVE_LLM=1`.

Architecture invariants live in `docs/architecture/`. Read `AGENT_ARCHITECTURE.md` before changing turn flow, persistence, or retrieval.

## Do not commit

- `.env` and API keys
- `saves/` (including `engine.db`)
- `pairings.json` (LAN pairing secret)
- `logs/`
- `worlds/dm_*` sandboxes
- `__pycache__/`, `node_modules/`, `frontend/dist/`

Authored worlds under `worlds/` (except `dm_*`) and `library/` JSON are source content and may be committed when that is the intent.
