# ElephantTavern Architecture: Agent Entry Point

Last verified against the working tree: 2026-08-17.

This is the first architecture document coding agents should read. It describes the
current implementation, not only the intended product design. Detailed persistence,
AI, and technology-benchmark references live beside this file:

- `DATABASE_AND_STATE.md`
- `AI_INTERACTIONS.md`
- `TECHNOLOGY_BENCHMARK_2026.md`
- `AUDIT_2026-08-16.md` — 2026-08-16 findings and accepted-remediation status. D1–D12
  narratives in `KNOWN_DEFECTS.md` are historical; use that file's remediation table.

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

## Adaptive play

Full-engine sessions use one **adaptive** profile (`engine/play_profile.py`). Depth
is on by default; social referee/intent, occupancy, and Lane R still skip when they
are not relevant. Legacy `casual` / `simulation` values load as the same systems.
**Deploy** is content setup (persona or world character, cast, location, optional scenario, systems). Character Deploy still folds testing overrides under Advanced; world Deploy shows Systems on the last step. Character DM is a sandbox topology: inventory,
techniques, and rules stay on; occupancy and semantic/shared Lane R stay off.

**Talk** is the character action and **Play** is the world action. Character cards one-click Talk and omit `starting_scenario`. World cards open Deploy. Only an explicit scenario pick in Deploy sends `starting_scenario`.

**Phone / LAN:** Desktop builds bind `0.0.0.0:8000` and serve the same SPA. The PC browser still opens `http://127.0.0.1:8000`. Settings → Phone mints a short-lived claim code and a QR of that claim URL (not a durable device token). Unpaired LAN clients get 403 on protected `/api/*` (`api/pairing_gate.py`); loopback is exempt. After claim, the phone sends `Authorization: Bearer` or cookie `et_pair`. Pairing never grants key, model, budget, or embedding writes — those stay localhost-only (`api/localhost_guard.py`). Vite-proxied phones are not localhost: the guard honors `X-Forwarded-For` / `X-Real-IP`, and Vite still refuses `/api/keys` and `/api/admin` from non-loopback peers. Packaged Windows Setup adds inbound allow **ElephantTavern Phone Access** for `ElephantTavern.exe` TCP 8000 on the **Private** profile; never disable Windows Firewall. `/api/lan` `listening` is a same-machine TCP probe and cannot see firewall or phone routing. `npm start` keeps uvicorn on loopback and uses Vite's LAN listener (`frontend/vite.config.js` `server.host`); a Node inbound Block drops the phone even when `listening` is true. `--host 127.0.0.1` on the desktop launcher disables phone reachability. Packaged desktop (`ELEPHANTTAVERN_DESKTOP=1`) disables `/docs`, `/redoc`, and `/openapi.json`.

**Phone layout:** the phone runs the same SPA and the same `App.jsx` tree — there is no separate mobile build. `frontend/src/utils/playNarrow.js` toggles `html.et-narrow` (installed in `main.jsx` before React renders) and every phone rule in `frontend/src/styles/mobile.css` is scoped to that class instead of a bare media query, because component stylesheets (`chat.css`, `home.css`, `forge.css`, `studio.css`) are imported from components and would otherwise win equal-specificity ties. The class is also on when a touch device forces a "Desktop site" viewport, which a `max-width` query alone cannot catch. Layout is bounded to `--vv-height` / `--kb-inset` from `useVisualViewportInsets`, so nothing may set an inline height on `#root`. Narrow mode changes presentation only: same routes, same components, same API calls, and touch must never lose an action that desktop exposes on hover.

**Host-only surfaces:** `localhost_guard` accepts key, model, budget, and pairing calls from loopback only, so UI for those must not render for other clients. `views/NavViews.jsx` swaps Settings for a device-local subset (reading and audio prefs from `PlayPreferencesProvider`, i.e. `localStorage`) when `useNarrowLayout()` is true or `isHostBrowser()` is false; that is the pattern for any future host-only panel. Layout-only signals (`html.et-narrow`) must never be used to decide authority — `isHostBrowser()` mirrors the server guard, the breakpoint only mirrors screen size.

**Structural narrow behaviour** belongs in components, not CSS: `hooks/useNarrowLayout.js` is the single source (same signal as `html.et-narrow`) and components use it when a phone needs a different tree rather than different styling. Current cases: raw-JSON surfaces (`studio/components/JsonPageToggle.jsx`, `JsonPasteImport.jsx`, `StudioJsonWorkspace.jsx`, plus the JSON/Export/Import actions in `CharacterEditor.jsx` and `WorldEditor.jsx`) render nothing, and `studio/Studio.jsx` renders either the list or the editor instead of both, with `StudioSidebar` sections always expanded. Hiding such a surface with `display: none` is not equivalent — the state behind it stays live — so gate the render, and keep the underlying capability reachable from a desktop-width client.

**Serverless Mobile Mode** (`frontend/src/simple/`) is an emergency reduced path when the backend is down. Browser BYOK (IndexedDB + `anthropic-dangerous-direct-browser-access`) is weaker than server keys and is not the supported mobile story.

Fresh installs seed one authored chat `demo_ashfall_crossing` (Jordan Reed at Crossing Gate) via `engine/demo_session.py` at API startup. Deleting it writes `saves/.skip_demo_ashfall_crossing` so it is not recreated. Ashfall Crossing is a normal world pack, not a Home "Try demo" badge. The seed never assigns `GAME_SESSION`.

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
- Prompt construction: `engine/context/runtime.py` (`build_prompt`); block builders in
  `engine/context/prompt_blocks.py`; session save/load in
  `engine/context/session_persist.py`. The package `engine.context` is the public barrel.
- Provider routing: `engine/llm_router/`.
- Deterministic memory/state: `engine/memory_store.py` is a re-export barrel over
  `engine/memory_schema.py`, `engine/memory_identity.py`, `engine/memory_attributes.py`,
  and `engine/memory_events.py`.
- Save documents and turn search: `engine/session_store.py`.
- Replay/checkpoints/lineage: `engine/memory_replay.py`.
- Analyst extraction: `engine/analyst.py`.
- Analyst state application: `engine/ese_apply.py`.
- World/catalog/retrieval owner: `engine/state_manager.py`.
- Frontend play state: `frontend/src/hooks/useChatState.jsx`.

Some canonical import names are provided by `engine/_module_shims.py` because files
were historically quarantined by antivirus software. Do not infer that
`engine/model_config.py`, `engine/prompt_budget.py`, or `engine/dm_sandbox.py` exists
on disk; inspect the shim before renaming or consolidating underscore modules. The
shim aliases `engine.context.runtime`; it does **not** force-alias the
`engine.context` package itself.

## Runtime ownership

ElephantTavern currently assumes one active local player per backend process.
`GAME_SESSION` is a mutable module-global dictionary. It holds the live context,
turn log, active save identity, latest regeneration state, and runtime preferences.
There is no request-scoped session dependency.

Mutating routes take `api/state.py::session_mutation` (non-blocking; HTTP 409 when
busy): `/api/turn`, regenerate, draft select, `/init`, `/load`, `/session/rewind`,
and `/session/branch`. That serializes the one live session; it is not a multi-user
or general SQLite write lock. Timeline ops also bump `analyst_generation` so an
in-flight deferred analyst cannot commit into a rewound or loaded context.

The live context contains a non-serializable `StateManager`, characters and their
runtime state, scene, combat state, history, event log, inventories, cooldowns,
statuses, chronology, memory identity, NCE overrides, and configuration. Persistence
strips the live `StateManager`; load reconstructs it from the world slug.

This is a valid desktop deployment constraint, not a general multi-user server
architecture.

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
12. Append and autosave the turn. Inline analyst (if any) may persist immediately;
    otherwise checkpoint waits for the deferred worker.
13. Launch the deferred analyst on a **snapshot**. Commit to live context and SQLite
    only when session id, `analyst_generation`, regen nonce, draft index, and
    `live_turn == turn_no` still match. Merge includes inventory and `scene`.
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
the narrator. Not all deterministic mechanics are represented in the replay ledger.
ESE apply-then-publish is one SQLite transaction (`persist_applied_ese_ops` inside
`memory_transaction`), then a merge onto live context. The write is not held during
an LLM request.

The analyst's remit is judgment plus catalog confirmation, not authoring. It reports
what the prose implies — mood, relations, knowledge, movement, possession, condition —
and Python decides whether that resolves against authored content:

- `inventory.<item_id>` runs through `add_item`/`remove_item` against the session item
  catalog (`engine/ese_apply.py::_apply_inventory_attribute`). An id that matches no
  authored item is dropped whole, including the SQLite possession flag. An empty
  item catalog also drops the change; invented flags are not kept.
- `condition_applied` / `condition_removed` run through `apply_status_to_character` and
  `remove_status_from_character` (`engine/vitals_apply.py`), so a reported effect gets
  real ticks, blockers, and expiry. An unauthored effect is dropped rather than stored
  as a label with no mechanics. Soft `status.condition` uses the same catalog gate.
- `spawn_entity` applies only occupancy-scheduled or player-summoned authored roster
  keys (`context["_turn_allowed_spawns"]`). Prose arrival alone is not confirmation.
  Unresolved names are dropped; the play path does not mint entities.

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
arrivals. Last-seen is stamped only on applied arrivals, `no_authored_occupants`, or
`same_site` — not when combat or cooldown blocked. The `systems.encounters` flag gates
the feature and is off for Character DM.
`/encounter` forces the check for debugging but still refuses to invent anyone.
Relation- or agenda-driven barge-ins ("push" arrivals) are deliberately not
implemented. Location authoring lives in Studio's World editor (Structured
locations), including the parent field occupancy uses. Those editors are always
available; empty is valid.

### Secrets with audiences

Authored secrets (`worlds/<id>/secrets.json` and optional `secrets` on a character
record) are `{id, body, audiences, reveal?}`. Audiences are roster keys or names,
not witnesses. Session discoveries live on `context["_secret_discoveries"]` and
rewind with checkpoints. Python injects a secret into NPC intent only when that
NPC is an audience. Analyst `knowledge.<id>` maps onto the same id when it matches.
Empty new `witnesses_json` (`'[]'`) is nobody; NULL remains public for pre-migration
rows.

## Character DM and isolation

Character DM creates a private `dm_*` world sandbox. It marks memory isolated,
disables shared event-sourced/global memory and Lane R occupancy, restricts the roster
to the persona and target NPC, and promotes lore only into the sandbox. Inventory,
techniques, and rules validation stay on unless Advanced overrides turn them off.
Imported character lorebooks are copied into the sandbox so Talk still sees them.
Branches copy the sandbox.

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

## Remaining architecture notes (after 2026-08-17 commit-boundary pass)

Closed items from the 2026-08-15 hotspot list and the 2026-08-16 audit (A1–A16,
except skipped TEXT-row migration) live in `KNOWN_DEFECTS.md` and
`AUDIT_2026-08-16.md`. What is still true of the current tree:

- The world clock is global while play chronology is session-local.
- `GAME_SESSION` is one process-global session. Mutating routes take
  `session_mutation` (including rewind/load/init/branch); that is not a multi-user
  or general DB write lock.
- Schema changes are still ad hoc `CREATE`/`ALTER` at startup, not an ordered
  revision ledger.
- Dense checkpoints (`checkpoint_interval` default 1) apply to new event-sourced
  play. Character DM and `memory_isolated` sessions stay snapshot-based.
- Deferred analyst identity is generation + regen nonce + draft index + exact turn.
  `persist_changes=False` still mutates the snapshot; SQLite waits for identity,
  then live merge.
- ESE persist is one `memory_transaction`; live roster/scene publish follows commit.
- `diagnostics.turn_rail` is a projection of occupancy, referee, intent, narration,
  and analyst decisions the pipeline already made. It is not a second GM.
- Secrets are authored data with audiences. Intent injects matching bodies; the
  narrator does not see NPC-only secrets. Session discoveries rewind with checkpoints.
- Rank-fused hybrid retrieval and graph retrieval on the narrator path remain
  out of scope; lexical-first fill and the injected relations block are the live
  design.
- Several large modules remain (WorldEditor, PlayChatChrome, pipeline). The
  2026-08-16 pass split only `runtime.py` and `memory_store.py`.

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
    Architect seed URLs are fetched into the seed box first (`engine/studio/seed_fetch.py`);
    they are not a crawl and they do not become play-time retrieval truth.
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
