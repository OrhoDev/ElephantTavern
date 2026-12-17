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

## Lab map

| Area | What it is |
|------|------------|
| [`tests/`](tests/README.md) | Pytest suite (default contributor path) |
| [`scripts/`](scripts/README.md) | Dev API, audits, icon rebuild, release drafts |
| `docs/architecture/` | Invariants and turn/memory design |
| `docs/USER_GUIDE.md` / `docs/INSTALLER.md` | End-user docs |
| Local soaks / live gauntlets | On disk only (`.gitignore`) — not the default CI path |

```bash
# Default: skip live provider calls
pytest tests -m "not live"

# Offline hard systems gauntlets
pytest tests/gauntlets -m gauntlet

# Live LLM (requires keys + RUN_LIVE_LLM=1)
pytest tests -m live
```

Read `docs/architecture/AGENT_ARCHITECTURE.md` before changing turn flow, persistence, or retrieval.

## Release helpers

```bash
python scripts/ship_checklist.py
python scripts/draft_release_notes.py
```

## Do not commit

- `.env` and API keys
- `saves/` (including `engine.db`)
- `pairings.json` (LAN pairing secret)
- `logs/`, `prompt_dump/`, pytest dump txt
- `worlds/dm_*` sandboxes
- Local soak/live scripts matched by `.gitignore` (`scripts/_*.py`, soaks, etc.)
- `__pycache__/`, `node_modules/`, `frontend/dist/`, `dist/`

Authored worlds under `worlds/` (except `dm_*`) and `library/` JSON are source content and may be committed when that is the intent.
