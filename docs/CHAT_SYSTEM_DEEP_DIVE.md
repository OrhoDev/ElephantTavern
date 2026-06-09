# ElephantTavern Chat System Deep Dive

This document is the technical map of ElephantTavern's chat stack as implemented in the current codebase.
It covers:

- end-to-end turn lifecycle
- API behavior and streaming protocol
- pipeline stages and skip logic
- prompt construction and budgeting
- retrieval, memory, and database design
- analyst flow and state mutation
- regeneration / drafts
- diagnostics and observability
- frontend orchestration and state model

If you want to understand how "a user message becomes final narration plus durable state updates", this is the reference.

---

## 1) High-level architecture

ElephantTavern is built as:

- **Backend API**: FastAPI (`api.py`)
- **Turn orchestrator**: `engine/pipeline.py` (`TurnPipeline`)
- **Prompt assembler**: `engine/context.py`
- **Provider abstraction**: `engine/llm_router.py` + provider adapters (`engine_groq.py`, `engine_openai.py`, `engine_anthropic.py`, `engine_local.py`)
- **Session persistence**: `engine/session_store.py` (SQLite + FTS5)
- **Deterministic memory graph**: `engine/memory_store.py` (SQLite entities/attributes/relations/events/etc.)
- **Post-narration interpretation**: `engine/analyst.py`
- **Frontend state manager**: `frontend/src/hooks/useChatState.js`

Core design principle:

- **Narration quality from LLM context**
- **Simulation truth from database state**

---

## 2) Runtime lifecycle from startup to first turn

On backend startup (`api.py`):

1. Legacy save migration runs (`engine/db_migration.py` + JSON import into SQLite)
2. Memory schema is ensured (`memory_store.ensure_memory_schema`)
3. Key/backend readiness is checked
4. Library migration and character migration run
5. Security headers middleware + CORS are configured

Global runtime store:

- `GAME_SESSION` holds current active chat runtime in-memory (single-player local model)
- `GLOBAL_STATUS` holds service status signals

---

## 3) Main API turn path

Primary endpoint: `POST /api/turn` in `api.py`.

Flow:

1. Guard: game must be initialized (`GAME_SESSION["context"]` exists)
2. If Studio edited data on disk, runtime can be hot-reloaded
3. UI prefs are synced into runtime context
4. Pre-turn context snapshot is captured for draft/runtime recovery
5. `TurnPipeline` is invoked:
   - streaming mode (`run_stream`) or non-stream (`run`)
6. After final pipeline output, `_finalize_turn_and_get_payload`:
   - appends turn entry to turn log
   - creates runtime snapshot
   - autosaves session
   - returns public payload

### Streaming protocol

In stream mode, backend sends newline-delimited JSON objects:

- `meta`
- `chunk` (narration text deltas)
- `final`
- `sync_complete` (normalized finalized payload after save/sync)

Frontend consumes these line-by-line and upgrades provisional turn state into final persisted state.

---

## 4) Turn pipeline stages (`engine/pipeline.py`)

`TurnPipeline` owns a `TurnContextState` dataclass with:

- input/context/sampling
- tokens counters
- intermediate decisions/verdicts/prompts/raw outputs
- diagnostics/panels/events/final result

### Stage order (conceptual)

1. **Preflight command handling**
   - slash commands can early-exit before narration
2. **Combat/mechanics pre-check**
   - technique permission, cooldown, energy, status blockers
3. **Fast-path classification**
   - short pure-dialogue messages may skip heavy stages
4. **Referee validation stage**
   - hard-rule validation; can block turn
5. **Decision stage (NPC intent)**
   - generates structured NPC action plan JSON
6. **Sync mechanical state to DB**
   - push in-memory changes before narration prompt assembly
7. **Narration stage**
   - prompt build + LLM call
8. **Post-processing**
   - parse XML sections
   - execute `[SYS_COMMAND]` commands
   - update scene/world/turn counters
9. **Analyst stage**
   - classifies/extracts/validates state changes from message+narration
10. **Agenda + memory + save**
    - agenda ticks, memory sync, final turn payload

### Skip logic

The pipeline intentionally gates expensive calls:

- **Analyst skip** when classifier says non-state-relevant with high confidence
- **Referee skip** when:
  - token economy says skip validation LLM, or
  - no hard rules/world rules meaningful, or
  - classifier marks pure dialogue high confidence
- **Intent skip** when:
  - no active NPCs, or
  - RP style is social/slice/romance/casual/drama

This is a major token and latency control lever.

---

## 5) Prompt system internals (`engine/context.py`)

Prompt construction is explicit and tag-structured.

### 5.1 System prompt

`compile_system_prompt(tier, user_char, economy)` builds either:

- dual protocol (combat + social, active protocol selected), or
- compact protocol (single active protocol)

It uses a **session-stable in-memory cache**:

- `_SYSTEM_PROMPT_CACHE[(tier, user_char_lower, compact_flag)]`

### 5.2 User prompt manifest and blocks

`build_prompt(...)` creates a large structured prompt with deterministic ordering.

Key sections include:

- `<context_manifest>`
- static world state (NCE/world rules)
- deterministic entity state block
- active relations block
- `<active_entities>` (character cards, inventory, techniques, voice examples/anchors)
- `<logic_constraints>` (mechanics/technique constraints)
- `<memory_context>` (episodic retrieval)
- `<recall_context>` (session FTS5 on-demand recall)
- `<immediate_lore>`
- `<session_snapshot>`
- `<history>` (sliding window)
- `<turn_frame>` including `<user_action>` and optional `<resolved_npc_actions>`
- optional `<ensemble_examples>`

### 5.3 Character profile injection

Character blocks are split full/pruned by turn logic.

Recent optimization behavior:

- full example dialogue on turn 0 or when a character has not spoken recently
- compact single-line **voice anchor** for recently active speakers

This keeps style consistency without constant heavy dialogue exemplars.

### 5.4 Retrieval lanes

Prompt builder runs multiple retrieval lanes:

- **Mechanics lane**: technique retrieval
- **Memory lane**: session retrieval via memory subsystem
- **Canon lane**: NCE lore context + fallbacks
- **Dialogue bank lane**: ensemble style examples

Each lane is budget-constrained and emits diagnostics.

### 5.5 Token economy + budgets

Token economy presets:

- `off`
- `moderate`
- `aggressive`

Resolved via `resolve_token_economy`.

`apply_token_budget` can trim:

- history window
- active entities
- retrieval caps

`engine/prompt_budget.py` waterfall budgeting:

- Tier 1 fixed scaffolding
- Tier 2 dialogue reservation
- Tier 3 dynamic split (techniques/NCE/memory)

Accurate token estimation helper exists:

- `estimate_tokens(...)` uses `tiktoken` (`cl100k_base`) when present
- falls back gracefully when unavailable

---

## 6) LLM router and provider dispatch (`engine/llm_router.py`)

All stages call router by task key (`narrator`, `intent`, `referee`, `analyst`, etc.).

Router responsibilities:

- load routing chain from model config
- availability checks by provider
- fallback on failures
- standardized return tuple:
  - `(content, prompt_tokens, completion_tokens, status)`

Provider specifics:

- Groq/OpenAI/Anthropic/Ollama via provider adapter modules
- stream and non-stream variants

Anthropic caching support:

- system payload supports cacheable content blocks (`cache_control`)
- cache telemetry can be propagated through `status` and surfaced in diagnostics

---

## 7) Session persistence database (`engine/session_store.py`)

File-backed SQLite:

- `saves/engine.db`

Main tables:

- `save_sessions` (session root payload)
- `sessions` (legacy compatibility mirror)
- `session_turns` (normalized turn rows)
- `turns_fts` (FTS5 index over user+narration body)
- `narration_feedback`

Important behaviors:

- WAL mode enabled
- schema repair logic for old mixed schemas
- FTS integrity repair/rebuild support
- persist path stores incremental new turn rows + full session metadata

### Search capabilities

- `search_turns(query, limit)` global FTS search
- `search_session_turns(session_id, query, limit)` session-scoped FTS recall

This powers on-demand historical recall without stuffing full history into prompt.

---

## 8) Deterministic memory database (`engine/memory_store.py`)

This is the simulation truth graph and event ledger.

Major tables:

- `entities`
- `attributes` (versioned via `superseded_by`)
- `relations` (versioned via `superseded_by`)
- `agendas`
- `voices`
- `relationship_memos`
- `scene_summaries`
- `events`
- `events_fts`
- `event_embeddings`
- `rules`
- `memory_sessions`
- `world_clock`
- `snapshots`

Key properties:

- append/supersede model for mutable facts
- deterministic read path for "current" state (`superseded_by IS NULL`)
- optional sqlite-vec support
- world clock integration

Recent safety/recovery support:

- analyst revert operations for attributes/relations are supported through API tooling

---

## 9) Analyst pipeline (`engine/analyst.py`)

Analyst runs after narration (unless skipped) and attempts to convert narrative text into state updates.

Stages:

1. **Classifier**
   - state-relevant or not
2. **Extractor**
   - emits attribute/relation candidates with confidence
3. **Validator**
   - clean / contradiction / ambiguous against current DB state
4. **Commit**
   - bulk write accepted changes to DB

Outputs:

- extraction result objects with commit flags and warnings
- diagnostics payload
- event log entry in memory DB

Confidence routing:

- high confidence: auto-commit
- mid confidence: commit with warning/flag
- low confidence: reject/flag

---

## 10) Regeneration and drafts

ElephantTavern does not treat a turn as single immutable text only.
It supports multi-draft turn states.

Endpoints:

- `POST /api/turn/regenerate`
- `POST /api/turn/patch_latest`

Regenerate flow:

- only latest turn is regeneratable
- runtime seed context from pre-turn snapshot
- sampling perturbation (seed/temp/top_p/frequency/presence)
- new draft appended to latest turn
- active draft index switched

Frontend and backend both normalize turns so active draft fields project into top-level display fields.

---

## 11) Frontend orchestration (`useChatState.js`)

`useChatState` is the simulation state owner for UI.

State includes:

- turns / turn log / diagnostics
- characters / scene / world state
- turn count / chrono / session prefs
- global inventory
- saved sessions / session id

Turn submit behavior:

- sends `/api/turn` with `stream: true`
- processes line-delimited events
- creates provisional turn on `meta`
- appends narration on `chunk`
- commits normalized final turn on `sync_complete`
- updates all mirrored state slices

It also handles:

- blocked turns
- command-mode turns
- smart music mood switching
- session list refresh when session id appears

---

## 12) Command system and mechanics coupling

Slash command handling (in `engine/chat.py` and pipeline command stage):

- can mutate state directly
- can bypass narration stage for command-only actions
- command outputs become system panels

Narration may emit `[SYS_COMMAND: ...]` directives.
Pipeline parses and executes these commands post-response, then sanitizes narration output.

This creates a loop:

- LLM narration suggests mechanics
- deterministic command handlers enforce mechanics

---

## 13) Diagnostics model

Diagnostics are first-class and returned with turns.
They include:

- stage decisions and skips
- prompts and parsed prompt blocks
- retrieval debug (techniques, memory, NCE, dialogue bank)
- token totals (turn/session)
- classifier/referee outputs
- analyst pipeline outputs
- cache telemetry (where provided by provider adapter)

Frontend diagnostics drawer reads these structures directly.

---

## 14) Data consistency guarantees (current behavior)

What is strongly enforced:

- hard rules can block illegal actions before narration
- deterministic DB state is available in prompt each turn
- inventory/appearance gear lock instruction reduces hallucinated props
- narration history is windowed, but DB + retrieval rehydrate context

What is probabilistic:

- analyst extraction correctness (mitigated by validation + confidence tiers + manual revert)
- provider prompt-cache hit rates (time-window/provider-dependent)

---

## 15) Performance and cost controls

Current control knobs:

- stage skipping (analyst/referee/intent)
- compact system prompt mode
- sliding history windows
- waterfall lane budgets
- retrieval top-k caps
- dialogue bank caps
- voice anchor compaction
- session-stable system prompt caching
- provider-side cache primitives (where supported)

This stack is designed to preserve narrative continuity while keeping prompt size bounded.

---

## 16) Practical debugging checklist

When a turn "feels wrong", inspect in this order:

1. `/api/health` backend availability and model backend selection
2. diagnostics:
   - referee skip/verdict
   - intent skip / decision prompt
   - narration prompt blocks
   - retrieval lanes and budgets
3. deterministic state in prompt:
   - `<active_entities>`
   - deterministic state block
   - `<history>` + `<recall_context>`
4. analyst output:
   - extracted changes, contradictions, commits
5. DB-level checks:
   - session turns + FTS hits
   - memory graph current attributes/relations

---

## 17) File map (core chat architecture)

- Backend/API:
  - `api.py`
- Turn orchestration:
  - `engine/pipeline.py`
  - `engine/chat.py`
- Prompting:
  - `engine/context.py`
  - `engine/prompt_budget.py`
- Routing/providers:
  - `engine/llm_router.py`
  - `engine/engine_groq.py`
  - `engine/engine_openai.py`
  - `engine/engine_anthropic.py`
  - `engine/engine_local.py`
- Persistence:
  - `engine/session_store.py`
  - `engine/memory_store.py`
- Analyst:
  - `engine/analyst.py`
- Frontend state:
  - `frontend/src/hooks/useChatState.js`
  - `frontend/src/components/play/PlayChatChrome.jsx`
  - `frontend/src/components/play/AnalystLogs.jsx`

---

## 18) Summary

ElephantTavern's chat stack is a hybrid system:

- **LLM for generative narration quality**
- **SQLite-backed deterministic memory for simulation truth**
- **explicit multi-stage pipeline for controllability**
- **structured prompt assembly with budgets and retrieval lanes**
- **diagnostics-heavy runtime for debugging and tuning**

It is not just "send history to model"; it is a staged simulation engine with narration on top.

