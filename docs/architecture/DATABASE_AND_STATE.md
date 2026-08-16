# Database and State Architecture

Last verified against the working tree: 2026-08-16.

This document explains where ElephantTavern stores truth, how a session is persisted,
and where current replay and concurrency boundaries are incomplete.

## Storage topology

ElephantTavern uses one SQLite file at the writable data root:
`saves/engine.db`. `engine/paths.py` separates packaged resources from writable user
data in desktop builds.

Two modules create normal connections:

- `engine/memory_schema.py::_connect` (re-exported from the `engine.memory_store` barrel)
- `engine/session_store.py::_connect`

Both enable WAL, `synchronous=NORMAL`, foreign keys, row objects,
`check_same_thread=False`, `timeout=5.0`, and `PRAGMA busy_timeout=5000`.
`memory_store` optionally loads `sqlite-vec`. There is no shared connection pool or
application-level writer queue.

SQLite is an appropriate database for this local desktop workload. WAL permits
concurrent readers and one writer; it does not make concurrent writes safe without
application coordination.

## Authority model

Current authority is distributed:

- Filesystem JSON is authored-content authority.
- `GAME_SESSION["context"]` is live turn authority.
- `save_sessions.context_json` and `turn_log_json` are save-document authority.
- Versioned attributes, relations, events, and ESE operations hold normalized
  deterministic or memory state.
- Checkpoints plus ESE replay reconstruct selected context fields.
- FTS and embedding/vector structures are derived search indexes.

This is workable but insufficiently explicit. A future architecture should classify
every table and context field as one of:

1. Authored baseline.
2. Canonical session state.
3. Canonical ordered event/command.
4. Derived projection or index.
5. Operational metadata.

Derived data must be rebuildable from canonical data.

## Session identity

There are two identities:

- `memory_session_id`: UUID-like string used by save/session documents.
- `memory_event_id`: normalized integer used by event-sourced memory tables.

`engine/memory_replay.py::normalize_memory_event_id` delegates to
`memory_store`. Every playthrough-scoped attribute, relation, event, checkpoint, and
replay operation should use the integer identity internally. API and save boundaries
may use the string identity.

Conversion happens inside the write primitives: `bulk_set_attributes`, `set_attribute`,
`log_event`, and `bulk_set_relations` all run `coerce_scoped_session_id`. Callers may
pass either identity. That helper differs from `normalize_memory_event_id` in one
important way: an absent reference stays `None` rather than collapsing onto session 1,
keeping unscoped writes unscoped. A leftover TEXT `session_id` row is rejected at
write time rather than persisted. Local play databases were wiped on 2026-08-16
instead of migrating the 248 historical TEXT rows.

## Session document schema

`engine/session_store.py:87-147` creates:

- `save_sessions`: canonical serialized context, turn log, metadata, timestamps.
- `sessions`: compatibility mirror for older foreign-key layouts.
- `session_turns`: normalized searchable user/narration rows.
- `turns_fts`: FTS5 projection of turn content.
- `narration_feedback`: world-scoped feedback records.

Saving a session updates the document and normalized turn rows on one connection and
commit. The mirrored `sessions` row and FTS repair logic exist for migration
compatibility.

The session document intentionally omits the live `StateManager`, compiled `system`,
and `_last_*` debug blobs. `_pending_turn` is kept. Persisted turn-log drafts strip
`narration_prompt`, `prompt_blocks`, `system_prompt`, and `_runtime`; player-visible
diagnostics summaries remain. Load recreates `StateManager` from the persisted world
and overlays persisted context fields.

Startup (`api/app.py::_run_startup`) seeds `demo_ashfall_crossing` once when that
row is missing and `saves/.skip_demo_ashfall_crossing` is absent
(`engine/demo_session.py`). The seed builds a real Ashfall context through
`create_context` and `save_session`; it does not mutate `GAME_SESSION`. Deleting
that session writes the skip marker.

## Deterministic and memory schema

`engine/memory_schema.py::ensure_schema` (via the `memory_store` barrel) owns a mixed
domain:

- World-scoped entities (`world_id` + display name).
- Versioned attributes and relations.
- Events and event FTS.
- Embedding metadata and optional vector index.
- Agendas, voices, relationship memos, and scene summaries.
- Rules.
- Checkpoints and session memory statistics.
- A singleton world clock.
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
next accepted turn begins. This prevents discarded regeneration drafts from becoming
canonical.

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

It applies in-memory vitals/roster changes, accumulates attribute/relation batches,
writes some events, derives combat state, and finally logs an `ese_ledger` event.

Despite its “Master state-writing transaction” docstring, these actions use multiple
functions, connections, and transactions. A failure can commit an attribute or event
without the final ledger, or mutate the context before a later persistence failure.

The target architecture is one validated state-transition object applied in one
short SQLite transaction, followed by publication to in-memory and derived views.
Never hold a write transaction during an LLM request.

## Checkpoints and replay

This path applies only when `context["memory_mode"] == "event_sourced"`. Legacy and
isolated sessions continue to restore from serialized context/runtime snapshots.

`engine/memory_replay.py` checkpoints selected context keys:

- Characters.
- Scene and combat state.
- Chronology.
- Global inventory.
- World state.
- NCE active/muted state.
- Turn count and event log.
- Player/persona identity.
- `_pending_turn` (uncommitted last turn; dropped on hydrate if the snapshot has none).

Default `checkpoint_interval` is 1 (schema default and new event-sourced sessions).
Character DM and `memory_isolated` sessions do not enable event-sourced mode.
Materialization starts from a checkpoint and replays ESE ledger operations through
lineage segments.

### Checkpoint publication order

Replay skips the ledger at or below the checkpoint turn, so a checkpoint is only correct
once every writer for that turn has committed. `api/play_runtime.py` therefore writes it
through `write_turn_checkpoint` at the last commit point rather than at the end of the
request: inline when the turn had no deferred work, and from the deferred analyst worker
otherwise. The worker aborts before `execute_analyst_pipeline` when the live session has already
changed, and still re-verifies after the run before roster merge and checkpoint.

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
already changed, and still re-checks before roster merge and checkpoint. `_pending_turn`
is part of `CHECKPOINT_STATE_KEYS`.

The durable watermark is still a turn number rather than an ordered commit sequence;
that is an accepted remaining limitation, not the 2026-08-15 D1 failure mode.

## Rewind and branching

Event-sourced rewind removes forward events/checkpoints/scoped attributes, invalidates
later replay-cache keys, and materializes state again. Session turn JSON and FTS are
rebuilt separately.

New event-sourced branches use parent lineage with a fork turn. Legacy branches copy
events and active state physically. Branch invariants:

- The parent remains unchanged.
- Ancestor events are visible only through the fork.
- Child events are isolated after the fork.
- Character DM branches copy their sandbox.
- Rewind and deletion must clean canonical and derived rows together. Event FTS,
  embedding metadata, and `event_vec` rows are deleted with the event (try/except if
  `vec0` is absent).

The runtime snapshot helper used by timeline operations should restore the selected
active draft, not always draft zero.

## Retrieval storage

Episodic retrieval in `engine/memory_retrieval.py:572-654`:

1. Searches event FTS/BM25.
2. Runs semantic retrieval only if lexical results underfill the limit.
3. Optionally appends relation chains.
4. Deduplicates by event identity.

This is a useful cost-aware fallback, but it is not modern rank-fused hybrid search.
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

`api/state.py` admits one session mutation at a time. `session_mutation` /
`acquire_session_mutation` take a non-blocking guard and raise `SessionBusyError`, which
`/api/turn` surfaces as HTTP 409. Rejecting rather than queueing is deliberate: a queued
second turn would have been composed against state the player never saw. The streaming
turn holds the guard until its response generator finishes persisting, not just until the
`StreamingResponse` is constructed.

The same module remembers recent completed `request_id` values. A turn is not safe to
repeat — a client retry after a dropped stream would advance the turn counter and
re-apply mechanics — so `/api/turn` returns the stored payload instead of running again.
The frontend reuses one id across a stream attempt and its non-streaming retry.

Still outstanding: the product is one live process session. The replay LRU uses a
`threading.RLock`. Deferred analyst work checks `_still_same_session` before
`execute_analyst_pipeline` and again before roster merge/checkpoint.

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
