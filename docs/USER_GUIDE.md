# ElephantTavern User Guide

Complete guide for installing, playing, and authoring in ElephantTavern.  
**Last updated:** June 2026.

---

## Table of contents

1. [Requirements & installation](#1-requirements--installation)
2. [First run](#2-first-run)
3. [Core concepts](#3-core-concepts-read-this-first)
4. [Home screen](#4-home-screen)
5. [Starting a session](#5-starting-a-session)
6. [The play screen](#6-the-play-screen)
7. [Slash commands](#7-slash-commands-complete-with-examples)
8. [Sessions: save, load, export](#8-sessions-save-load-export)
9. [Settings & models](#9-settings--models)
10. [Studio - overview](#10-studio--overview)
11. [Studio - characters](#11-studio--characters)
12. [Studio - personas](#12-studio--personas)
13. [Studio - worlds](#13-studio--worlds)
14. [Studio - techniques](#14-studio--techniques)
15. [Studio - items](#15-studio--items)
16. [Studio - music tracks](#16-studio--music-tracks)
17. [Importing SillyTavern cards](#17-importing-sillytavern-cards)
18. [Hard rules](#18-hard-rules)
19. [How a turn works](#19-how-a-turn-works-step-by-step)
20. [Files on disk](#20-files-on-disk)
21. [Power user: world config.json](#21-power-user-world-configjson)
22. [Troubleshooting](#22-troubleshooting)
23. [Glossary](#23-glossary)

---

## 1. Requirements & installation

**You need:**
- Python **3.11+** (3.13 works in development)
- Node.js **18+**
- At least one LLM provider: Anthropic, OpenAI, Groq, Gemini, and/or **Ollama** (local)
- ~500 MB disk for dependencies and SQLite databases

**Install:**
```bash
git clone https://github.com/OrhoDev/OrhoRPEngine.git
cd OrhoRPEngine
npm run setup
cp .env.example .env
# Edit .env - paste API keys and Ollama URL
npm start
```

This runs:
- API at `http://127.0.0.1:8000`
- UI at `http://localhost:5173`

> **Note:** If `npm start` shows a port error for 8000, an old API process is still running. Stop it (`netstat -ano | findstr :8000` then `Stop-Process -Id <PID> -Force`) and restart.

---

## 2. First run

1. Open `http://localhost:5173`.
2. Go to **Settings** (gear icon).
3. Paste API keys under **API keys** - stored in `.env` locally.
4. Click **Test** per provider (or **Test all**).
5. Under **Embeddings**, choose provider and save. Use **Test embedding** to verify.
6. Under **Model assignments**, confirm narrator, referee, intent, classifier, and analyst models.
7. Return to **Home** and start a session.

[Screenshot: Settings page with API keys and Embeddings section]

---

## 3. Core concepts (read this first)

**Data is law; the LLM is the camera.**

- Character HP, inventory, techniques, and world rules live in **SQLite** and JSON - not in the model's imagination.
- The **narrator** LLM writes prose; the **analyst** extracts facts afterward; slash commands apply math directly.
- **Worlds** bundle lore, math, techniques, and links to library characters.
- **Character DM** is a private 1:1 sandbox. `memory_isolated` blocks shared memory writes; lore can still accumulate in that session’s `world.json`.

---

## 4. Home screen

- **Shelf** - worlds and standalone characters.
- **Deploy** - launch wizard (world play or Character DM).
- **Sessions** - resume saved games.
- **Studio** - edit library and worlds.

---

## 5. Starting a session

### World play
1. Home → select world → **Deploy**.
2. Choose persona/character, scene, systems toggles (memory, analyst, techniques, Lane R, etc.).
3. **Launch** → play screen.

### Character DM
1. Home → character card → **Chat**.
2. Wizard sets persona; engine provisions `worlds/dm_<id>/` sandbox.
3. **Start** — private sandbox session. Global memory writes are blocked (`memory_isolated`); lore accumulates in the sandbox. **Mechanics default on** (inventory, techniques, rules validation) unless you toggle them off at deploy. Analyst runs in sandbox-only mode (promotes lore locally, does not pollute shared world memory).

---

## 6. The play screen

- **Chat input** - normal turns or slash commands. Type `/` for autocomplete, `?` or `/help` for the full command list with syntax.
- **Player markup** (optional, mixed in one message): plain text = narration; `"quotes"` = speech; `'quotes'` = thought; `*asterisks*` = action. The bubble colors each part separately.
- **Streaming narration** - prose appears incrementally as the narrator generates. If streaming fails, the client falls back to a normal full-response turn.
- **Diagnostics drawer** - pipeline stages, prompt blocks, systems toggles, and prompt-budget errors when allocation fails.
- **Vitals / inventory panels** - runtime state.
- **Timeline** - rewind, branch, regenerate, edit turns. Editing a specific turn patches **that** turn only.
- **Manga view** - chapter-style layout. Chapter length follows **Session customization → Chapter turns** (or `/chapter N` during play).

[Screenshot: play screen chrome]

---

## 7. Slash commands (complete, with examples)

Commands start with `/`. They skip LLM narration and return system panels.

**Help:** Type `?` or `/help` for the full list.

| Command | Syntax | What it does |
|---------|--------|--------------|
| `/help` | `/help` | Show all slash commands (same as typing `?`) |
| `/spawn` | `/spawn "Name"` | Add roster character to scene |
| `/damage` | `/damage 20 Maki` | Reduce HP |
| `/heal` | `/heal 15 Yuji` | Increase HP |
| `/condition` | `/condition "stunned" 2 Maki` | Apply timed status |
| `/remove` | `/remove Gojo` | Remove from scene |
| `/dead` | `/dead Gojo` | Alias for remove |
| `/give` | `/give "Yuji" "Slaughter Demon"` | Grant library item |
| `/take` | `/take "Yuji" item_id` | Remove item stack |
| `/inv` | `/inv` or `/inv Maki` | List inventory |
| `/ginv` | `/ginv` | Global inventory |
| `/gadd` | `/gadd "Potion"` | Add to global inv |
| `/guse` | `/guse "Potion"` | Consume global item |
| `/good` | `/good` or `/good note` | Save last narration as style sample |
| `/bad` | `/bad` | Flag unwanted narration pattern |
| `/time` | `/time 14:30` | Set in-world clock |
| `/day` | `/day 3` | Set day number |
| `/location` | `/location Shibuya` | Rename scene |
| `/scene` | `/scene Tavern` | Alias for location |
| `/weekday` | `/weekday fri` | Weekday anchor |
| `/weather` | `/weather rain` | Weather label |
| `/chapter` | `/chapter 15` | Turns per chapter |

**Not implemented:** `/status` (listed in older docs) - use **Diagnostics** instead.

**Edge cases:**
- Character names with spaces: use quotes in `/give` and `/spawn`.
- `/good` requires a prior normal (non-command) turn.
- Autocomplete suggests in-scene characters for `/damage`, `/heal`, `/give`, `/take`, `/inv`, and roster names for `/spawn`.

---

## 8. Sessions: save, load, export

- **Autosave** - after each turn to SQLite (`save_sessions`). Manual save and park also refresh the session **chronicle** (summarized history memo).
- **Park** - leave play without losing state.
- **Load** - Home → Sessions → resume. Failures show a toast (e.g. API offline or corrupt session).
- **Export** - downloads JSON via `/api/export/{id}`. Success and failure both surface as toasts.
- **Import** - `/api/import` from exported file.
- **Rewind / Branch** - timeline actions (destructive rewind truncates log).

---

## 9. Settings & models

**API keys** - Anthropic, OpenAI, Groq, Gemini, Ollama URL. Use **Test** / **Test all** to verify connectivity.

**Embeddings** - global default for memory search and semantic entity matching. Shows a reachability pill and **Test embedding** for a live probe. Per-world override: `worlds/<id>/config.json` → `rag.embedding_provider`.

**Model assignments** - per-task provider chains:

| Task | Role |
|------|------|
| Narrator | Prose generation |
| Intent | NPC decision JSON |
| Referee | Hard-rules check |
| Classifier | Analyst pre-filter (state-relevant vs skip) |
| Analyst | Post-turn fact extraction |
| Summarizer | Session chronicle on save/park |
| Architect | Studio AI assist |

Embedder is configured in **Embeddings**, not model assignments.

**Token budget** - history window, RAG caps, entity limits.

Restart API after code updates if new endpoints 404 (stale process on port 8000).

---

## 10. Studio - overview

Studio edits `library/` and `worlds/<id>/` JSON. Changes hot-reload into active sessions when flagged `studio_dirty` (reload from play menu).

Sidebar: **Characters** (includes **Personas** sub-tab), **Worlds**, **Techniques**, **Items**, **Tracks**.

**Building a new world from scratch** (lore, cast, techniques, linking IDs, deploy): see [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md).

---

## 11. Studio - characters

- One file per ID: `library/characters/<id>.json`
- World links: `worlds/<w>/characters/<id>.json` stub `{"_link": true}` or `_patch` / full override
- **Editing context** dropdown (Global Template vs a world) — edits save to library only, or to world patch when in world context
- **JSON/Form** toggle, **Import** / **Export** (`.etchr` envelope)
- Portrait upload, schema fields when world has `lore: true`

---

## 12. Studio - personas

Player identity (`type: "persona"`) — separate from NPC cast. Personas live in the library; **cannot** be linked into a world cast like NPCs.

**Per-world instance (one persona per campaign world):**

1. Studio → **World** → **Your persona in this world** → add from library dropdown.
2. **Edit** (pencil) → **CharacterEditor** with world context → mechanics (gear, vitals, goals, world fields). **Save** split-writes mind → library, mechanics → world patch.
3. **Global Template** context on the same editor edits voice/appearance for all worlds.

Deploy requires a persona for world play. Optional **borrow world character mechanics** uses a cast NPC's technique shell with your persona mind.

---

## 13. Studio - worlds

World editor (no file editor required):

- **JSON** — one button per section (config, lore, schema, patches, etc.); head **JSON** toggle for full character / raw lore edit; **Import** `.etw` for whole worlds
- **Simulation** — system directive, narrator style, forbidden words, terminology
- **Combat math** / **Lore retrieval** — when mechanics / lore toggles are on
- **Lore sections** — one topic per row (plain prose, not nested JSON)
- **Intro message** — opening line at session start (separate from lore sections)
- Link techniques, items, tracks, and cast from the library (or paste full catalog JSON in Techniques/Items — auto-import + link)
- **Characters sidebar** — search; filter by world (All grouped, Personas, Unlinked, per-world)
- **Your persona in this world** — single player slot; persona rows do not appear under **Characters in this world**

On disk: `config.json`, `world.json`, auto-built `nce_index.json`, optional cover/examples/dialogue JSONL. **Reference pack:** `worlds/ashfall_crossing/`.

Full walkthrough: [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md) (includes Scott Pilgrim–style field map).

---

## 14. Studio - techniques

Library: `library/techniques.json`. World patches: `worlds/<id>/techniques.json`. Grant via character `base_techniques`.

World editor **JSON** accepts **patches** (sparse overrides) **or** full definitions (keyed object → library import + link; array → provision + link). Global definitions: Technique library → JSON.

---

## 15. Studio - items

Library: `library/items.json`. Link to worlds/characters. Inventory uses item IDs.

Same JSON rules as techniques (patch vs full catalog). Item library → JSON for global defs only.

---

## 16. Studio - music tracks

`library/tracks/` and per-world `tracks/`. Link in world `config.json`.

---

## 17. Importing SillyTavern cards

- **PNG card** - Home/Studio import → `/api/import/card`
- **JSON** - `/api/import/preview` then save
- **Plain text** - Welcome flow `/api/import/plaintext`

---

## 18. Hard rules

Always-on constraints in rules DB - referee validates before narration. Distinct from lore (setting truth). Author in Studio rules panel or API.

---

## 19. How a turn works (step by step)

1. **Preflight** - slash command? → panels only (early exit).
2. **Combat math** - technique costs, energy deduction.
3. **Referee** - hard rules LLM check (skippable).
4. **Intent** - NPC decisions JSON (skippable).
5. **Sync math** - push HP/state to DB before narration (skipped in Character DM `memory_isolated` mode).
6. **Narration** - `build_prompt` + narrator LLM (streamed to the UI when available).
7. **Post-turn** - parse SYS_COMMANDs; analyst runs (classifier may skip low-value turns); episodic log + embeddings when memory is enabled and not isolated; panels returned.

Open **Diagnostics** after a turn to see which stages ran, analyst skip reasons, and prompt-budget errors.

---

## 20. Files on disk

| Path | Purpose |
|------|---------|
| `.env` | API keys (gitignored) |
| `saves/engine.db` | Memory graph, model settings, embeddings, saved sessions + FTS turn search |
| `library/` | Global characters, techniques, items |
| `worlds/<id>/` | Per-world config, lore, cast patches, persona instances |

---

## 21. Power user: world config.json

Key fields (see `docs/TECHNICAL_GUIDE.md` for full reference):

- `mechanics` / `lore` - gate technique vs schema injection
- `system_math` - HP/energy stat names, tiers
- `nce` - `enabled`, `scan_depth`, `decay_rate`, `max_token_budget`
- `rag` - `embedding_provider`, `embedding_model` (overrides Settings)
- `techniques` / `items` / `tracks` - ID lists linking library

---

## 22. Troubleshooting

| Problem | Fix |
|---------|-----|
| Settings embedding 404 | Restart API; kill stale process on :8000 |
| `npm run api exited with code 1` | Port 8000 in use |
| Embeddings show **Unavailable** | Settings → Embeddings → check provider/key; click **Test embedding**; for Ollama ensure the daemon is running |
| Ollama model ignored | Confirm the model in Settings → Model assignments for that task; Ollama uses your routed choice |
| Session load/export failed | Toast explains the error; confirm API is running at `http://127.0.0.1:8000` |
| Slash command returns panels but no narration | Expected - commands are deterministic, not LLM turns |
| Character DM memory feels empty vs world play | By design - isolated sessions do not pollute shared episodic memory |
| Gemini 503 / rate limit | Retry or switch narrator fallback in Settings |
| Analyst revert fails | Confirm API is reachable; revert uses the configured API base in dev and production |

---

## 23. Glossary

| Term | Meaning |
|------|---------|
| NCE | Narrative Context Engine - compiled lore FTS |
| Lane M | Technique retrieval (BM25) |
| Lane B | Episodic/session memory |
| Lane R | Referenced entities (off-scene blurbs) |
| Analyst | Post-turn fact extractor |
| Referee | Pre-narration rules checker |
| Character DM | 1:1 sandbox session (`memory_isolated` - no shared graph writes) |
| Chronicle | Summarized session history memo (updated on save/park) |
| Classifier | Lightweight analyst gate - skips extraction on low-value turns |

---

*To build a world from scratch, see `docs/CREATE_WORLD_GUIDE.md`. For field reference and quality, see `docs/DATA_GUIDE.md` and `docs/AUTHORING_GUIDE.md`. For developers, see `docs/TECHNICAL_GUIDE.md`.*
