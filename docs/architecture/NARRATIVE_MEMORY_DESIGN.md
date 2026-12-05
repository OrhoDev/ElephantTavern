# Narrative memory design (intent)

Last verified against `feat/narrative-memory`: 2026-09-20.

> Design / branch-intent notes. For live navigation use
> [`MODULE_MAP.md`](MODULE_MAP.md) and [`AGENT_ARCHITECTURE.md`](AGENT_ARCHITECTURE.md).
> Some path strings below are historical (`prompts.py`, `prompt_blocks.py`).

This is **design plus the backend slice on this branch**, not a rewrite of
`AGENT_ARCHITECTURE.md` / `AI_INTERACTIONS.md` / `DATABASE_AND_STATE.md`. Those
files were owned by concurrent God Mode / Timeline work.

## What landed here

1. **Pointer retrieval (read-time join).** Milestone rows remain short ranking
   documents (`events.type='milestone'`). Lane B BM25 may hit them; injection
   looks up the same `session_id` + `turn_number` `type='turn'` row and quotes
   that verbatim snippet. No `pointer_event_id` column: the Analyst writes the
   milestone before the turn row exists. Missing turn (provisional / purged
   regen) drops the hit. Witness filtering runs on the **turn** row after
   expansion. Milestone summary prose is never injected.
2. **Impressions.** `get_active_relations` SELECTs `relations.memo`. Narrator
   `<scene_social_map>` renders scene-cast edges and memo; `<offscene_relations>`
   lists **off-scene** edges only so memo is not injected twice. Live memo wins
   over static card labels. Authored baseline is card JSON `relationship_triples`;
   Studio may also write world-scoped `relations.memo` (`session_id` NULL).
   Analyst/God must not dual-write relationship flavor.
3. **Guarded secrets.** `narrator_secret_lines` still returns one string so
   `engine/context/prompts/` can keep wrapping `<known_secrets>`. Player/`world`
   audiences stay **Known secrets**. A scene NPC audience without the player
   gets a hide-brief **without the body**, grouped by who in the scene
   shares that fact, so the one mouth can write concealment. Social turns skip intent. When intent already runs (combat,
   2+ actors) it may see the body under that person and set `disclose` to a
   token. `tick_secret_reveals` or a discovery drops the hide-brief and moves
   the body into Known secrets.
   `<private_knowledge>` on the narrator is empty. `memory_isolated` is a
   cross-world leak firewall, not a secrets off switch. Analyst
   `authored_secret_catalog` is token-only (`s1`) so extractors cannot quote a
   chatty id or a body they were never shown.

4. **Lane contract.** RRF keys on `(session_id, turn_number)` so BM25 (after
   pointer expand) and sqlite-vec fuse as one quote. Witnessed retrieval expands
   then re-filters on the **turn** row. Session recall FTS snippets are replaced
   with that same `events` turn quote. `recall_hits_for_prompt` is the sole
   session-recall gap-fill helper (witness + injectable skip + history-window skip).
   Lane B episodic retrieval passes the same history-window `exclude_turn_nos`.
5. **`sessions` stub.** Persist still inserts a parent row for legacy FKs, but
   the JSON blobs stay in `save_sessions` only.
6. **Save-scoped play.** Deaths, unlocks, and other play facts stay on the save.
   The shared pack changes only when it is edited. `world_play_state` is an
   unused leftover table and is not read on session load.

Dreaming / park-time reflection / dossiers / 1–10 importance scores / JS turn
scripting are **out**.

## Store it only where something reads it

| Fact | One store | Do not also write |
|---|---|---|
| Verbatim turn | `events` type=`turn` | Milestone `content` as a second quote |
| Plot ranking key | Short milestone text + existing `turn_number` | Extra pointer column; 1–10 score |
| Live relationship flavor | `relations.memo` | `impression.*` attributes |
| Authored secret body | `secrets.json` / card `secrets` | `is_revealed` SQLite column |
| Who learned it | `context["_secret_discoveries"]` | A second secrets table |
| Session-invented secret | `context["_session_secrets"]` | Rewriting `secrets.json` |
| Session document | `save_sessions` | Fat JSON clone in `sessions` |
| Play deaths / unlocks | This save (character state, events) | `world_play_state` or `universe.json` |

## Format verdict

The interchange language is JSON (packs, HTTP, LLM schemas, session documents).
YAML is only `engine/prompts/library.yaml` (prompt prose). Scatter is **dual
authority** (turn text in several projections, card relationships vs SQLite
edges). The `sessions` table is now a stub parent for legacy FKs. Play facts
live on the save. `universe.json` is not a runtime input.

## Vector / sqlite-vec

Lane B semantic search is sqlite-vec `event_vec` (float32, width of the
active embedder, 768 for the packed Nomic file). It was not a second database — it was a second **copy** plus a
scale bug:

- `_embed_and_store_event` wrote `json.dumps(list[float])` into
  `event_embeddings.embedding` (~10KB ASCII) **and** `serialize_float32` into
  `event_vec` (~3KB). Search never reads the JSON blob. New writes store the
  float32 blob once in `event_embeddings` (provenance / clone) and the same
  bytes in `event_vec` (ANN).
- Milestones were embedded even though semantic SQL already joins any vec hit
  to `type='turn'`. That is HTTP + two extra 768-d rows per plot beat for the
  same quote BM25 pointers already recover. Embed **turns only**.
- sqlite-vec applies `k` **before** the session predicate. `k = limit` (often 5)
  on a busy `engine.db` can return only other saves. `semantic_ann_k` over-fetches
  (floor 64, 16× limit, cap 512) then `LIMIT` after the session/witness filter.
- OpenAI/Gemini request the configured `embedding_dimensions` /
  `outputDimensionality` (768 unless that setting changes). The index is
  recreated at the length of the vector that is stored. A different model
  at the same length is still a new index. Do not pad with zeros.

Pointer expansion is one `IN ((session, turn), …)` lookup, not N round-trips.

## Lane contract

Every episodic consumer must return the **same canonical turn quote** under the
same witness rule:

| Lane | Ranking document | Injected quote | Witness rule |
|---|---|---|---|
| B BM25 | `events_fts` (milestone or turn) | `events` `type=turn` after pointer expand | Turn row after expand (scene-public for narrator) |
| B semantic | `event_vec` joined to `type=turn` | That turn row | Same |
| B RRF | Both lists | One row per `(session_id, turn_number)` | Same |
| Witnessed (intent) | BM25 + vec, NPC in witnesses | Expanded turn | Turn row lists the NPC (`[]` nobody, NULL public) |
| Session recall | `turns_fts` / `session_turns` | Same `events` turn quote when present | `scene_public_turn_numbers` on the turn row |
| Analyst extract | Same RRF as B | Canonical `type=turn` quote | Scene-public witness on turn row (same as narrator episodic) |
| M / R | Technique/item catalog | Catalog blurbs only | Not episodic |
| Relations memo | `relations.memo` | Social map / active relations | Live session edges |

`fuse_episodic_hits` keys on `(session_id, turn_number)`, not `events.id`, so a
milestone BM25 hit and a sqlite-vec turn hit collapse to `source=fused`.
`retrieve_witnessed_episodic` expands then re-filters on the turn row, so a
milestone that lists Ren cannot leak a Mira-only turn. `search_session_turns`
replaces FTS snippets with that same turn quote. Turns with no `events` row are
dropped from scene-gated recall: missing witness data is not public.

Scene-public (`event_is_scene_public`) for omniscient Lane B: every witness must
still be on stage (`witnesses ⊆ scene`). A beat stays public when the full scene
was there (`scene ⊆ witnesses`), when it was a multi-person beat among people
still present (cast may have grown — Jordan+Ren plant survives Mira joining), or
when a solo witness is alone on stage. A solo aside while extras are present
stays private; departed witnesses drop the row from shared Lane B (they still
recall via `retrieve_witnessed_episodic`).

`recall_hits_for_prompt` is the only session-recall gap-fill path. Narrator
assembly passes the Lane B turns plus the `<history>` window as
`injectable_turns`; the helper excludes them and applies the scene-public witness
rule, so recall repeats neither Lane B nor history.

Narration retrieves **before** `turn_count += 1`. BM25 and semantic therefore
cap at `current_turn` (`turn_number <= current_turn`) so a regenerate, which
reseeds the pre-increment count, cannot inject the discarded draft already
stored as `current_turn + 1`. Console `TURN #N` is the post-increment number.

## Dual-copy cleanup

- `sessions` still exists for old `session_turns` FKs, but persist writes
  stub JSON (`{}` / `[]`) and keeps lineage columns. Canonical documents stay
  in `save_sessions`.
- Play deaths and unlocks stay on the save. `world_play_state` is unused.
  Session load does not merge it onto characters.
- Checkpoints stay dense (`checkpoint_interval` default 1, full
  `CHECKPOINT_STATE_KEYS`) because ESE is not a complete snapshot. Retention
  bands in `prune_checkpoints` already thin old rows. Do not sparsify the
  payload without a replay replacement.

## Indexes added

- `idx_events_session_type_turn` — pointer join and semantic turn join
- `idx_relations_current_session` — live relations/memo inject (`superseded_by IS NULL`)

## Files this branch may touch

`engine/memory/retrieval.py`, `engine/memory/attributes.py`,
`engine/memory/schema.py`, `engine/context/prompts/blocks.py`,
`engine/secrets.py`, `engine/session_store.py`,
`engine/witness_utils.py`, `engine/studio/world_authoring.py`, new tests, this file.

Historical branch note (do not treat as a current edit ban): play UI, God Mode,
Timeline, prompt assembly, analyst, `ese_apply` shim, `library.yaml`, and the
main architecture docs were owned by concurrent work at the time this was written.
