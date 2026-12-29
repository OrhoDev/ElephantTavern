# Narrative memory

How campaign memory is stored, ranked, and injected. Thinking map:
[`EPISODIC_RETRIEVAL.md`](EPISODIC_RETRIEVAL.md). Storage topology:
[`DATABASE_AND_STATE.md`](DATABASE_AND_STATE.md). Prompt wiring:
[`AI_INTERACTIONS.md`](AI_INTERACTIONS.md).

Live code: `engine/memory/`, `engine/secrets.py`, `engine/session_store.py`,
`engine/context/prompts/`.

## Contracts

1. **Pointer retrieval (read-time join).** Milestone rows are short ranking
   documents (`events.type='milestone'`). Lane B BM25 may hit them; injection
   looks up the same `session_id` + `turn_number` `type='turn'` row and quotes
   that verbatim snippet. There is no `pointer_event_id` column: the Analyst writes the
   milestone before the turn row exists. A missing turn (provisional / purged
   regen) drops the hit. Witness filtering runs on the **turn** row after
   expansion. Milestone summary prose is never injected.
2. **Impressions.** `get_active_relations` SELECTs `relations.memo`. Narrator
   `<scene_social_map>` renders scene-cast edges and memo; `<offscene_relations>`
   lists **off-scene** edges only so memo is not injected twice. Live memo wins
   over static card labels. Authored baseline is card JSON `relationship_triples`;
   Studio may also write world-scoped `relations.memo` (`session_id` NULL).
   Analyst/God must not dual-write relationship flavor.
3. **Guarded secrets.** `narrator_secret_lines` returns one string, and
   `engine/context/prompts/` wraps it as `<known_secrets>`. Player/`world`
   audiences stay **Known secrets**, each line naming who here knows it and who must not. A scene NPC audience without the player
   gets a hide-brief **without the body**, grouped by who in the scene
   shares that fact, so the one mouth can write concealment. Social turns skip
   intent. When intent already runs (combat, 2+ actors) it may see the body
   under that person and set `disclose` to a token. `tick_secret_reveals` or a
   discovery drops the hide-brief and moves the body into Known secrets.
   `<private_knowledge>` on the narrator is empty. `memory_isolated` is a
   cross-world leak firewall, not a secrets off switch. Analyst
   `authored_secret_catalog` is token-only (`s1`) so extractors cannot quote a
   chatty id or a body they were never shown.
4. **Lane contract.** RRF keys on `(session_id, turn_number)` so BM25 (after
   pointer expand), sqlite-vec, and entity-mention hits fuse as one quote.
   Witnessed retrieval expands then re-filters on the **turn** row. Session
   recall FTS snippets are replaced with that same `events` turn quote.
   `recall_hits_for_prompt` is the sole session-recall gap-fill helper
   (witness + injectable skip + history-window skip). Lane B episodic
   retrieval passes the same history-window `exclude_turn_nos`.
5. **`sessions` stub.** Persist inserts a parent row for legacy FKs. The JSON
   blobs stay in `save_sessions` only.
6. **Save-scoped play.** Deaths, unlocks, and other play facts stay on the save.
   The shared pack changes only when it is edited. `world_play_state` is an
   unused table and is not read on session load.

Dreaming, park-time reflection, dossiers, 1–10 importance scores, and JS turn
scripting are out.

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

## Formats

The interchange language is JSON (packs, HTTP, LLM schemas, session documents).
YAML is only `engine/prompts/library.yaml` (prompt prose). Dual authority is
the failure mode to watch: turn text in several projections, card relationships
vs SQLite edges. The `sessions` table is a stub parent for legacy FKs. Play facts live
on the save. `universe.json` is not a runtime input.

## Vector / sqlite-vec

Lane B semantic search is sqlite-vec `event_vec` (float32, width of the
active embedder, 768 for the packed Nomic file).

- `event_embeddings.embedding` stores the float32 blob once (provenance /
  clone) and the same bytes go in `event_vec` (ANN). Search does not read a
  JSON float array.
- Milestones are BM25 ranking documents. Embed **turns only**.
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
| B entity | `event_mentions` of known phrases | That turn row | Same |
| B notes | `event_notes`, one vector per plain sentence | The turn the note belongs to | Same |
| B RRF | BM25, semantic, and entity lists | One row per `(session_id, turn_number)` | Same |
| Witnessed (intent) | BM25 + vec, NPC in witnesses | Expanded turn | Turn row lists the NPC (`[]` nobody, NULL public) |
| Session recall | `turns_fts` / `session_turns` | Same `events` turn quote when present | `scene_public_turn_numbers` on the turn row |
| Analyst extract | Same RRF as B | Canonical `type=turn` quote | Scene-public witness on turn row (same as narrator episodic) |
| M / R | Technique/item catalog | Catalog blurbs only | Not episodic |
| Relations memo | `relations.memo` | Social map / active relations | Live session edges |

`fuse_episodic_hits` keys on `(session_id, turn_number)`, not `events.id`, so a
milestone BM25 hit, a sqlite-vec turn hit, and an entity-mention hit collapse
to `source=fused`. Entity-only rows keep a one-slot cap when another lane
already filled the shortlist.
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
recall via `retrieve_witnessed_episodic`). Scenes the player shared with somebody
still here, or with somebody away whom the player names, come back labelled with who
missed them; see `EPISODIC_RETRIEVAL.md`.

`recall_hits_for_prompt` is the only session-recall gap-fill path. Narrator
assembly passes the Lane B turns plus the `<history>` window as
`injectable_turns`; the helper excludes them and applies the scene-public witness
rule, so recall repeats neither Lane B nor history.

Narration retrieves **before** `turn_count += 1`. BM25 and semantic therefore
cap at `current_turn` (`turn_number <= current_turn`) so a regenerate, which
reseeds the pre-increment count, cannot inject the discarded draft already
stored as `current_turn + 1`. Console `TURN #N` is the post-increment number.

## Canonical copies

- `sessions` exists for old `session_turns` FKs. Persist writes stub JSON
  (`{}` / `[]`) and keeps lineage columns. Canonical documents stay
  in `save_sessions`.
- Play deaths and unlocks stay on the save. `world_play_state` is unused.
  Session load does not merge it onto characters.
- Checkpoints stay dense (`checkpoint_interval` default 1, full
  `CHECKPOINT_STATE_KEYS`) because ESE is not a complete snapshot. Retention
  bands in `prune_checkpoints` thin old rows. Do not sparsify the
  payload without a replay replacement.

## Indexes

- `idx_events_session_type_turn` — pointer join and semantic turn join
- `idx_relations_current_session` — live relations/memo inject (`superseded_by IS NULL`)

## Live files

`engine/memory/retrieval.py`, `engine/memory/attributes.py`,
`engine/memory/schema.py`, `engine/memory/mentions.py`,
`engine/memory/entity_aliases.py`, `engine/story_objects.py`,
`engine/context/prompts/blocks.py`, `engine/secrets.py`,
`engine/session_store.py`, `engine/witness_utils.py`,
`engine/studio/world_authoring.py`.

Story-object cards and person/place aliases are documented in
[`EPISODIC_RETRIEVAL.md`](EPISODIC_RETRIEVAL.md). Mentions stay derived
and rebuildable.
