# ElephantTavern — Codebase Audit Report

**Audit date:** June 2026  
**Scope:** `api/`, `engine/`, `frontend/src/`, dependencies, configuration, user flows  
**Method:** Full file reads, cross-cutting traces, subagent-assisted review, code-path verification

---

## Executive Summary

ElephantTavern is a coherent rules-first RP engine: a FastAPI backend with a single in-memory `GAME_SESSION`, a seven-stage `TurnPipeline`, SQLite-backed state and memory, and a React Studio + play UI. The core narration loop works end-to-end for world play and Character DM sessions when cloud LLM keys are configured.

The audit found **several P0/P1 issues that undermine memory, local inference, and editing flows**, plus a large amount of **duplicate dead code in `api/__init__.py`** (~500 lines of repeated routes). Many gaps listed in `SYSTEM_ARCHITECTURE.md §27` are **outdated**: `prompt_budget.allocate()`, `_session_atmosphere_block`, `_narration_length_hint`, `<recall_context>`, and NCE `immediate_lore` are wired in `build_prompt` today. Remaining gaps include **NCE `nce_active` not persisted across save/load**, **Ollama ignoring routed models**, **frontend never using turn streaming**, and **session memory IDs never satisfying the integer `isdigit()` gate** used before `log_event`.

Security posture is acceptable for a localhost single-player tool (key management restricted to localhost), but Studio write endpoints inconsistently validate world slugs, and `api/__init__.py` contains hazardous duplicate route blocks.

Documentation in `docs/` partially lags the code (USER_GUIDE is a stub; §27 status table is stale). This audit produced updated guides in `docs/USER_GUIDE.md`, `docs/TECHNICAL_GUIDE.md`, `docs/AUTHORING_GUIDE.md`, plus `BUG_REPORT.md` and `REMEDIATION_PLAN.md`.

---

## Critical Issues (P0 — fix before any release)

### [BUG-CRASH] Slash-command preflight calls undefined `_stage_sync_math(tc)`
**File:** `engine/pipeline/__init__.py`, line 352  
**Severity:** P0  
**Description:** `_stage_preflight_commands` calls module-level `_stage_sync_math(tc)`, but only `async def _stage_sync_math(self)` exists on `TurnPipeline`. Any turn whose input starts with `/` should raise `NameError` before returning command panels.  
**Reproduction:** Start a session → send `/inv` or `/damage 10 Maki`.  
**Fix:** Replace with `await self._stage_sync_math()` or inline the sync logic; add a regression test for slash commands through `POST /api/turn`.

### [BUG-DATA] `memory_session_id` never passes `isdigit()` gate — episodic `log_event` skipped
**File:** `engine/pipeline/__init__.py`, lines 883–902; `api/__init__.py`, lines 1112, 2681, 3320; `engine/context/__init__.py`, line 386  
**Severity:** P0  
**Description:** `memory_session_id` is initialized as a UUID string. After autosave, `_autosave_game_session_turn_log` overwrites it with the SQLite **string** session key (e.g. `dm_abc123`). Post-turn `log_event` only runs when `_mem_sid.isdigit()` — which is never true for UUIDs or slug session IDs. Turn embeddings and event logging are silently skipped.  
**Reproduction:** Play 3+ turns with memory enabled → inspect `events` table or diagnostics embedding path.  
**Fix:** Introduce a stable integer `memory_graph_session_id` separate from UI session slug; or stop using `isdigit()` and map string session IDs to integer FKs consistently.

### [BUG-LOGIC] Ollama adapter hardcodes `qwen2.5:7b`, ignores routed model
**File:** `engine/engine_local.py`, lines 59, 112  
**Severity:** P0  
**Description:** `ask()` and `ask_stream()` set `"model": "qwen2.5:7b"` in the payload. The `model` kwarg from `llm_router` / `model_config` is never read. Settings UI assignments for Ollama tasks have no effect.  
**Reproduction:** Set classifier to `llama3.2:3b` in Settings → run turn with only Ollama configured → observe wrong model in Ollama logs.  
**Fix:** Use `kwargs.get("model")` or explicit parameter; fall back to config default.

### [BUG-LOGIC] `POST /api/turn/patch_latest` ignores `turn` — historical edits corrupt latest turn
**File:** `api/__init__.py`, lines 3048–3112 (live route); duplicate with correct logic at 3115+ (dead)  
**Severity:** P0  
**Description:** Frontend `patchTurnAt` sends `turn: N` for non-latest edits. The registered handler always patches `turn_log[-1]`. The correct per-turn implementation exists only in the **second** duplicate definition (dead code).  
**Reproduction:** Load session with 5 turns → edit turn 2 narration → latest turn changes instead.  
**Fix:** Delete duplicate routes; merge per-turn logic from line 3115+ into the live handler.

---

## High Priority Issues (P1)

### [BUG-SILENT] `AnalystLogs` revert uses relative URL — broken in Vite dev
**File:** `frontend/src/components/play/AnalystLogs.jsx`, line 111  
**Severity:** P1  
**Description:** `fetch('/api/memory/analyst/revert')` bypasses `API_BASE`. Vite has no proxy; request hits :5173 and 404s.  
**Fix:** Use `${API_BASE}/api/memory/analyst/revert`.

### [WIRING-GAP] Frontend never enables turn streaming
**File:** `frontend/src/hooks/useChatState.jsx`, line 291  
**Severity:** P1  
**Description:** API implements NDJSON streaming for `POST /api/turn` when `stream: true`. Frontend always sends `stream: false`.  
**Fix:** Optional: implement stream reader or document as intentional.

### [BUG-DATA] NCE `nce_active` updated in-memory but not persisted on save/load
**File:** `engine/context/__init__.py`, line 1546; `engine/session_store.py` (no `nce_active` field)  
**Severity:** P1  
**Description:** Salience/decay state advances each turn in `context["nce_active"]` but is not written to session metadata. Reloading a session resets activation graph.  
**Fix:** Include `nce_active` in `context_json` round-trip (already in context dict — verify load path preserves it) or explicit metadata field.

### [DEAD-CODE] ~21 duplicate API route registrations
**File:** `api/__init__.py`, lines 1531–2200, 368, 2338, 2388, 3282, 3115, 3750, 4984–5050  
**Severity:** P1  
**Description:** FastAPI uses first registration only. Second copies are dead; one duplicate removes localhost guard on `backfill-embeddings`; another has the correct `patch_latest` logic.  
**Fix:** Delete duplicate blocks; single source per route.

### [COMPAT] `tenacity` used but not in `requirements.txt`
**File:** `engine/engine_local.py`, `engine/engine_groq.py`  
**Severity:** P1  
**Description:** Fresh venv install may fail on import.  
**Fix:** Add `tenacity` to `requirements.txt`.

### [BUG-LOGIC] `DeploymentPanel` resets `systems` without Lane R keys
**File:** `frontend/src/home/DeploymentPanel.jsx`, lines 88–97  
**Severity:** P1  
**Description:** On mode/world change, `referenced_entities` and `referenced_entities_semantic` drop from state → checkboxes show disabled.  
**Fix:** Include full default `systems` object in reset.

### [SECURITY] Inconsistent world slug validation on Studio writes
**File:** `api/__init__.py`, multiple `POST /api/studio/world/*` handlers  
**Severity:** P1  
**Description:** Some endpoints call `_validate_world_slug()`; others only `strip().lower()` + `world_exists()`.  
**Fix:** Centralize slug validation on all disk-writing routes.

### [RACE] `GAME_SESSION` mutated without locks during async turns
**File:** `api/__init__.py`, `engine/pipeline/__init__.py`  
**Severity:** P1  
**Description:** Concurrent prefs updates, analyst background thread, and `POST /api/reset` during streaming can corrupt `turn_log` or detach context.  
**Fix:** Per-session asyncio lock or queue turns.

---

## Medium Priority Issues (P2)

### [BUG-SILENT] `loadSession` swallows errors — no user feedback
**File:** `frontend/src/hooks/useChatState.jsx`, lines 329–369

### [BUG-SILENT] `prompt_budget.allocate()` fails open
**File:** `engine/context/__init__.py`, lines 1378–1379  
**Description:** `allocate()` is called, but exceptions set `waterfall = None` with no diagnostic.

### [LOOSE-THREAD] `classifier` task in Settings unused; analyst runs own classifier
**File:** `engine/analyst.py`, `engine/model_config.py`  
**Description:** Settings `classifier` chain is not used by `run_classifier` path (uses `analyst` route). `summarizer` task has no caller.

### [BUG-LOGIC] `MangaPage` hardcodes chapter size 20
**File:** `frontend/src/components/MangaPage.jsx`, lines 32–33

### [UX-BUG] Init double-submit can leave `loading` stuck
**File:** `frontend/src/hooks/useChatState.jsx`, lines 398–537

### [PERF] `api/__init__.py` is 5000+ lines — reload and maintainability cost
**File:** `api/__init__.py`

### [BUG-SILENT] Embedding failures logged but not surfaced in UI
**File:** Terminal shows Ollama connection refused during turns; Settings has no embedder health indicator beyond key test.

### [DEAD-CODE] Legacy setup routes in `App.jsx` collapsed to `home` but JSX remains
**File:** `frontend/src/App.jsx`, lines 297–302, 1059–1145

---

## Low Priority / Polish (P3)

### [UX-BUG] `setShowCommandHelp` write-only state never read
**File:** `frontend/src/App.jsx`, line 410

### [UX-BUG] `rpStyle` passed in hook but never from `App.jsx`
**File:** `hooks/useChatState.jsx`, `App.jsx`

### [UX-BUG] Analyst confidence `NaN%` when missing
**File:** `frontend/src/components/play/AnalystLogs.jsx`, line 157

### [DEAD-CODE] Duplicate `from engine import authoring` import
**File:** `api/__init__.py`, lines 69–70

### [LOOSE-THREAD] `studio_analyst.py` also hardcodes `qwen2.5:7b`
**File:** `engine/studio_analyst.py`, line 60

### [PERF] Unbounded `api_status` polling from play screen
**File:** Multiple components poll `/api/api_status` every few seconds

---

## Wiring Gaps — Status and Priority

| # | Gap (from §27) | Verified status (June 2026) | User impact | Effort | Priority |
|---|----------------|----------------------------|-------------|--------|----------|
| 1 | NCE `nce_active` decay persistence | **Still open** — in RAM only across save/load | Lore activation resets mid-campaign | S | P1 |
| 2 | `prompt_budget.allocate()` | **Wired** in `build_prompt`; fails silently on error | Budget may not apply if `_load_budget()` throws | S | P2 |
| 3 | `<recall_context>` empty | **Wired** when FTS recall hits exist | Empty when session id not digit / no hits | M | P2 |
| 4 | `_session_atmosphere_block` | **Wired** at line 1736, injected 1766 | Works when session prefs set | — | Closed |
| 5 | `_narration_length_hint` | **Wired** at line 1737, injected 1793 | Works | — | Closed |
| 6 | `classifier` / `summarizer` Settings tasks | **Partial** — classifier runs inside analyst, not Settings task; summarizer unused | Misleading Settings rows | M | P3 |
| 7 | Ollama routed model | **Still open** — hardcoded `qwen2.5:7b` | Local inference ignores Settings | S | P0 |
| 8 | `/api/turn` streaming | **Backend wired**; frontend sends `stream: false` | No live token stream in UI | M | P2 |
| 9 | NCE `immediate_block` | **Wired** as `<immediate_lore>` when NCE returns content | Empty if NCE off / no hits | — | Closed |

---

## Feature Completeness Assessment

| Area | Status | Notes |
|------|--------|-------|
| Turn pipeline (7 stages) | **Functional** | Slash preflight crash bug |
| World play + Character DM | **Functional** | DM sets `memory_isolated` in API init |
| Studio authoring | **Functional** | YAML convert endpoints exist |
| NCE compile + inject | **Functional** | Decay persistence weak |
| Lane M techniques | **Functional** | BM25 + permission gate |
| Lane B memory | **Degraded** | Session ID / isdigit gate breaks logging |
| Lane R referenced entities | **Functional** | Deploy toggles in UI |
| Analyst extract/commit | **Functional** | Revert broken in dev |
| Hard rules / referee | **Functional** | Skips when no rules |
| Session save/load/export | **Functional** | Patch historical turns broken |
| Model Settings + embeddings | **Functional** | Requires API restart after code deploy |
| SillyTavern import | **Functional** | PNG + JSON paths |
| Streaming narration | **Backend only** | Not used in UI |

---

## Dependency Health

### Python (`requirements.txt`)
| Package | Used | Notes |
|---------|------|-------|
| fastapi, uvicorn, pydantic | Yes | Core API |
| python-dotenv | Yes | `engine/keys.py` |
| requests | Yes | Ollama, legacy embed |
| httpx | Yes | OpenAI/Gemini embeddings |
| PyYAML, ruamel.yaml | Yes | Studio YAML mode |
| sqlite-vec | Yes | Vector memory |
| tiktoken | Yes | Token counting |
| google-genai | Yes | Gemini provider |
| **tenacity** | **Yes, missing from requirements** | groq + local retry |

### Node (`package.json` + `frontend/package.json`)
| Package | Used | Notes |
|---------|------|-------|
| concurrently | Yes | `npm start` |
| react, vite, tailwind | Yes | Frontend |
| @xyflow/react | Yes | WorldWebGraph |
| @phosphor-icons/react | Listed in root and frontend | Icons |

No version conflicts observed. Python 3.13 runs in developer environment; docs recommend 3.11+.

---

## Security Assessment

| Finding | Severity | Status |
|---------|----------|--------|
| API keys in `.env`, masked in UI | OK | Not logged in diagnostics |
| Key management localhost-only | OK | `_require_localhost` |
| CORS allowlist (5173, 5174, 8080) | OK | Not wildcard |
| No auth on destructive endpoints | By design | Local single-player |
| World slug validation gaps | Medium | See P1 |
| `GET /api/studio/portrait` skips `char_id` validation | Low | Depends on `find_portrait_path` |
| Duplicate admin route without guard | Low | Dead code today |

---

## Performance Hotspots

1. **Large monolithic `api/__init__.py`** — slow uvicorn reload on Windows  
2. **`/api/api_status` polling** — high request volume during play  
3. **Lane R semantic fallback** — lazy embed (fixed from eager precompute)  
4. **Background analyst thread + embedding thread** — unbounded per turn  
5. **FTS + hybrid retrieval** — acceptable; waterfall caps help when `allocate()` succeeds  

---

## Repository Structure Notes (vs §2 map)

**Expected:** `api/`, `engine/`, `frontend/`, `library/`, `worlds/`, `docs/`, `tests/`  
**Also present:** Many `worlds/dm_*` sandbox folders (runtime), `system_prompts.json`, `icon.png`, duplicate path separators from Windows (`engine\` vs `engine/`)  
**Orphan / legacy:** `docs/guide.md`, `docs/CHAT_SYSTEM_DEEP_DIVE.md` (partially stale), `tests/hard_test_scenario.py`  
**Tests:** 30+ test modules — good coverage for analyst, embedding, character storage, NCE recall  

---

*End of audit report. See `BUG_REPORT.md` for actionable bug IDs and `REMEDIATION_PLAN.md` for fix ordering.*
