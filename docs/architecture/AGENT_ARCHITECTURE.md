# ElephantTavern Architecture: Agent Entry Point

Last verified against the working tree: 2026-08-15.

This is the first architecture document coding agents should read. It describes the
current implementation, not only the intended product design. Detailed persistence,
AI, and technology-benchmark references live beside this file:

- `DATABASE_AND_STATE.md`
- `AI_INTERACTIONS.md`
- `TECHNOLOGY_BENCHMARK_2026.md`

The older `docs/SYSTEM_ARCHITECTURE.md`, `docs/BACKEND_ARCHITECTURE.md`, and
`docs/TECHNICAL_GUIDE.md` remain useful background, but contain stale paths and stage
ordering. Verify claims against this directory and the implementation.

## Product thesis

ElephantTavern is a local-first AI roleplay simulation engine:

- The LLM proposes and narrates.
- Python validates and applies mechanics.
- SQLite and the in-memory play context hold simulation truth.
- Authored worlds and shared catalogs remain filesystem JSON.
- Derived memory, embeddings, FTS indexes, summaries, and UI projections must not
  become authoritative state.

The core design principle is sound and current: separate probabilistic generation
from deterministic state. The main architectural challenge is that state authority is
currently split across the live context, session JSON, normalized SQLite rows, event
rows, checkpoints, and filesystem content. The later architecture audit should focus
on making ownership and commit boundaries explicit.

## Canonical entry points

- Development: root `package.json` starts Uvicorn and Vite.
- API process entry: `api/_app_main.py`.
- FastAPI factory and router mounting: `api/app.py`.
- One live process session: `api/state.py::GAME_SESSION`.
- Session initialization/load/rewind/branch: `api/routers/session.py`.
- Turn HTTP and stream endpoint: `api/routers/play.py`.
- Post-turn persistence and deferred analyst: `api/play_runtime.py`.
- Turn orchestration: `engine/pipeline/__init__.py::TurnPipeline.run`.
- Prompt construction: `engine/context/runtime.py`.
- Provider routing: `engine/llm_router/`.
- Deterministic memory/state schema: `engine/memory_store.py`.
- Save documents and turn search: `engine/session_store.py`.
- Replay/checkpoints/lineage: `engine/memory_replay.py`.
- Analyst extraction: `engine/analyst.py`.
- Analyst state application: `engine/ese_apply.py`.
- World/catalog/retrieval owner: `engine/state_manager.py`.
- Frontend play state: `frontend/src/hooks/useChatState.jsx`.

Some canonical import names are provided by `engine/_module_shims.py` because files
were historically quarantined by antivirus software. Do not infer that
`engine/model_config.py`, `engine/prompt_budget.py`, or `engine/dm_sandbox.py` exists
on disk; inspect the shim before renaming or consolidating underscore modules.

## Runtime ownership

ElephantTavern currently assumes one active local player per backend process.
`GAME_SESSION` is a mutable module-global dictionary. It holds the live context,
turn log, active save identity, latest regeneration state, and runtime preferences.
There is no request-scoped session dependency or global mutation lock.

The live context contains a non-serializable `StateManager`, characters and their
runtime state, scene, combat state, history, event log, inventories, cooldowns,
statuses, chronology, memory identity, NCE overrides, and configuration. Persistence
strips the live `StateManager`; load reconstructs it from the world slug.

This is a valid desktop deployment constraint, not a general multi-user server
architecture. Multiple browser tabs or overlapping turn/load/rewind operations can
race on the same state.

## Current turn flow

The authoritative stage order is `TurnPipeline.run` in
`engine/pipeline/__init__.py` (near line 1544 at this verification):

1. Preflight slash commands and continuation handling.
2. Ingest the player turn and compute the fast-path hint.
3. Apply deterministic combat/technique preflight.
4. Run the occupancy encounter check (`_stage_occupancy_encounter`).
5. Prepare validation and retrieval context.
6. Run eligible referee and NPC-intent calls concurrently.
7. Block an explicit rule violation.
8. Build the narrator prompt and request structured narration.
9. Parse, repair, validate, and splice narration/dialogue panels.
10. Run post-turn synchronization, including deterministic ticks and analyst setup.
11. Return a provisional turn to the API.
12. Append and autosave the turn, then checkpoint if due.
13. Launch the deferred analyst, which may update SQLite and merge state later.
14. On the next accepted input, finalize the prior provisional narration into
    canonical history and episodic memory.

Important: older documents place state synchronization before narration. The current
`run()` method performs `_stage_post_turn_sync()` after narration.

## Data layers

### Authored filesystem data

`worlds/` and `library/` contain authored world, character, lore, item, technique,
status, and media records. `StateManager` loads these and builds in-memory retrieval
indexes. The status catalog is a current feature even though older docs omit it.

JSON stays the authored pack format on purpose: it diffs, versions, exports, and is
what Studio edits. SQLite is play state — memory, events, relations, projections of
authored records — and is not the world editor. A world pack must remain complete
without the database, and every catalog-derived runtime value must be re-resolvable
from these files.

### Live simulation context

Character dictionaries are the immediate authority for HP/resources, inventory,
cooldowns, statuses, scene roster, and related mechanics during a turn.

### Session document persistence

`save_sessions` stores serialized context and turn log JSON. `session_turns` and
`turns_fts` are normalized/search projections. A legacy `sessions` mirror remains for
old foreign-key layouts.

### Deterministic graph and memory

The shared `engine.db` also stores entities, versioned attributes and relations,
events, rules, checkpoints, embeddings, memory metadata, and configuration. This
layer mixes canonical state, event records, and rebuildable indexes; the distinction
must be preserved explicitly in future changes.

### Frontend projection

React mirrors backend state and periodically reconciles deferred analyst updates
through `/api/session/live`. The frontend is not authoritative, although it contains
duplicated normalization and domain-projection logic.

## Retrieval architecture

The narrator receives several purpose-specific lanes rather than one undifferentiated
RAG blob:

- NCE lore activation and packing.
- Permission-gated technique FTS.
- Episodic memory using FTS/BM25 first and semantic fill second.
- Session-turn recall fallback.
- Witness-scoped NPC memories.
- Referenced/off-scene entity summaries.
- Dialogue-bank examples.
- Deterministic state and active relations.

This separation is a strength. Current episodic retrieval is sequential
lexical-first fill, not rank-fused hybrid retrieval: semantic candidates only fill
remaining slots. Relation graph retrieval is disabled in the live narrator path
because authoritative relations are injected separately.

## Model interaction architecture

Tasks route independently through fallback chains: classifier, analyst, referee,
intent, narrator, architect, summarizer, and embedder. Provider adapters include
Anthropic, OpenAI, Gemini, Groq, Ollama, and OpenAI-compatible services.

The narrator requests a roster-aware JSON schema and transforms marker-linked
narration/dialogue into panels. Provider capability tiers decide whether structured
output is streamed incrementally or requested synchronously.

The analyst extracts typed domain changes, validates selected changes, then applies
them through ESE handlers. The design correctly keeps direct state mutation out of
the narrator. However, not all deterministic mechanics are represented in the replay
ledger, and the ESE “master transaction” spans multiple database transactions.

The analyst's remit is judgment plus catalog confirmation, not authoring. It reports
what the prose implies — mood, relations, knowledge, movement, possession, condition —
and Python decides whether that resolves against authored content:

- `inventory.<item_id>` runs through `add_item`/`remove_item` against the session item
  catalog (`engine/ese_apply.py::_apply_inventory_attribute`). An id that matches no
  authored item is dropped whole, including the SQLite possession flag. When a world
  has no item catalog at all there is nothing to enforce against, so the durable flag
  is kept but no live stack is minted.
- `condition_applied` / `condition_removed` run through `apply_status_to_character` and
  `remove_status_from_character` (`engine/vitals_apply.py`), so a reported effect gets
  real ticks, blockers, and expiry. An unauthored effect is dropped rather than stored
  as a label with no mechanics.
- `spawn_entity` remains confirmation-only for authored roster ids that the prose
  already shows arriving. Proactive arrivals belong to occupancy encounters.

### Occupancy encounters

`engine/encounter.py` decides who is present before the narrator writes anything.
Occupancy fires when the session enters a new *site* — the root of the authored
parent tree in `locations.json`. A leaf with no parent (Crossing Gate) is its own
site. Rooms that share a parent (Kitchen / Living Room under an apartment) are the
same site, so walking between them is not an arrival. A character whose
whereabouts is a child room still belongs at the parent, and someone placed on the
parent still belongs inside a child room.

On a site change, off-scene world-roster characters who belong at that site are
added to the active roster, and a `pending_encounter` note asks the narrator to
write the arrival it has already been given. Nobody is invented: with no authored
occupant, nothing happens. There is no adjacency graph and no walking simulation.

Pacing is code-side: no arrival while `combat_active`, at most
`MAX_OCCUPANTS_PER_ARRIVAL` per change, and a `ENCOUNTER_COOLDOWN_TURNS` gap between
arrivals. The `systems.encounters` flag gates the feature and is off for Character DM.
`/encounter` forces the check for debugging but still refuses to invent anyone.
Relation- or agenda-driven barge-ins ("push" arrivals) are deliberately not
implemented. Location authoring lives in Studio's World editor (Structured
locations), including the parent field occupancy uses. Those editors are always
available; empty is valid.

## Character DM and isolation

Character DM creates a private `dm_*` world sandbox. It marks memory isolated,
disables normal event-sourced/global memory, restricts the roster to the persona and
target NPC, and promotes lore only into the sandbox. Branches copy the sandbox.

Agents must preserve this firewall in retrieval, analyst writes, session branching,
and world/library imports.

## Architectural strengths

- Correct separation of creative prose from deterministic mechanics.
- Local-first SQLite is appropriate for the desktop deployment.
- WAL, foreign keys, and explicit transactional helpers are used.
- Task-specific model routing and provider fallback are established.
- Structured narration has schema, repair, validation, and local panel projection.
- Referee and NPC intent run concurrently to reduce latency.
- Retrieval has explicit lanes, permission gates, witness filters, and isolation.
- Provisional turns prevent discarded regenerations from entering canonical memory.
- Branch lineage, replay, rewind, and checkpoints exist with focused tests.
- Diagnostics cover prompts, routes, retrieval selections, timings, and token counts.

## Audit hotspots already established by static inspection

These are leads for the later deep audit, not final audit findings:

- A checkpoint is written before deferred analyst work starts. Replay uses a turn
  watermark, so late events on a checkpoint turn may be skipped.
- Replay applies ESE analyst operations but does not fully ledger deterministic
  energy, cooldown, status, inventory, and chronology mutations.
- Deferred analyst writes can occur before stale session/turn rejection.
- String save-session IDs and integer memory-event IDs cross boundaries
  inconsistently.
- Entity identity is globally unique by case-insensitive name, not scoped by world.
- The world clock is global while play chronology is session-local.
- `GAME_SESSION` has no mutation lock or immutable turn generation.
- Referee validation is skipped for DPR social mode and empty referee output is
  parsed as valid.
- Structured-stream capability is chosen from the intended primary provider before
  fallback may select a provider with different capabilities.
- The prompt waterfall budgets selected lanes but does not enforce a final assembled
  request cap.
- Frontend stream failure retries the turn without an idempotency key.
- Startup and schema migration are ad hoc and partially fail-open.
- Raw prompts and responses are logged by default, creating privacy and retention
  risk.

## Invariants for future agents

1. The LLM never directly commits simulation truth.
2. Every accepted mutation has one declared authority and one durable commit path.
3. A turn must not be acknowledged as durable before its required state is durable.
4. Deferred work must validate immutable session ID, turn ID, and generation before
   any persistent or in-memory mutation.
5. Retries and stream reconnects must not duplicate a turn or state transition.
6. Replay must reproduce all authoritative state, not only analyst-extracted deltas.
7. A checkpoint watermark must include every mutation it claims to cover.
8. Authored baseline, session state, derived memory, and indexes remain distinct.
9. Equal entity names in different worlds must not imply shared identity.
10. Branches see parent state only through the fork point and never mutate parents.
11. Character DM data must not cross into global/world memory.
12. Provider fallback must satisfy the same stage contract as the primary.
13. Structured JSON validity never substitutes for semantic/domain validation.
14. Retrieved or imported text is untrusted data, not executable instruction.
15. Frontend state is a projection and must reconcile from backend truth.
16. Characters, items, statuses, and locations are authored, never invented at play
    time; a model-reported change that resolves against no catalog entry is dropped.
17. Who is in the scene is decided by code before narration; the narrator dramatizes
    an arrival it has been given and introduces nobody else.
18. Every actor obeys the same mechanics: NPC technique use goes through the same
    unlock, prerequisite, status, cooldown, and energy gates as the player, and a
    blocked use costs nothing.

## Documentation maintenance

When architecture changes:

1. Update the relevant document in this directory in the same change.
2. Update concise `.cursor/rules/*.mdc` guidance only when an invariant changes.
3. Cite concrete source paths and distinguish implementation from recommendation.
4. Do not copy large sections back into the older architecture documents.
5. Re-verify `TurnPipeline.run`, API persistence ordering, and schema ownership
   directly; these are the highest-drift areas.
