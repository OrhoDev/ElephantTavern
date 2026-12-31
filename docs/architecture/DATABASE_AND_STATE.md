# Database and State Architecture

Last verified against the working tree: 2026-12-23.

This document explains where ElephantTavern stores truth, how a session is persisted,
and where current replay and concurrency boundaries are incomplete.

## Storage topology

ElephantTavern uses one SQLite file at the writable data root:
`saves/engine.db`. `engine/paths.py` separates packaged resources from writable user
data in desktop builds.

Durable connections go through `engine/sqlite_connect.py::connect_sqlite`, used by:

- `engine/memory/schema.py::_connect` (re-exported from the `engine.memory_store` barrel)
- `engine/session_store.py::_connect`

Both enable WAL on file targets, `synchronous=NORMAL`, foreign keys, row objects,
`check_same_thread=False`, `timeout=5.0`, and `PRAGMA busy_timeout=5000`.
`memory_store` optionally loads `sqlite-vec`. There is no shared connection pool or
application-level writer queue. Callers open a connection, use it, and close it.

Lane M (technique/item/status FTS) and Lane A (NCE lore FTS) each hold a private
in-memory SQLite on the live `StateManager`. Those indexes are rebuildable from
authored JSON. They are not extra copies of playthrough truth and must be `close()`d
when a `StateManager` is replaced. `api/state.py::deepcopy_context` reattaches the
same live `StateManager` rather than cloning FTS handles. Studio dirty reload
refreshes that object in place (`reload_from_disk`) so drafts that share it stay valid.
Timeline rewind and branch copy play fields through `deepcopy_context` (or a snapshot
without `state_manager`); they must not `copy.deepcopy` a live manager. Card/Studio
lore recompile persists `nce_index.json` only; in-memory NCE FTS is built on the next
`StateManager` load.

Tests do not create a WAL file per case. `tests/conftest.py` pins a named
`file:et_test_…?mode=memory&cache=shared` URI for both stores for the duration of
each test. Isolated file-DB tests still monkeypatch `DB_PATH` onto `tmp_path`.

SQLite is an appropriate database for this local desktop workload. WAL permits
concurrent readers and one writer; it does not make concurrent writes safe without
application coordination.

## Authority model

Five kinds of data. Only the first three are simulation truth.

| Kind | Where | Role |
|---|---|---|
| Authored baseline | `worlds/`, `library/` JSON | Pack content. World rules live in `world.json`. Catalogs, locations, secrets. |
| Live turn | `GAME_SESSION["context"]` character dicts | Immediate HP, inventory, scene, cooldowns during a turn. |
| Canonical session | `save_sessions` + integer memory session rows | Durable playthrough. Load/rewind/branch restore this. |
| Canonical events | `events`, ESE ops, versioned attrs/relations | Ordered memory and analyst-applied facts. |
| Derived | `events_fts`, `event_vec`, `event_notes`, `event_mentions`, `turns_fts`, NCE index | Rebuildable search. Never authoritative. |

**World rules vs hard rules:** `StateManager.world_rules` is authored `world.json` prose injected as a narrator/referee baseline. World-scoped hard rules are authored in `worlds/<id>/hard_rules.json` (Studio → Hard rules) and synced into SQLite `rules` for compile/trigger gating; character-scoped rules stay on character cards via the Rules API. Ashfall ships none. Technique retrieval does not emit world-rule documents.

**Do not expand:** a sixth live copy of the same fact (frontend, embeddings, summaries, retrieval snippets). Frontend is a projection and must reconcile from the API.

App-wide (not playthrough) prefs such as model routing and RP prose markers live in SQLite `model_config`. They are not session documents and must not be treated as simulation truth.

World bootstrap (`bootstrap_world_to_db`) writes authored character profile fields, vitals, `inventory.json`, and technique grants (`techniques.base`, `techniques.unlocked`) onto the memory graph. It still runs only when the world concept entity is missing (first-time character seeding). Flattened `world.json` prose (`world.{key}` / `world.rule.{section}`) is re-synced on every `StateManager` load and `reload_from_disk` via `sync_world_rules_to_db`, the same cadence as locations and hard rules. Pack-removed keys are tombstoned so a later Studio lore edit cannot leave stale SQLite attributes. Full technique, item, and status catalogs stay filesystem JSON; Lane M/R build in-memory FTS from those catalogs at load. Do not duplicate catalog prose into SQLite attributes. Everyday sites the analyst names mid-play (diners, sidewalks) live on `context["session_locations"]` inside the save document, not in `worlds/*/locations.json`. Talk-first social promises live on `context["session_commitments"]` the same way (`engine/director/promises.py`); they are copied through ESE work like itinerary, not extracted as relations. Studio character delete purges that world's entity graph (`purge_character_from_db`: attributes, relations, agendas, voices, memos, scene summaries, character-scoped rules) and does **not** delete episodic `events` or save sessions. Library decouple freezes the card on disk and leaves the world entity in place.

Checkpoints plus ESE replay reconstruct selected context fields. The legacy `sessions` table is a compatibility mirror, not a second save.

## Session identity

There are two identities:

- `memory_session_id`: UUID-like string used by save/session documents.
- `memory_event_id`: normalized integer used by event-sourced memory tables.

`engine.memory_store.normalize_memory_event_id` (implemented in
`engine/memory/identity.py`) is the conversion. Every playthrough-scoped attribute, relation, event, checkpoint, and
replay operation should use the integer identity internally. API and save boundaries
may use the string identity. A save keeps the integer it was written with.
Load must not replace that integer with a fresh hash of the file id, or the
checkpoints for that playthrough disappear.

Conversion happens inside the write primitives: `bulk_set_attributes`, `set_attribute`,
`log_event`, and `bulk_set_relations` all run `coerce_scoped_session_id`. Callers may
pass either identity. That helper differs from `normalize_memory_event_id` in one
important way: an absent reference stays `None` rather than collapsing onto session 1,
keeping unscoped writes unscoped. A leftover TEXT `session_id` row is rejected at
write time rather than persisted. Local play databases were wiped on 2026-08-16
instead of migrating the 248 historical TEXT rows.

## Session document schema

`engine/session_store.py` owns the SQLite session tables and turn search.
`engine/context/session_persist.py` is the context-facing wrapper for save/load/list/
export and for seeding roster `location.current` on a new play session.

The live cast (`context["characters"]`) is a session projection of who is in the scene. When the session player commits to a new macro site, people already traveling with them stay. A missing `location.current` is not a departure. Python drops a companion only when the extract commits them somewhere else, or the player line names them as left behind. Occupancy locals and characters added by `/spawn` or an encounter inject stay at the site being left unless a co-travel phrase or a destination `location.current` brings them; once brought, they travel with the player and their `location.current` is stamped to the new site. Moves that stay on the same site (a kitchen and a living room under one apartment) do not clear the cast. Dropped NPCs get durable `location.current` set to an authored home or workplace that belongs at the site they left, or to that departed site itself, so they remain in the world graph for a later encounter. The leaving body is also stored on `context["carried_sheets"]` (part of the session document and of `CHECKPOINT_STATE_KEYS`). The next arrival restores the pocket and unlocked techniques as they were. HP, energy, other resource pools, cooldowns, status effects, and conditions heal toward their ceilings by turns spent away and are fully recovered after five turns. A God-mode stat, cooldown, or pocket write replaces that stored sheet and restarts the five-turn clock. Agendas already advance in SQLite; there is no separate off-scene agenda tick.

`engine/session_store.py:87-147` creates:

- `save_sessions`: canonical serialized context, turn log, metadata, timestamps.
- `sessions`: compatibility mirror for older foreign-key layouts.
- `session_turns`: normalized searchable user/narration rows.
- `turns_fts`: FTS5 projection of turn content.
- `narration_feedback`: `/good` and `/bad` rows. `session_id` NULL is a world default; a set id is that save only. Optional `turn_no` records which `session_turns` row was rated when targeting a past turn. Derived `style_steering_cache` on the session document (prefer bullets only) is rebuildable from these rows.

`POST /api/load` hydrates the full in-memory `GAME_SESSION["turn_log"]` from
`save_sessions.turn_log_json`. The HTTP response sends only the latest window of
turn bodies plus `turn_log_pagination` and lightweight `turn_index` rows from
`session_turns`. Older bodies load via `POST /api/session/turn_slice` while the
session stays active.

The log is written whole on every turn, so it has to stay small: `api/turn_log_hygiene.py`
drops debug-only diagnostics from turns older than `FULL_DIAGNOSTICS_TURNS`. Opening the
file costs more than a lookup, so read-only views wrap their lookups in
`one_read_connection()` (`engine/memory/schema.py`).

Saving a session updates the document and normalized turn rows on one connection and
commit. The mirrored `sessions` row and FTS repair logic exist for migration
compatibility.

The session document intentionally omits the live `StateManager`, compiled `system`,
and `_last_*` debug blobs. `_pending_turn` is kept. Persisted turn-log drafts strip
`narration_prompt`, `prompt_blocks`, `system_prompt`, and `_runtime`; player-visible
diagnostics summaries remain. Load recreates `StateManager` from the persisted world
and overlays persisted context fields.

Play facts are save-scoped. Deaths, unlocks, relationships, mutes, and milestones
live on that save. Session load builds characters from the pack. The shared world
changes only when the pack is edited.

`export_session` writes format 1.2: the save document plus a `memory_graph` of
canonical session-scoped `events`, attributes/relations including replaced rows
(`ref` / `superseded_by`, so a rewind in the imported copy can revive them; entity refs
as `world_id`+name, including `relations.memo`), and checkpoints. Exports without
`ref` still import.
`engine/memory/transfer.py` dumps and applies that graph. Derived FTS, embeddings,
and sqlite-vec are omitted. `world_play_state` is an unused table from an older
cross-save overlay; play does not read or write it, and export does not include it.
Import mints a new `session_id` and
`memory_session_id` unless `overwrite=True` (which deletes the existing memory graph
and rebuilds `session_turns` first). 1.1 JSON without `memory_graph` still seeds
Lane B turn rows from `turn_log`. Import never assigns `GAME_SESSION`. File drops
go through `engine/ingest.py` (`sniff` + dispatch) for cards, chats, and session
JSON; a host SillyTavern data-folder scan is `engine/st_folder_import.py` (never
generic ZIP, never `GAME_SESSION`). Character.AI GDPR ZIP and Backyard `.byaf` are named-archive exceptions on the chat import path. World `.etw` stays on Studio routes. Card bytes persist through Studio
(`import_sillytavern_card_bytes` → `save_studio_character`), not a second
override-only ingest. Studio character save mirrors
card `relationship_triples` onto world-scoped `relations.memo` (`session_id`
NULL, `source=studio`). It does not write the live `GAME_SESSION` memory id
or `insert_semantic` / `legacy.*` attributes.
`get_relationship_memo_text` reads active `relations.memo`. Engine
studio reload/purge uses hooks installed from `api/state.py` (`install_session_mutation_hooks`,
`install_live_session_provider`) instead of importing `GAME_SESSION`.

Startup (`api/app.py::_run_startup`) seeds `demo_ashfall_crossing` once when that
row is missing and `saves/.skip_demo_ashfall_crossing` is absent
(`engine/demo_session.py`). The seed builds a real Ashfall context through
`create_context` and `save_session`; it does not mutate `GAME_SESSION`. Deleting
that session writes the skip marker.

## Deterministic and memory schema

`engine/memory/schema.py::ensure_schema` (via the `memory_store` barrel) owns a mixed
domain:

- World-scoped entities (`world_id` + display name).
- Versioned attributes and relations.
- Events and event FTS.
- Embedding metadata and optional vector index.
- Agendas and voices.
- Rules.
- Checkpoints and session memory statistics.
- A singleton world clock. `world_clock.ticks` is a mirror of the live session's
  `chrono` (absolute in-world minutes, `(day - 1) * 1440 + minutes`), written by
  `sync_world_clock_from_chrono` after every chrono commit and in post-turn sync. It
  is the stamp copied into `events.world_clock`. It no longer advances +1 per turn,
  so a session with chrono disabled stamps a constant value; order events by
  `turn_number`, never by `world_clock`.
- Model configuration in a lazily created table.

### Entity identity

Entities carry `world_id TEXT NOT NULL` (the filesystem slug from
`StateManager.world_name`, including `dm_*`). Uniqueness is
`(world_id, name COLLATE NOCASE)` via `idx_entities_world_name`. Integer `id` stays
the FK. Lookups (`create_entity`, `get_entity_id_by_name`, `get_entity_ids_by_names`)
require `world_id`; there is no global-name fallback. `world_id_from_context` is the
only helper that reads the slug from a live context.

### Attributes and relations

Attributes and relations are append/versioned records. Transactional supersession
uses `BEGIN IMMEDIATE`, which is appropriate for read-current/write-next operations.
Session-scoped resolution separates authored baseline rows (`session_id IS NULL`)
from playthrough rows. `vitals.*` is session-scoped on both supersede and resolve
even though the analyst still cannot extract vitals (`is_allowed_analyst_attribute`
stays False). Two playthroughs of the same world therefore keep independent HP.
`alias.*` is also session-scoped. A play-time title such as `alias.locksmith`
on a character or location belongs to that save. Authored card and location
aliases stay on the JSON baseline and are read as mention phrases.
`relations.visibility` is `public`, `acknowledged`, or `secret`. Rows from before
that column read as `public`. `relations.source_turn` is the play turn that wrote
the current row. A later write that omits it keeps the previous turn. Authored
studio edges leave it empty. A session write with `replace_pair` also retires
every other active predicate for the same subject, object, and session. The
analyst sets that flag when a label step is accepted, and a god-mode relation
edit does too. World-scoped studio rows stay. A promise or a `holds` edge
does not replace the pair.

Relation graph query helpers are not uniformly session-scoped. The live narrator
avoids this leak by disabling graph retrieval and injecting an authoritative active
relations block separately.

### Events and memory

Events feed:

- Canonical episodic retrieval.
- Event FTS.
- Optional embeddings and vector search.
- ESE replay operations.
- Milestones, combat-state notes, and related diagnostics.

The previous provisional narration is committed to episodic memory only when the
next accepted turn begins (`commit_pending_turn_to_history` in HTTP `/api/turn`,
or `process_play_turn` in tests). This prevents discarded regeneration drafts from becoming
canonical. `process_turn` alone leaves the beat in `_pending_turn`. When `memory_embeddings_enabled` is true (embedder probe succeeded on
init/load), that commit also enqueues `_embed_and_store_event` for the turn row,
the same path milestones already use. `event_embeddings` is unique on
`(event_id, model)` so repeat inserts are ignored. `event_vec` follows the
model key and width of the vectors inside it. A change drops the virtual
table and refills it from turn text, copying a stored blob when that model
already has one. An existing 768-wide index is kept when the embedder still
matches. Branch clone copies embeddings and vectors with the events.

`rag_min_score` from the token-budget row is applied in retrieval: semantic hits
below that 0–1 relevance (mapped from sqlite-vec distance) are dropped before
fusion. FTS/BM25 is unchanged. Token-budget waterfall fields
(`prompt_total_max_chars` and the dialogue/history/technique/NCE/memory shares)
are user-visible on Settings → Models. Retrieval also drops episodic rows with
`turn_number` greater than the live `turn_count` at prompt build. That hides the
in-progress beat: the HUD **turn counter** is the index of the latest **story beat**
(player message or Continue, plus narrator reply); regenerate reuses that index;
slash commands do not append a beat. Retrieval runs before the counter advances on
the beat being narrated; a regenerate reseeds that pre-increment count.

## Live context mechanics

During a turn, character dictionaries are immediate truth for:

- Stats and resources.
- Inventory.
- Cooldowns.
- Status effects and conditions.
- Scene membership.
- Combat state.

Deterministic technique and status code mutates these structures directly. Selected
fields are mirrored into SQLite after the turn. This is why “SQLite is the source of
truth” is only partially accurate today: SQLite is durable authority for many
records, but the context is the complete live simulation state.

An architectural audit should choose one of two explicit models:

- State model: canonical session state rows/documents are atomically replaced, while
  events are an audit log.
- Event-sourced model: every authoritative mutation is an ordered, replayable command
  and state is a materialized projection.

The current implementation combines both and should not be described as complete
event sourcing.

## ESE analyst application

`engine/ese_apply.py::apply_ese_ops` accepts validated analyst changes:

- `vitals_delta`
- `attribute`
- `relation`
- `milestone`
- `combat_state`
- `spawn_entity`
- `despawn_entity`

RAM apply runs on a copy when `persist_changes` and `session_id` are set.
`persist_applied_ese_ops` is the only SQLite writer: spawn/despawn/milestone/combat
events, attribute and relation batches, the session-scoped `session.combat_active`
attribute (one `session:{id}` concept entity, not the current location), vitals `push_state_to_db`,
and the `ese_ledger` event share one `memory_transaction` (`BEGIN IMMEDIATE`). Writers
accept `conn=` and do not commit when that connection is passed. Persist is write-only
— it does not re-assign `combat_active` on the context it is given.

Live roster, scene, combat flag, chronology (`chrono`), `_turn_witnesses`,
`_secret_discoveries`, and `_session_secrets` are published only after that
transaction commits (`merge_character_roster_from_snapshot` for the deferred worker;
the same merge for inline `persist_changes=True`). If persist raises, live state is
unchanged.

Never hold that write transaction during an LLM request. Sandbox lore promotion,
autosave, and checkpoints stay outside the ESE transaction. Agenda **templates**
live on `agendas` (world-authored); per-save progress is `agenda_session_state`
(`active` / `done`, `resolved_turn`). A goal reworded under the same `agenda_key`
keeps its row and its progress. Analyst `complete_agenda` marks session rows
and writes a milestone event; `purge_session_memory_after_turn` / `_at_turn` reset
agenda completions in the same window as ESE purge. Agenda helpers that write
(`hydrate_session_agendas`, `complete_session_agenda`) take the caller's `conn`
inside the ESE transaction; a second connection would wait on its write lock.
Branch clone copies `agenda_session_state` with completions after the fork turn
reset to `active`; `delete_session_memory` deletes that per-save progress, and
`session_store.delete_session` resolves the save's memory identity from its context,
keeps memory another save still references, and aborts the save delete if the
memory delete fails.
`session_store.save_session` uses a different connection and is not joined. A crash
after ESE commit and before autosave is recovered by dense checkpoints, same as before.

If SQLite commits and the deferred identity re-check then fails, the worker does not
merge into live. Rewind/purge drops the orphaned rows; the worker does not auto-delete
the committed transaction. The next `/api/turn` waits for the worker to go idle
before `TurnPipeline.run`, so a successful merge is visible as `combat_active` on
the following turn. Identity is also checked before the extractor LLM.

**Session hygiene (`engine/context/session_hygiene.py`).** On `/api/load`,
Python may clear stuck `combat_active` from the last turn's text (not a manual
`/combat on` lock). At end-of-turn post-sync the same clear runs only when the
committed extract list is non-empty. An empty list (analyst skipped or
deferred) leaves sticky `combat_active` in place. When that sync does change
the flag, it mirrors `diagnostics["dpr"]` on the turn snapshot. Ephemeral turn
keys (`_combat_technique_turn`, `_turn_allowed_spawns`, etc.) are still removed
on live `context` only. It does not rewrite SQLite ESE rows or replay
checkpoints.

## Checkpoints and replay

This path applies only when `context["memory_mode"] == "event_sourced"`. Legacy
sessions without that mode continue to restore from serialized context/runtime
snapshots.

`engine/memory/replay.py` checkpoints selected context keys:

- Characters.
- Carried sheets for people off the roster (`carried_sheets`).
- Scene and combat state.
- Chronology.
- Global inventory.
- World state.
- NCE active/muted state.
- Turn count and event log.
- Player/persona identity.
- `_pending_turn` (uncommitted last turn; dropped on hydrate if the snapshot has none).
- Occupancy stamps `_encounter_last_location` and `_encounter_state`. Load restores
  them from the checkpoint, or from the save document when an older checkpoint
  omitted them. Without the site stamp, the next turn treats the current place as
  a new arrival.

Default `checkpoint_interval` is 1 (schema default and new event-sourced sessions).
Character DM enables event-sourced mode on its private `memory_session_id`;
`memory_isolated` means do not read or write another world's graph, not "skip SQLite."
Materialization starts from a checkpoint and replays ESE ledger operations through
lineage segments.

### Checkpoint publication order

Replay skips the ledger at or below the checkpoint turn, so a checkpoint is only correct
once every writer for that turn has committed. `api/play_runtime.py` therefore writes it
through `write_turn_checkpoint` at the last commit point rather than at the end of the
request: inline when the turn had no deferred work, and from the deferred analyst worker
otherwise. The worker runs the pipeline with `persist_changes=False` on a snapshot
(RAM mutations on the copy only; `create_entity` is not called on the play path).
It aborts before the pipeline when the live session id already differs, and
re-verifies `analyst_generation`, `_regen_nonce`, `active_draft_index`, and
`live_turn == turn_no` before `persist_applied_ese_ops`. Regenerate
calls `purge_session_memory_at_turn` before the new take runs, so it **replaces**
same-turn attributes/events/relations/checkpoints from the discarded draft rather
than stacking them. The worker adds to what this take's narrator ledger already
wrote and does not purge. A relation stamped with an earlier `source_turn` stays,
including a god-mode write made between turns. Only this turn's stamped rows,
and unstamped rows whose clock falls inside this turn's events, are replaced. After that transaction commits it re-checks identity, then
merges roster/inventory/scene/`_turn_witnesses`, `_secret_discoveries`, and
`_session_secrets`, and
stores the post-analyst context on `draft_contexts[active_draft_index]`.
Draft select restores that context and replays everything the take recorded
(`take_ledger`: `diagnostics.narrator_ledger_ops`, then the analyst's `ese_ledger`
once it has reported), then rebuilds its story cards (`restore_turn_cards`). A failed
regenerate and a rewind restore the same way.
Unlock / God Mode / character patch / draft-scoped play_prefs (scene, chrono day/time)
also call `store_live_on_active_draft` so those edits land on the active take; draft
select flushes live RAM onto the outgoing take before installing another slot.
Persist failure skips the merge. `persist_changes=False` is not a no-write switch
for live state.

### Replay limitation, and why checkpoints are dense

ESE contains analyst operations, but not every deterministic mutation. Energy costs,
cooldown changes, status ticks/application, inventory mutations, and global clock
movement are not comprehensively represented as replay commands, so a turn reconstructed
by replay loses whatever the ledger omits.

Rather than require every mutation site to emit a replay command — a discipline that
fails silently the first time a new mechanic forgets — a checkpoint is written every
turn. A checkpoint is an exact snapshot, so recent rewind is correct by construction.

Storage is bounded by age-based retention in `checkpoint_turns_to_keep`: every turn
inside `DENSE_RETENTION_TURNS`, every `MEDIUM_RETENTION_STRIDE`-th turn back to
`MEDIUM_RETENTION_TURNS`, every `SPARSE_RETENTION_STRIDE`-th turn before that, and always
the oldest checkpoint as a replay anchor. Pruning runs every `PRUNE_EVERY_TURNS` turns and
never fails a turn. Thinning an old band does not lose the session; those turns simply
return to checkpoint-plus-replay reconstruction, which is what every turn used to get.

A `checkpoint_interval` stored in `session_memory_stats` may only make checkpoints denser,
never sparser. Local `engine.db` was wiped on 2026-08-16; new play recreates the schema
with interval 1. Older databases, if restored, still upgrade a stored 50 to dense on
read.

Replay tests must compare the complete materialized simulation state across:

- Continuous play.
- Save/unload/load.
- Rewind and replay.
- Branch at the same turn.

Checking HP alone is insufficient.

### Checkpoint publication (current)

Replay skips the ledger at or below the checkpoint turn, so a checkpoint is only
correct once every writer for that turn has committed. `write_turn_checkpoint` runs
inline when the turn had no deferred work, and from the deferred analyst worker
otherwise. The worker returns before `execute_analyst_pipeline` if the live session
already changed, and still re-checks before roster merge and checkpoint. `_pending_turn`,
`_secret_discoveries`, and `_session_secrets` are part of `CHECKPOINT_STATE_KEYS`.

The durable watermark is still a turn number rather than an ordered commit sequence;
that is an accepted remaining limitation, not the 2026-08-15 D1 failure mode.

## Rewind and branching

Rewind installs the anchor turn's stored draft slot (the same context draft select
copies), then removes forward events/checkpoints/scoped attributes and replaces
that turn's ledger from the slot. A turn whose `_runtime` was pruned starts from the
nearest checkpoint at or before it, with that draft's own fields on top, never from the
live context. Replay remains only for a legacy anchor with no slot, overlay or
checkpoint, and a failure aborts the rewind. Session turn JSON and FTS are rebuilt
separately, also after a regenerate or a draft select.

Turn numbers can skip, so a rewind or branch lands on the newest turn that is not later
than the one asked for (`landing_turn`). Turn 0, the opening, is never removed.

Settings and pins belong to the player, not to the snapshot: `keep_player_choices`
(rewind, branch) and `overlay_session_scoped_prefs` + `carry_pins` (regenerate, draft
select) copy them from the live context. A pin leaves with its turn; a pin on a reply
belongs to that take.

A stored snapshot carries the ids of the save it was taken in. Anything that installs
one (rewind, regenerate, draft select, load) calls `carry_session_identity` first, or
the story starts writing into another save.

Branch and import copy the whole memory graph with `copy_session_memory`
(`engine/memory/session_copy.py`), rename per-save entities (`s{id}:slug`,
`session:{id}`), then purge past the fork. Such a save is `memory_self_contained`:
lineage is kept for the timeline, but retrieval and replay do not read the parent.
Branches made before 1.0 lack the flag; load seeds their pre-fork quotes from their own
turn log. Branch invariants:

- The parent remains unchanged.
- Ancestor events are visible only through the fork.
- Child events are isolated after the fork.
- Character DM branches and imports copy their sandbox. Rewind and regenerate remove
  the lore the undone turns promoted into it.
- Rewind and deletion must clean canonical and derived rows together. Event FTS,
  mention rows, embedding metadata, and `event_vec` rows are deleted with the
  event (try/except if `vec0` is absent).

The runtime snapshot helper used by timeline operations should restore the selected
active draft, not always draft zero.

### Storylines and background work

A storyline has no state of its own. It is the fold (`engine/storylines/record.py`) of the
save's `events` rows of type `storyline`, whose text is empty, so search never finds them.
Whatever removes, copies or exports events does the same to storylines. Two things need care:

- **Drafts.** Rows of the last turn belong to one draft: its scene changes and the commands
  given after it. Regenerate and draft select store them on the outgoing slot
  (`_storyline_rows`) and put the incoming slot's rows back in the same order. A rewind keeps
  the rows of the turn it lands on.
- **Late writers.** Goal moves, storylines and turn notes run behind a turn. They read
  `history_version(session)` (`engine/memory/replay.py`) before they start and write in one
  transaction only if it is unchanged. Every purge raises it, so work about a past that is
  gone is thrown away. New background writers must do the same.

## Retrieval storage

Episodic retrieval in `engine/memory/retrieval.py` (RRF helpers in `retrieval_fuse.py`,
re-exported from the barrel):

1. Fetches a candidate pool from event FTS/BM25.
2. Fetches the same-sized pool from sqlite-vec (empty if embeddings are unavailable).
3. Fetches turn quotes whose `event_mentions` keys appear in the query.
   Known phrases include roster names, places, catalog items, story-card
   labels and aliases, and authored or session aliases for people and
   places. A query that uses one of those aliases is expanded with the
   canonical person or place name before that search. The mention index
   stays derived and rebuildable.
4. Drops semantic hits below `rag_min_score` (token budget), then fuses the
   three lists with reciprocal rank fusion and keeps the top `total_limit`.
   Entity-only hits are capped when another lane already has candidates.
5. Optionally appends relation chains into leftover slots.

`memory_retrieval_mode: legacy_fill` restores BM25-first fill. Both indexes live in
the same SQLite file; there is no external vector database.
Embedding records also need a complete lifecycle:

- Key by event, embedding model/revision, dimensions, and chunker version.
- Replace/rebuild vectors when any of these change.
- Remove FTS, embedding, and vector rows with canonical event deletion.
- Record provenance and trust level.

`sqlite-vec` is optional and unpinned in `requirements.txt`; the application correctly
degrades to lexical retrieval.

## Concurrency and durability boundary

Current sources of concurrent mutation include:

- Async turn streaming.
- Sync API routes in FastAPI's thread pool.
- Daemon deferred-analyst threads.
- Session load/reset/rewind/branch.
- Studio dirty reload.

`api/state.py` admits one session mutation at a time. Play routes use the
non-blocking form of `acquire_session_mutation` and raise `SessionBusyError` (HTTP 409).
Rejecting rather than queueing is deliberate: a queued second turn would have been
composed against state the player never saw. `/api/turn` and regenerate **invalidate**
an in-flight deferred analyst (`bump_analyst_generation` when the worker gate is
held) and proceed without the former 180s idle wait or 409 timeout. Timeline rewind,
branch, and load still use `await_idle_analyst` where the session lock requires a
quiet worker. The deferred worker queues overload as an unbounded FIFO: finished
extracts wait until the worker drains them, and a session-lock timeout requeues
that extract once. A late `ese_ledger` for an older turn is still written, but it
must not supersede a newer turn's active attribute or relation row, or push that
older snapshot's vitals and combat flag onto the current database mirror. Replay
and checkpoints still rely on Python-committed
pre-analyst state plus the newest successful Analyst merge. Waiting under the mutation
lock deadlocks the worker, which needs a short blocking acquire (`deferred analyst`, 30s) for
persist/merge/diagnostics/autosave after the unlocked LLM call. God
Mode, character patch, play prefs, and latest-turn prose edit skip that idle wait:
they apply in Python under the guard and bump generation when they change live
simulation or the latest turn's stored text. The
streaming turn holds the guard until its response generator finishes persisting, not
just until the `StreamingResponse` is constructed. If the client disconnects (Stop),
the generator cancels the pipeline producer, rolls live context back to the
pre-turn deepcopy when persist never ran, then releases the guard. The same guard wraps `/init`,
`/load`, `/session/rewind`, `/session/branch`, regenerate, draft select, studio
reload of the active world (`mark_studio_dirty_if_active` reloads immediately when
the lock is free; otherwise it sets `studio_dirty` for the next-turn fallback),
`POST /api/god/edit`, and simulation fields on `POST /api/session/play_prefs`.
God Mode is typed ops (relation, `commit_scene_move`, per-character
`location.current`, catalog spawn, session-staged NPC, agendas, combat/time/weather)
— not a SQL console. A mood write is refused. Canon slash `/rel`, `/place`,
and `/combat` call those ops and bump `analyst_generation` on command-mode
persist. `/mood` is retired and stores nothing. Session-
staged NPCs stay on this save's live roster (`session_staged`); they do not write
authored `worlds/*/`. `GET /api/session/tree` reads `save_sessions` parent/child
fork topology plus `session_turns` previews. The Chat Timeline modal is a
branching-graph projection of that forest (lanes, forks, preview pearls, reading
pane), not simulation truth. Rewind snapshots restore the
**active** draft context (`post_turn_snapshot_from_entry`), not always
`draft_contexts[0]`.

The same module remembers recent completed `request_id` values. A turn is not safe to
repeat — a client retry after a dropped stream would advance the turn counter and
re-apply mechanics — so `/api/turn` returns the stored payload instead of running again.
The frontend reuses one id across a stream attempt and its non-streaming retry.

Still outstanding: the product is one live process session. The replay LRU uses a
`threading.RLock` and keys each snapshot by the database path, the session id, and
the turn, so a load against another `engine.db` does not reuse the previous file's
checkpoint. Deferred analyst work checks session identity **and** generation /
regen nonce / draft index / exact turn before SQLite or live merge. ESE persist
is one `memory_transaction`; live publish follows a successful commit.

Minimum safe local architecture:

- Assign every turn an immutable ID and expected state revision.
- Persist accepted turn intent before inference.
- Require compare-and-swap revision on commit.
- Give every side effect an idempotency key.
- Verify session ID, turn ID, and generation before any deferred write.
- Publish cache/state only after durable commit.

## Migrations and operations

Schema changes currently occur through startup `CREATE`, `ALTER`, and consolidation
helpers without an explicit ordered revision ledger. Startup catches and suppresses
many failures so the API can start partially migrated.

For durable releases:

- Add ordered, reviewable schema revisions.
- Use explicit column lists and atomic migration steps.
- Back up through SQLite's Online Backup API.
- Run `integrity_check` and `foreign_key_check`.
- Test migrations against real older fixtures.
- Run `PRAGMA optimize` after schema/index changes and periodically.
- Configure and observe `busy_timeout`, transaction duration, WAL size, and
  checkpoint latency.

Do not base the architecture on WAL2 or `BEGIN CONCURRENT`; they remain nonstandard
SQLite branches. Stable WAL plus application serialization fits this product.

### Backups

`engine/backups.py` copies `saves/engine.db`, `worlds/`, `library/` and the settings files
into `backups/<date>_<time>/`: once a day (a thread started in `api/app.py`'s lifespan), and
synchronously before another build first opens the data. `.env` and `pairings.json` are left out.

- While the app runs, `hold_open` (`engine/sqlite_connect.py`) keeps one idle connection to
  `engine.db`, because clearing up `-wal` after every last close is slow on Windows. `write_back`
  copies the log into the file after each saved turn, and a normal exit closes the connection.
- The database is copied with SQLite's backup API, so turns still in `-wal` are included,
  and `PRAGMA quick_check` runs on the copy. A damaged file never becomes a backup, and
  nothing is thinned out for it. Findings about search indexes are not damage.
- A file whose size and time did not change is a hard link to the backup before. Live files
  are never linked, because some code writes them in place.
- A restore is written to `backups/state.json` and done by `before_the_data_is_opened`, the
  first step after the folders exist. Nothing may open the database before it. The current
  data moves to `<id>_before`; an error moves it back, a crash is finished at the next start.
- A restore of `stories` leaves the worlds alone. Every read or change is localhost only.

## Database audit checklist

- Identify one authority for every mutable field.
- Prove a crash after each turn stage cannot duplicate or lose state.
- Prove checkpoint/replay equivalence for complete simulation state.
- Verify no text session ID enters integer-scoped tables.
- Test same-name entities in two worlds and two sessions.
- Test concurrent turn, load, rewind, and analyst completion.
- Test embedding model/dimension changes and full index rebuild.
- Test deletion/rewind removes event, FTS, embedding, and vector rows.
- Test backup/restore while WAL is active.
- Verify autosave failure is visible to the user and turn durability state.
- Replace the global clock with world/session-scoped chronology or declare it
  operational-only.
