# ElephantTavern - Technical Systems Guide

Deep reference for debugging and extending ElephantTavern. **Code is truth.**

---

## 1. Architecture overview

### Design principles
- **Narration from LLM; simulation truth from SQLite + JSON.**
- Single-player local: one `GAME_SESSION` dict in `api/__init__.py`.
- Turn orchestration in `engine/pipeline/__init__.py` (`TurnPipeline`).
- Prompt assembly in `engine/context/__init__.py` (`build_prompt`, `compile_system_prompt`).

### Component map
```
Browser (React, :5173)
    ↕ REST
FastAPI (api/__init__.py, :8000)
    ↕
TurnPipeline → llm_router → providers (anthropic/openai/groq/gemini/ollama)
    ↕
StateManager → memory_store + session_store + NCE + retrieval lanes
```

### Data flow (one turn)
```
POST /api/turn { user_input, stream? }
  → TurnPipeline.run()
  → preflight (/ commands) | combat math | referee | intent | sync_math
  → build_prompt() → narrator LLM
  → post_turn: parse, analyst, log_event, panels
  → sync_complete JSON to UI
```

---

## 2. Turn pipeline - complete reference

### Stage order
| # | Stage | Skippable | Notes |
|---|-------|-----------|-------|
| 0 | Preflight slash commands | - | Early exit panels |
| 1 | Combat math | - | Technique costs |
| 2 | Referee (`hard_rules`) | `systems.rules_validation` off or no rules | INVALID_RULE blocks |
| 3 | Intent (NPC JSON) | No NPCs or `npc_intent` off | |
| 4 | Sync math | - | `push_state_to_db` before narration |
| 5 | Narrator | Never | Main LLM call |
| 6 | Post-turn sync | Analyst skippable | Extract, commit, agendas |

### Skip predicates (representative)
- **Referee:** no active rules → skip
- **Intent:** `_should_skip_intent` - no scene NPCs
- **Analyst:** classifier confidence, `systems.analyst` off, fast-path dialogue

### Diagnostic keys (per stage)
`diagnostics.llm_stages`, `referee_skip`, `intent_skip`, `analyst_pipeline`, `classifier`, `fast_path`, `systems`, `prompt_blocks`, `referenced_entities`, `agenda_tick`

---

## 3. Prompt system

### System prompt (`compile_system_prompt`)
Kernel laws, message format, protocols from `engine/prompts/library.yaml`.

### User prompt injection order (`build_prompt`)
Manifest → `[1] STATIC WORLD STATE` → `[2] DYNAMIC ENTITY STATE` → `[3] ACTIVE RELATIONS` → `<active_entities>` → Lane R → `<logic_constraints>` (techniques) → `<memory_context>` → `<recall_context>` → `<immediate_lore>` → `<session_snapshot>` → atmosphere → chrono → inventory → feedback → `<history>` → `<turn_frame>` → dialogue examples → directives.

### Character blocks
`_char_to_narrator_block` - full vs pruned by `token_economy.always_pruned_character_profiles`.

### Token economy presets
Applied via `apply_token_budget` before assembly - trims history, RAG, dialogue, character fields.

### Waterfall budgeting
`prompt_budget.allocate()` **is called** in `build_prompt` when budget loads; failures set `waterfall=None` silently.

> **Note:** `reallocate_unused()` is not invoked after lane consumption.

---

## 4. Retrieval lanes

| Lane | Module | Prompt tag | Gating |
|------|--------|------------|--------|
| A - NCE | `engine/nce/` | `[1]` + `<immediate_lore>` | `nce.enabled`, activation keywords |
| M - Techniques | `technique_retrieval.py` | `<logic_constraints>` | PC allowed techniques |
| B - Memory | `memory_retrieval.py` | `<memory_context>` | session id, embeddings |
| R - Referenced entities | `referenced_entities.py` | `<referenced_entities>` | deploy toggles |
| Dialogue | `dialogue_bank.py` | `<ensemble_examples>` | participants, tier |

**Recall:** `<recall_context>` filled from `search_session_turns` when hits exist.

---

## 5. LLM routing

- Config: `engine/model_config.py` - defaults + SQLite overrides (`model_config` table).
- Router: `engine/llm_router.py` - `ask_sync`, fallback chain, provider probe.
- Tasks: classifier, analyst, referee, intent, narrator, architect, summarizer, embedder.
- **Classifier/summarizer Settings rows:** classifier runs inside analyst; summarizer unused.
- **Ollama:** `engine_local.py` uses the routed `model` from Settings (fallback `llama3.1:8b`).

### Embeddings (`engine/embedding.py`)
Global Settings + per-world `rag.*`. Providers: auto, openai, gemini, ollama.

---

## 6. Memory and state databases

### memory_store.py
Entities, attributes, relations, events, rules, vectors (`sqlite-vec`). Append/supersede for mutable facts.

### session_store.py
`save_sessions`, FTS5 `turns_fts`, WAL mode, branch metadata.

### Analyst pipeline (`engine/analyst.py`)
Classifier → extractor → validator → commit. Revert via `/api/memory/analyst/revert`.

Episodic rows use stable integer `memory_event_id` (CRC32 of `memory_session_id` when slug/UUID) via `resolve_memory_event_id()`.

---

## 7. Narration tiers and protocols

Tier heuristic in `build_prompt` - combat vs downtime affects dialogue bank state and examples.

---

## 8. Character DM mode

- `engine/dm_sandbox.py` provisions `worlds/dm_<hash>/`.
- API sets `memory_isolated=True` on init.
- Default `systems`: inventory, techniques, rules_validation **on** (deploy can disable).
- Analyst **sandbox-only** mode for lore promotion (runs; does not write to shared world memory).
- `{{user}}`/`{{char}}` expanded at bootstrap (`authoring.py`), not each turn.

---

## 9. Persona world instances

- **Provision:** `POST /api/studio/persona/provision` → `worlds/<w>/characters/<persona_id>.json` with `_link` + `_patch`.
- **List:** `GET /api/studio/world/{world_id}/persona-instances`.
- **Save (split):** `POST /api/studio/character/save` with world context + `type: persona` → mind → library, mechanics → patch (`library_manager.save_studio_character`).
- **One persona per world** enforced at provision.
- **Studio UI:** World → **Your persona in this world** → CharacterEditor with **EditingContextSelect** (no separate instance editor).
- **Legacy:** `POST /api/studio/world/player-template` writes `config.player_template` but provisioning no longer reads it.

---

## 10. NCE

- Source: `world.json` sections.
- Compile: Studio → `nce_index.json`.
- Runtime: `NceEngine.run_turn` - activation, decay, graph expansion.
- **`nce_active`:** updated in context each turn; persisted in `context_json` on save/load. Rewind/branch restore from per-turn `_runtime` snapshots (also persisted in `turn_log_json`).

---

## 11. Hard rules and referee

`engine/hard_rules.py` - compose prompt, parse VALID / INVALID_RULE / CAUTION.

---

## 12. Token economy and budgeting

Presets: Off / Moderate / Aggressive. `apply_token_budget()` trims fields. Waterfall caps technique/NCE/memory/dialogue shares when `allocate()` succeeds.

---

## 13. Session initialization

### World play
`POST /api/init` → StateManager bootstrap → context dict → optional bootstrap turn.

### Character DM
Sandbox world + target character fork + `memory_isolated`.

### systems toggles (defaults)

**World play:** `inventory`, `techniques`, `npc_intent`, `rules_validation`, `analyst`, `memory`, `referenced_entities` on.

**Character DM:** same mechanics defaults **on**; `referenced_entities` off; `memory_isolated` true; analyst runs sandbox-only.

---

## 14. Configuration layers

| Layer | Location |
|-------|----------|
| API keys | `.env` - see `.env.example` |
| Model routing | SQLite `model_config` |
| Token budget | SQLite `model_config` task=`budget` |
| Embeddings | SQLite task=`embedding` + world `rag` |
| World | `worlds/<id>/config.json` |
| Session overrides | `context.inference`, `groq_api_key_override` |

### .env variables
`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `OLLAMA_BASE_URL`

---

## 15. Diagnostics and observability

**UI:** Play → Diagnostics drawer (`AnalystLogs.jsx`).

**Debugging a bad turn:**
1. Check `llm_stages` - which LLM calls ran?
2. Check `prompt_blocks` sizes - what was injected?
3. Check `systems` - toggles match Deploy?
4. Check API terminal for provider errors.
5. Check `referenced_entities` / `memory_context` empty reasons.

---

## 16. Studio API reference

Prefix: `/api/studio/`. Key endpoints:
- `GET /world/{id}` - full world bundle
- `POST /world/save`, `/world/config`, `/world/schema`
- `POST /character/save`, `/character/link`, `/character/unlink`, `/character/promote`
- `POST /persona/provision` - ensure persona world instance (one per world)
- `GET /world/{id}/persona-instances` - list persona in world
- `POST /portrait`, `GET /portrait`
- `POST /world/player-template` - **legacy** (writes config only; not used by provisioning)

Errors: 400 validation, 404 missing world/character.

---

## 17. Data file formats

See `docs/AUTHORING_GUIDE.md` §10 and `DATA_GUIDE.md` for field-level detail.

| File | Role |
|------|------|
| `library/characters/<id>.json` | Canonical character |
| `worlds/<id>/config.json` | World config + links |
| `worlds/<id>/world.json` | Lore source |
| `worlds/<id>/nce_index.json` | Compiled NCE |
| `library/techniques.json` | Technique defs |
| `dialogue_exchanges.jsonl` | Few-shot dialogue |

---

## 18. Extending ElephantTavern

### New LLM provider
1. Add engine module (`engine/engine_<name>.py`).
2. Register in `llm_router.py` provider map.
3. Add to `model_config.DEFAULT_ROUTING` and Settings UI `ALLOWED_PROVIDERS`.
4. Add key to `engine/keys.py` MANAGED_KEYS + provider test.

### New slash command
1. `handle_command` in `engine/chat.py`.
2. `slashCommands` array in `App.jsx`.
3. Document in USER_GUIDE §7.

### New prompt block
1. Build block in `build_prompt`.
2. Add to `PROMPT_BLOCK_LABELS` in `AnalystLogs.jsx`.
3. Test with diagnostics.

---

*For open issues, check `tests/` and diagnostics on a live turn before changing engine code.*
