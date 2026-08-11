# ElephantTavern — Technical Guide

This guide covers debugging, extending the engine, LLM routing, the Analyst pipeline, and the pipeline architecture.

---

## 1. Engine Core & Turn Pipeline

The core logic for a single simulation turn lives in `engine/pipeline/__init__.py`. 
ElephantTavern uses a 7-stage sequential pipeline (`TurnPipeline`) orchestrated by `execute_turn()`:

1. **`_stage_parse_command`**: Intercepts `/` commands (e.g., `/damage`, `/spawn`, `/save`) for immediate execution, bypassing LLM stages.
2. **`_stage_llm_referee`**: (If `systems.hard_rules` is enabled) The Referee LLM evaluates if the player's action violates the world's physical/magical constraints (`hard_rules.py`). Output is a pass/fail/counter decision.
3. **`_stage_llm_decision`**: (If NPCs are present) The Intent LLM determines the physical and rhetorical actions of all NPCs in the scene using `build_decision_prompt` in `context.runtime`.
4. **`_stage_sync_math`**: Applies deterministic rules such as checking cooldowns, deducting resource costs (HP/Energy), and setting conditions like "Incapacitated" (`sync_incapacitation_from_hp`).
5. **`_stage_llm_narration`**: The Narrator LLM generates the final prose. It combines static world state, dynamic DB state, NCE context, retrieval (RAG/Memory), NPC intent, and user action into one large prompt (`build_prompt`).
6. **`_stage_post_turn_sync`**: Advances the world clock, executes post-narration proximity checks, logs the event to the DB, and commits the updated session context.
7. **`_stage_analyst_dispatch`**: Dispatches the Analyst pipeline asynchronously (via `execute_analyst_pipeline` on a background thread) to extract long-term memory facts from the new narration.

**Debugging the Pipeline:**
Check the `diagnostics` object returned by `execute_turn()`. It contains token usage, duration, and LLM output strings for each pipeline stage.

---

## 2. The Analyst Pipeline

The Analyst (`engine/analyst.py`) maintains the simulation's "truth" by extracting facts from the narration and injecting them into the SQLite database (`engine/memory_store.py`).

1. **Extraction**: An LLM parses the narrator's prose into JSON objects representing attributes, relations, milestones, and status effects.
2. **Validation**: The extracted facts are validated against the current database state by a Validator LLM (checking for contradictions). Note: By default, the `relation` type bypasses the validator to save time.
3. **Commit**: Validated extractions are committed to `attributes`, `relations`, and `events` tables in SQLite.

**Threading & Concurrency:**
The Analyst runs via `ThreadPoolExecutor` (5 workers max).
*Warning*: `validate_extraction` appends to list structures inside this pool. While thread-safe due to the GIL, output ordering in logs may be non-deterministic.

---

## 3. LLM Routing & Adapters

All LLM calls funnel through `engine/llm_router.py`. The router uses a task-based `ModelAssignment` configuration (`model_config.py`).

**Supported Providers:**
* `openai`
* `anthropic`
* `gemini`
* `groq`
* `ollama` (Local)

**Adding a new provider:**
1. Create `engine/engine_newprovider.py`.
2. Implement `ask(prompt, system, ...)` and `ask_stream(prompt, system, ...)`.
3. Add a branch in `llm_router.py`'s `_call_provider` and `_call_provider_stream` functions.

**Streaming Note:** OpenAI streaming is currently implemented via a sync wrapper fallback in `_call_provider_stream`. For true async SSE, an async implementation must be written in `engine/engine_openai.py` and mapped directly.

---

## 4. State & Memory (The Database)

State is authoritative and lives in `engine/memory_store.py` (SQLite). 
Important tables:
* `entities`: Everything in the world. (Note: Missing UNIQUE constraint on name currently can cause duplicates. Addressed in remediation plan).
* `attributes`: Tier 1 hard facts.
* `relations`: Knowledge graph connections.
* `events`: Append-only event log.

**Memory Isolated Mode:**
Character DM mode uses a private sandbox (`dm_<id>`). Ensure `memory_isolated: True` is set in the context during initialization so Analyst writes don't bleed into the shared world database.

---

## 5. Token Economy

`engine/context/runtime.py` handles the Token Economy preset (`off`, `moderate`, `aggressive`), which controls token budgeting. 

A waterfall allocation system (`engine/prompt_budget.py`) calculates budgets for NCE, RAG, and memory lanes. RAG and memory are constrained by `rag_max_chars` and `memory_context_max_chars` respectively. Episodic memory runs before NCE so any unused memory budget is donated to the NCE lane via `reallocate_unused`.

---

## 6. Hot-Reloading

Changes to `engine/prompts/library.yaml` are cached with an **mtime-aware** reload in `engine/context/runtime.py` (`_load_prompt_library`). Edits to the YAML file are picked up on the next prompt compile after the file is saved — no server restart required unless you change other cached modules.

---

## 7. Resolved audit items (June 2026)

The following issues from `docs/BUG_REPORT.md` / `docs/REMEDIATION_PLAN.md` are addressed in code:

* **Entity name uniqueness** — `entities.name` has a case-insensitive unique index; `create_entity()` is idempotent.
* **Atomic attribute/relation writes** — `set_attribute` / `set_relation` use `BEGIN IMMEDIATE` transactions.
* **OpenAI streaming** — `llm_router._call_provider_stream` includes an OpenAI branch (sync fallback when native stream is absent).
* **Event loop blocking** — `push_state_to_db` and `advance_world_time` run via `asyncio.to_thread` in post-turn pipeline stages.
* **Case-insensitive entity lookup** — `get_entity_id_by_name` / bulk lookup use `COLLATE NOCASE` / `lower(name)`.

For full architectural diagrams and philosophies, consult [BACKEND_ARCHITECTURE.md](./BACKEND_ARCHITECTURE.md) (backend) or [SYSTEM_ARCHITECTURE.md](./SYSTEM_ARCHITECTURE.md) (extended).
