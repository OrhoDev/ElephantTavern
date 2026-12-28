# Contributing to ElephantTavern

## Setup

Player / source start needs Python 3.10+. The clone ships `frontend/dist`, so Node is not required to play:

```bash
python scripts/start.py
```

UI work needs Node.js 20.19+. Day-to-day frontend work keeps the Vite loop:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
npm run setup
npm start
```

`requirements.txt` includes pytest; `requirements-dev.txt` adds the linter. Run what CI runs:

```bash
pip install -r requirements-dev.txt
ruff check .
python scripts/audit_import_names.py
python -m pytest tests -m "not live"
cd frontend && npm run lint && npm test && npm run build
```

Vite UI: http://localhost:5173. API: http://127.0.0.1:8000. Keys can be entered in Setup or written to `.env`.

After a frontend change, rebuild the shipped UI and keep `frontend/dist` with that change:

```bash
python scripts/start.py --rebuild-ui --prepare-only
```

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

The full steps are in [`OWNERS_MANUAL.md`](OWNERS_MANUAL.md#release).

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
- `worlds/session/` and standalone import leftovers (`worlds/standalone/characters/`, `worlds/standalone/lorebooks/`)
- Personal library imports and portraits (`library/characters/` except the four shipped Ashfall cards, `library/portraits/`)
- Local soak/live scripts matched by `.gitignore` (`scripts/_*.py`, soaks, etc.)
- `__pycache__/`, `node_modules/`, `dist/`

Shipped demo content is `worlds/ashfall_crossing/`, the tracked `worlds/standalone/` baseline JSON, and the four Ashfall cards under `library/characters/`. Personal imports stay local. Commit authored world or library JSON only when that addition is intended public source.
