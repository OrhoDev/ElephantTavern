# ElephantTavern User Guide

Complete guide for installing, playing, and authoring in ElephantTavern.  
**Last updated:** June 2026 (post-audit).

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
10. [Studio — overview](#10-studio--overview)
11. [Studio — characters](#11-studio--characters)
12. [Studio — personas](#12-studio--personas)
13. [Studio — worlds](#13-studio--worlds)
14. [Studio — techniques](#14-studio--techniques)
15. [Studio — items](#15-studio--items)
16. [Studio — music tracks](#16-studio--music-tracks)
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
# Edit .env — paste API keys and Ollama URL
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
3. Paste API keys under **API keys** — stored in `.env` locally.
4. Click **Test** per provider (or **Test all**).
5. Under **Embeddings**, choose provider (Auto / Ollama / OpenAI / Gemini) and save.
6. Under **Model assignments**, confirm narrator/referee/intent models.
7. Return to **Home** and start a session.

[Screenshot: Settings page with API keys and Embeddings section]

---

## 3. Core concepts (read this first)

**Data is law; the LLM is the camera.**

- Character HP, inventory, techniques, and world rules live in **SQLite** and JSON — not in the model's imagination.
- The **narrator** LLM writes prose; the **analyst** extracts facts afterward; slash commands apply math directly.
- **Worlds** bundle lore, math, techniques, and links to library characters.
- **Character DM** is a private 1:1 sandbox — isolated from shared world memory when configured.

---

## 4. Home screen

- **Shelf** — worlds and standalone characters.
- **Deploy** — launch wizard (world play or Character DM).
- **Sessions** — resume saved games.
- **Studio** — edit library and worlds.

---

## 5. Starting a session

### World play
1. Home → select world → **Deploy**.
2. Choose persona/character, scene, systems toggles (memory, analyst, techniques, Lane R, etc.).
3. **Launch** → play screen.

### Character DM
1. Home → character card → **Chat**.
2. Wizard sets persona; engine provisions `worlds/dm_<id>/` sandbox.
3. **Start** — lore-only, `memory_isolated` for global graph writes.

---

## 6. The play screen

- **Chat input** — normal turns or slash commands (`/` shows autocomplete).
- **Diagnostics drawer** — pipeline stages, prompt blocks, systems toggles.
- **Vitals / inventory panels** — runtime state.
- **Timeline** — rewind, branch, regenerate, edit turns (see known limitations).
- **Manga view** — chapter-style layout ([Screenshot: play screen chrome])

> **Known limitation:** Editing a **non-latest** turn may incorrectly patch the latest turn until BUG-004 is fixed. Prefer regenerate on the latest turn for now.

> **Known limitation:** Turn **streaming** exists on the API but the UI always uses non-streaming mode.

---

## 7. Slash commands (complete, with examples)

Commands start with `/`. They skip LLM narration and return system panels.

| Command | Syntax | What it does |
|---------|--------|--------------|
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

**Not implemented:** `/status` (listed in older docs) — use **Diagnostics** instead.

**Edge cases:**
- Character names with spaces: use quotes in `/give` and `/spawn`.
- `/good` requires a prior normal (non-command) turn.
- Autocomplete may not match multi-word names mid-typing (known UX bug).

> **Known limitation:** Slash commands may **crash the turn** (500) due to pipeline preflight bug — fix in progress (BUG-001).

---

## 8. Sessions: save, load, export

- **Autosave** — after each turn to SQLite (`save_sessions`).
- **Park** — leave play without losing state.
- **Load** — Home → Sessions → resume.
- **Export** — downloads JSON blob via `/api/export/{id}`.
- **Import** — `/api/import` from exported file.
- **Rewind / Branch** — timeline actions (destructive rewind truncates log).

Failed loads currently show little feedback — check API terminal if load silently fails.

---

## 9. Settings & models

**API keys** — Anthropic, OpenAI, Groq, Gemini, Ollama URL.

**Embeddings** — global default for memory search and semantic entity matching. Per-world override: `worlds/<id>/config.json` → `rag.embedding_provider`.

**Model assignments** — per-task provider chains (narrator, intent, referee, analyst, architect). Embedder row removed; use Embeddings section.

**Token budget** — history window, RAG caps, entity limits.

Restart API after code updates if new endpoints 404 (stale process on port 8000).

---

## 10. Studio — overview

Studio edits `library/` and `worlds/<id>/` JSON. Changes hot-reload into active sessions when flagged `studio_dirty` (reload from play menu).

Tabs: Characters, Personas, Worlds, Techniques, Items, Tracks.

---

## 11. Studio — characters

- One file per ID: `library/characters/<id>.json`
- World links: `worlds/<w>/characters/<id>.json` stub `{"_link": true}` or full override
- **YAML/Form** toggle next to Save
- Portrait upload, schema fields when world has `lore: true`

---

## 12. Studio — personas

Player-facing identity (`joh_persona`, etc.) — separate from NPC characters.

---

## 13. Studio — worlds

- `config.json` — mechanics, lore flags, links, NCE settings
- `world.json` — lore sections for NCE compile
- `nce_index.json` — compiled FTS index (rebuild after lore edits)
- Cover image, examples, dialogue JSONL

---

## 14. Studio — techniques

Library: `library/techniques.json`. World patches: `worlds/<id>/techniques.json`. Grant via character `base_techniques`.

---

## 15. Studio — items

Library: `library/items.json`. Link to worlds/characters. Inventory uses item IDs.

---

## 16. Studio — music tracks

`library/tracks/` and per-world `tracks/`. Link in world `config.json`.

---

## 17. Importing SillyTavern cards

- **PNG card** — Home/Studio import → `/api/import/card`
- **JSON** — `/api/import/preview` then save
- **Plain text** — Welcome flow `/api/import/plaintext`

---

## 18. Hard rules

Always-on constraints in rules DB — referee validates before narration. Distinct from lore (setting truth). Author in Studio rules panel or API.

---

## 19. How a turn works (step by step)

1. **Preflight** — slash command? → panels only (early exit).
2. **Combat math** — technique costs, energy deduction.
3. **Referee** — hard rules LLM check (skippable).
4. **Intent** — NPC decisions JSON (skippable).
5. **Sync math** — push HP/state to DB before narration.
6. **Narration** — `build_prompt` + narrator LLM.
7. **Post-turn** — parse SYS_COMMANDs, analyst extract/commit, event log, panels.

Open **Diagnostics** after a turn to see which stages ran and which prompt blocks were injected.

---

## 20. Files on disk

| Path | Purpose |
|------|---------|
| `.env` | API keys (gitignored) |
| `engine.db` | Memory graph, model settings, embeddings |
| `sessions.db` | Saved games, FTS turn search |
| `library/` | Global characters, techniques, items |
| `worlds/<id>/` | Per-world config, lore, links |

---

## 21. Power user: world config.json

Key fields (see `docs/TECHNICAL_GUIDE.md` for full reference):

- `mechanics` / `lore` — gate technique vs schema injection
- `system_math` — HP/energy stat names, tiers
- `nce` — `enabled`, `scan_depth`, `decay_rate`, `max_token_budget`
- `rag` — `embedding_provider`, `embedding_model` (overrides Settings)
- `techniques` / `items` / `tracks` — ID lists linking library

---

## 22. Troubleshooting

| Problem | Fix |
|---------|-----|
| Settings embedding 404 | Restart API; kill stale process on :8000 |
| `npm run api exited with code 1` | Port 8000 in use |
| Ollama embeddings fail | Start Ollama or switch Embeddings to OpenAI/Gemini in Settings |
| Narrator uses wrong local model | Known bug — Ollama hardcodes qwen2.5:7b |
| Analyst revert fails in dev | Known bug — relative URL; use production build or fix pending |
| Memory seems empty | Known bug — session event logging gated on numeric id |
| Gemini 503 / rate limit | Retry or switch narrator fallback in Settings |

---

## 23. Glossary

| Term | Meaning |
|------|---------|
| NCE | Narrative Context Engine — compiled lore FTS |
| Lane M | Technique retrieval (BM25) |
| Lane B | Episodic/session memory |
| Lane R | Referenced entities (off-scene blurbs) |
| Analyst | Post-turn fact extractor |
| Referee | Pre-narration rules checker |
| Character DM | 1:1 sandbox session |

---

*For authoring quality, see `docs/AUTHORING_GUIDE.md`. For developers, see `docs/TECHNICAL_GUIDE.md`.*
