# AI Interaction Architecture

Last verified against the working tree: 2026-09-20.

This document maps every major LLM role, prompt/retrieval path, structured-output
contract, and the boundary between model proposals and deterministic state.

## Design model

ElephantTavern uses a multi-stage turn rather than asking one model to act as planner,
rules engine, memory, and narrator. This is the correct architecture for a simulation:

- Referee: validate proposed action against mechanics and hard rules.
- NPC intent: coordinate non-player behavior when needed.
- Narrator: render the permitted outcome as structured prose/dialogue.
- Analyst: extract durable state changes after narration.
- Classifier/validator: cheaply validate or gate selected analyst work.
- Architect/summarizer/embedder: support authoring and memory operations.

Each task has an independent fallback chain in `engine/model_config.py`. Routing
overrides are stored in SQLite and exposed through settings. `engine/llm_router`
skips unconfigured or rate-limited providers, then records the winning
provider/model plus skipped/failed hops on `diagnostics.llm_routes` (also in
Diagnostics → Routes). Embeddings use a separate runtime chain in
`engine/embedding.py` (`auto`: Ollama if up → OpenAI → Gemini → Ollama last).

Play is **adaptive by default** (`play_profile=adaptive`; legacy `casual`/`simulation`
normalize to the same systems). Enabled systems still skip LLM work when the turn
does not need them: social DPR skips referee/intent, occupancy only runs on a
qualifying world site change and is blocked during combat or kinetic DPR, and Character DM keeps Lane R / encounters off as
sandbox isolation rather than a lighter quality mode. Optional starting scenarios are
init-only: they become the visible session opening (replacing `intro_message`) and
turn-0 narrator guidance, and are never auto-applied on Talk/Play.

## Architect seed ingest

Studio Architect (`engine/studio/studio_analyst.py`) extracts character and world fields from a
seed string, clipped at 14,000 characters. `POST /api/studio/analyst/seed-fetch`
(`engine/studio/seed_fetch.py`) can resolve up to three `https://` links in that seed
into article text — MediaWiki extracts for Wikipedia/Fandom, otherwise HTML stripped to
article/main. The expanded text is written back into the seed so the author can trim it.
Architect is not called until Generate runs on a seed with no remaining fetchable URLs.
Fetched pages are untrusted import data, not a wiki crawl: https only, public hosts,
size cap, no private or loopback targets. A failed fetch leaves the URL in the seed.

## Live turn sequence

### 1. Previous-turn finalization

Before accepting a new action, `/api/turn` commits the prior provisional narration to
role-tagged history and episodic memory. Regeneration replaces a draft rather than
creating multiple canonical memories.

Primary code:

- `api/routers/play.py`
- `engine/context/session_lifecycle.py` (`create_context`, pending-turn commit)

### 2. Preflight and deterministic mechanics

Slash commands can exit without an LLM. The pipeline normalizes player/OOC input and
applies technique permission, energy, cooldown, and status checks in Python.

Primary code:

- `engine/pipeline/turn.py` (`TurnPipeline._stage_combat_math`)
- `engine/technique_mechanics.py`
- `engine/status_mechanics.py`
- `engine/inventory.py`
- `engine/vitals_apply.py`

Player and NPC technique use share one commit path,
`engine/technique_mechanics.py::commit_technique_use`: unlock, prerequisite technique,
blocking status, cooldown, then energy. Nothing is charged when a use is refused.
The player path snapshots energy/cooldown *before* the charge
(`snapshot_technique_charge_state`); `_build_rule_blocked_turn` restores that
snapshot so a later hard-rule block does not keep the cost. The player receives a
refusal as a turn error; a refused NPC use is stripped from the intent plan
(`_apply_npc_technique_rules` also drops `beat`) and reported in
`diagnostics.npc_technique_rejections`, so the narrator never dramatizes a move the
mechanics rejected and the NPC never pays for one. The player-facing system panel
names the refused move (for example
`⚠ Retsu tried "Crushing Fist", which isn't a known technique. Continue anyways?`);
the narrator plan must not include that name — only the abort DO line plus a gate
NOTE that demands an empty physical miss with no repertoire meta.

Named techniques match when the player writes the catalog name (word boundaries, not
substrings) or prefixes the turn with `/use TechniqueName`. Mundane kinetic acts
(punch, kick, slap, shove) are not techniques: they skip `commit_technique_use` and
still may deal damage through narrator `/damage` bands. Do not author a Slap/Punch
card for everyday hits.

Neither path fabricates an energy pool: a character with no `stats.energy` is not
given one in order to be charged.

### 2b. Occupancy encounters

Python applies unambiguous *site* travel (`enter the burger joint`, `walk into`,
`head to`) through `commit_scene_move` (`engine/location_context.py`)
to live `context["scene"]` and the active roster's `location.current` *before* occupancy.
The same writer serves `/location`. Rooms, doors, booths, and bathrooms of the
current place are **not** transfers (`should_skip_location_transfer`); occupancy
already treated them as `same_site`. Signposts and "on the way" / "way back"
fragments are waypoints, not sites. Everyday *sites* the catalog never listed
(diners, sidewalks, alleys) are registered on `context["session_locations"]` —
session-scoped nodes, not `worlds/*/locations.json`. Occupancy still
only injects catalogued occupants. After narration, the pipeline calls the same
travel extract again with the narrator blob so a site move that exists only in prose still
hits the HUD. The analyst may propose the same labels as `location.current`; Python
drops room/door extracts (`location_interior`). If the extract is the session player
and names a new site, `_sync_scene_to_player_location` calls `commit_scene_move` so
`scene` and present-roster `location.current` move together. ESE publish copies
companion `location` through `_merge_character_state`. NPC `location.current`
never moves the scene. Cast HUD overlays a leftover other-site onto the live scene
for present members; interior room labels of the current site stay.
`engine/combat_state/encounter.py::try_schedule_encounter` then runs after preflight and before any
narrator prompt is built. Occupancy fires on a *site* change, not every room change:
the site is the root of the `locations.json` parent tree (a leaf with no parent is
its own site; sibling rooms share the parent). Belonging walks that tree, so a
character in North Corner counts at Ember Market. Matching occupants are moved onto
the active roster, then `context["pending_encounter"]` is set. `build_prompt` renders
that as an `<encounter>` block plus rule `0b` in the user turn frame (never the
cached system prompt), telling the narrator to write an arrival that is already true
and to introduce nobody else. The flag is cleared in `_stage_post_turn_sync`.

Code decides both who and whether: `combat_active` blocks arrivals, a cooldown paces
them, at most two arrive per change, and `systems.encounters` can turn the whole
mechanism off (default off for Character DM). Walking Kitchen → Living Room is
`same_site` and does not spawn. There is no room-adjacency graph.
`_encounter_last_location` is stamped when an arrival is applied, when the skip
reason is `same_site`, or when there are `no_authored_occupants`. Combat and
cooldown blocks do not mark the site seen, so the same site can still arrive after
the fight ends.

### 3. DPR and stage gating

The deterministic DPR heuristic classifies a turn as social or combat and records a
fast-path hint. It controls whether referee and intent calls are eligible.

Current behavior:

- Social DPR skips referee validation.
- Social DPR skips NPC intent (narrator owns dialogue and may invent concrete
  NPC actions when `<resolved_npc_actions>` is empty; LAW_2 only freezes DO/BEAT/AT
  rows when intent ran. Idle-actor LAW_7 still applies).
- Combat intent runs only when at least two active NPCs need coordination.
- Analyst runs unless the systems toggle disables it; the fast-path flag does not
  directly prevent extraction. Classifier/analyst still need a working utility
  model route — empty gpt-oss completions are treated as router failures.

See `engine/pipeline/dpr.py` (`resolve_dpr`, `_should_skip_referee`, `_should_skip_intent`).

### 4. Referee and NPC intent

Eligible calls run concurrently through `_stage_parallel_referee_intent`.

The referee receives:

- Player action.
- Authored `world.json` prose (`StateManager.world_rules`) as baseline.
- Scene.
- Available player techniques.
- Optional hard rules from `hard_rules.json` (synced to SQLite) plus
  character-scoped Rules API rows. Ashfall ships none; the LLM hard-rule
  block is empty until the user adds rules.

Expected output is `VALID`, `INVALID_RULE`, or `INVALID_MECHANIC`. Hard-rule
violations block the turn; mechanical invalidity is preserved for downstream
narration.

The NPC-intent call receives:

- Scene and bounded history.
- Player action and OOC directive.
- Social map and NPC goals/psychology.
- Available NPC techniques.
- Voice cues.
- Combat state.

Intent is a public ensemble coordinator: it does **not** receive private
witnessed memory or authored secret bodies.  Secret revelations remain a
deterministic lane (`tick_secret_reveals`) that evaluates authored
flag/location/trust conditions and updates the session discovery ledger; it
does not require another LLM call.  Authoring a private fact to affect NPC
combat behavior requires a future private-per-NPC plan lane, not a shared
prompt.

The model-facing contract is a small fixed JSON object:

`{"environment":"","actions":[{"actor_id":"ren_carver","action":"...","beat":"...","target_id":null}]}`

`actor_id` must be an acting (non-defeated) roster identifier, not a mutable
display name. Python retains the parsed action list through technique charging,
narrator injection, and NCE prefetch, so duplicate display names cannot merge
two actors. The former name-keyed JSON object is accepted temporarily as a
migration fallback; prose and arbitrary-map fallbacks are intentionally not.
`normalize_intent_plan` still strips dialogue/speech/line keys. Intent requests
pass a JSON Schema (`npc_intent_plan`) the same way narrator does; providers that
cannot enforce schema still get prompt-only JSON and deterministic validation.
Skip rules are unchanged: social DPR and a single acting NPC still omit the
planner (narrator owns those turns).

Voice cues are short speech-style hints; card example lines stay on the narrator
path. The user prompt omits narrator `message_format` markup and is hard-capped
(~5600 chars) so large casts cannot explode psychology into the planner.

### 5. Retrieval plan and prompt assembly

`engine/context/prompts.py::build_prompt` (imported via `engine.context.runtime`) applies token settings, builds deterministic
state, fans out retrieval lanes, and assembles tagged narrator input.

The prompt includes:

- Stable system kernel, protocols, style, output contract from YAML, and an
  app-wide `<prose_markers>` block (wrappers for narration / action / dialogue /
  thought, from `GET/POST /api/settings/prose_markers`).
- World lore and rules.
- Character profiles and active deterministic state.
- Active relations and social map.
- Scene, atmosphere, chronology (only when time is salient), inventory, and session snapshot.
- Permission-gated techniques.
- NCE lore.
- Episodic memory and session recall.
- Referenced/off-scene entity summaries.
- Feedback and pinned memory.
- Recent role-tagged history.
- Player action and OOC directive.
- Resolved NPC intent.
- Voice reference **or** dialogue-bank ensemble examples (not both at full size —
  card `<voice_reference>` wins when present).
- Turn-frame act/speak directive: in social mode with no resolved intent, the
  roster is labeled as a non-checklist scene cast (LAW_7 idle actors) so the
  narrator focuses on 1–2 speakers instead of roll-calling every NPC.

Live narrator and decision **system** texts are compiled from `engine/prompts/library.yaml`
(`compile_system_prompt` and `get_decision_system_prompt`). The kernel role is
STORYTELLER: irony, sarcasm, metaphor, and comparison are in bounds; physics and
fidget inventories are not. App-wide prose wrappers are injected as `<prose_markers>`
and stored in SQLite `model_config` (task `prose_markers`), not on the session
document. The editor is Settings → Writing (phone Settings includes the same
fields). Chat → Look keeps only controls that change the open session as they are
edited. World `config.system_directive` (plus legacy
`narrator_style`) is folded by `compose_narrator_brief` and injected each turn as
`<world_narrator_orders>` after the engine kernel and before the active protocol/style
blocks. Analyst
extractor and validator system text plus mood intensity rules also load from that
library (`get_analyst_extractor_system_prompt`, `get_analyst_validator_system_prompt`,
`analyst_mood_social` / `analyst_mood_combat`). Prompt-budget
diagnostics report `system_chars` / `system_estimated_tokens` without capping the
system field.

Character psychology, speech style, and goals stay in the **user** prompt under
`<active_entities>` (and `<voice_reference>` when present). That is intentional:
scene cast and vitals/inventory change turn-to-turn, while system text should stay
prefix-cache stable. World narrator orders are session-stable, so they belong in
system.

The narrator is omniscient over the **scene** (who is present, deterministic
state, relations, witnessed-public events). It does not receive authored secret
bodies unless the player or `"world"` is an audience. Secret text is never packed
into `retrieve_memory_context` or NCE.

`<user_action>` is treated as already committed: the narrator must not reprint,
rephrase, or re-stage the player's dialogue, thoughts, or voluntary actions, and
must not write in the player's first person. Kernel LAW 1 (`PLAYER AUTONOMY`),
the turn-frame `PLAYER COMMIT` / `FORBIDDEN TO ACT/SPEAK` lines, and
`<prose_markers>` carry that policy. Enforcement is prompt-side only (no
post-check).

The prompt order intentionally places relatively stable material before volatile
turn data to improve provider prefix-cache reuse.

### 6. Structured narration

The narrator receives a roster-aware JSON Schema built by
`engine/narration_panels/schemas.py`. The document contains:

- `narration`: prose containing `[[Dn:Speaker]]` dialogue markers.
- `dialogue`: rows containing marker ID, speaker, and text.

`engine/llm_router/structured_output.py`:

1. Determines a capability tier.
2. Uses synchronous forced structured output when incremental structure is not
   supported.
3. Otherwise streams provider output through an incremental marker/dialogue parser.
4. Parses and repairs the final raw response.
5. Validates the local document.
6. Splices narration and dialogue into UI panels.

Incremental parsing plus final repair/validation does not imply provider-enforced
schema during streaming. Anthropic `ask_stream` and Ollama `ask_stream` **do**
forward the caller's tools/`format` schema (`engine/engine_anthropic.py`,
`engine/engine_local.py`). Remaining P2 weakenings: Groq Llama-class hops stay
`json_object`; HTTP 400 retries still drop `json_schema`, but the hop now records
`schema_dropped` and `structured_output` (`json_schema` / `json_object` /
`prompt_only`) on `diagnostics.llm_routes`. OpenAI has no real `ask_stream`;
unknown OpenAI-compat IDs in `CAPABILITY_TABLE` resolve as `PROMPT_ONLY` while
adapters may still send schema.

Legacy prose/XML/beats parsing remains as compatibility fallback.

### 7. Post-turn and analyst

After valid narration, the pipeline advances state and prepares analyst work.
Default HTTP play queues a deferred payload: the API appends/autosaves the
provisional turn and launches a daemon worker. `systems.analyst_strict` (Deploy:
Strict state commit) instead runs the analyst inline before the turn returns,
with `analyst_validate_retry` on and the fast / material gates off. Extraction
still happens after narration, not as a pre-apply schema loop.

Before extract, `_should_skip_analyst` may skip the call so last committed
attrs/moods are reused: `systems.analyst` off; opt-in `analyst_fast_path` on a
short action-free line; or no material-state signal (`no_material_change`) when
the turn lacks combat, spawn, ghost commands, resolved DO/BEAT intent, impact
events, or travel/place-shift language (leave/arrive/enter, walk into a new
site). Everyday nouns that are the current venue or a room inside it
(booth, diner, bathroom, door mentioned while already at the burger joint) are **not**
material; they used to force an analyst round-trip on every social beat.
Eating collocations ("took a bite", "gave him a look") and "agreed" are also
not material. Invitations ("next week?", "I should be free on Thursday") are
not material and must not skip the clock. Diagnostics record
`analyst_material` (`hit` / `reason`).
Social extractor prompts require NPC `status.mood` only on clear emotional beats;
player mood is dropped (`player_mood_owned`) — the player owns inner state in
their own lines. Banter should return `{"changes":[]}`. Significant time jumps are analyst
`time_skip` ops (`minutes_passed`); they must not be skipped by the social
material gate. Python commits every skip through `commit_time_skip`
(`engine/analyst.py`): post-turn skip language, `/pass`, and ESE `time_skip` share
that writer. Elapsed language advances **live** `chrono` in post-turn sync before the
HTTP response returns, so the HUD does not wait on deferred extract. When the blob
also names a weekday and/or clock ("until Thursday", "seven o'clock",
"seven-oh-two", "Thursday evening"), Python lands on that weekday and sets
`chrono.minutes`. Chat projects a time-of-day band (Morning / Evening / Night) from that value, not a running `HH:MM` watch. The clock does **not** creep by a few minutes each turn;
`minutes_per_turn` defaults to `0`, and the old factory `5` is frozen on load
unless the player opts into a rate (`chrono.tick_opt_in`). Players move time
with skip language, `/time`, `/pass`, or that opt-in per-turn rate. The same
marker prevents the deferred analyst from applying the skip twice. When the
extractor still omits a clear skip (or the LLM call fails), Python may also
inject a `time_skip` for the deferred path, which then calls `commit_time_skip`.

The deferred snapshot is a proposal. `execute_analyst_pipeline` runs with
`persist_changes=False` (RAM on the snapshot only; no `create_entity` minting).
`launch_deferred_analyst` commits live roster/inventory/scene/chrono plus SQLite only when
all of these still match: `GAME_SESSION.session_id`, `memory_session_id`,
`analyst_generation`, `_regen_nonce`, `active_draft_index` on the matching turn-log
row, and `live_turn == turn_no`. Before commit it purges durable writes for that
exact turn (`purge_session_memory_at_turn`) so regenerate drafts replace prior
same-turn analyst state instead of stacking moods/milestones. That purge runs
**before** the replacement draft's extractor as well as at persist, so Known Schema
does not still show the discarded draft's `location.current` / mood. Player
`location.current` that is a restatement of live scene, or a new place the turn
prose never established (travel language or an everyday place noun), is not
committed — otherwise a regen that mentioned a door keeps the HUD there on the
next take that never left the burger joint. Rewind, load, init,
branch, regenerate, and draft select bump `analyst_generation`. Draft select also
replays the selected draft's `ese_ledger` into SQLite (or purges turn-N rows while
that draft's analyst is still pending). `persist_changes=False` is not a dry run of
live state: it still mutates the snapshot. Treating it as “no writes” without the
identity gate would not close rewind/regen races.

The analyst receives:

- Player input.
- Final narration.
- NPC-intent plan.
- Scene/world roster and witnesses.
- Existing scoped database attributes.

It proposes typed changes such as vitals, attributes, relations, milestones, combat
state, and roster changes. Python resolves entities, applies confidence/allowlist
rules, validates changes, and dispatches committed operations through ESE.
`run_extractor` and `run_bulk_validator_detailed` now send JSON Schema
(`engine/analyst_schema.py`, `json_schema_strict=False`) on the same provider path
as narrator/intent. Schema-shaped JSON is still a **proposal**:
`parse_analyst_extraction` + `validate_extraction` + `apply_ese_ops` remain
semantic authority. JSON Schema validity is not domain validity. God Mode writes
are a separate typed API (`POST /api/god/edit`) and may skip the Analyst mood
intensity clamp while still canonicalizing labels.

The analyst is a judge and a witness, not an author. Its remit is soft state (mood,
relations, knowledge, milestones) plus confirmation of physical changes to entities
that already exist. Concretely:

- `inventory.<item_id>` is applied by `add_item` / `remove_item` against the session
  item catalog. An unresolvable id is dropped along with its SQLite flag
  (`flag: item_not_in_catalog`); it never mints a live stack. An **empty** catalog
  also drops the change — invented possession flags are not kept.
- `condition_applied` / `condition_removed` are applied by `apply_status_to_character`
  and `remove_status_from_character`, so effects carry authored mechanics. An
  unauthored effect is dropped and reported in `unapplied_kinds`. Soft
  `status.condition` / `status.conditions` use the same `status_is_known` gate.
  `status.mood` / `status.emotional_state` are NPC-only. Python drops mood writes
  on the session player (`flag: player_mood_owned`); the player expresses inner
  state in their own lines. Inventory, location, vitals, and mechanical
  `status.condition` still apply to the player. NPC moods are free-text but
  intensity-clamped (`clamp_mood_transition`): known labels sit on a 0–3 tier
  ladder, and a single turn may rise by at most one tier from the prior mood.
  Extractor/validator prompts live in `engine/prompts/library.yaml`
  (`analyst_*` sections) and teach the same ladder. Player mood is also omitted
  from the narrator state block so a leftover SQLite value cannot puppeteer them.
- `location.current` may be an authored catalog name **or** a short everyday *site*
  the catalog never listed (diner, sidewalk). Rooms, doors, booths, and bathrooms
  of the current site are dropped (`location_interior`), as are signposts and
  "on the way" landmarks. Python registers sites on
  `context["session_locations"]` and moves the live scene; it does not write
  `locations.json`. Occupancy still only injects catalogued occupants.
- `spawn_entity` applies only an authored world-roster key that occupancy already
  scheduled (`context["_turn_allowed_spawns"]`) or that the player summoned with
  `/spawn`. Prose arrival alone is not enough. Unresolved names are dropped
  (`entity_not_in_scene`); the play path does not mint entities.

Narrator text is not a state channel for roster, inventory, or location.
`[SYS_COMMAND]` and rogue slash lines other than `/damage` and `/heal` are
discarded. `<scene_update>` is ignored unless the location index is empty or
`resolve_location_node` matches.

The extractor prompt uses a compact type list plus a minimal anonymous shape
example; Python allowlists remain authoritative. Output shape stays
`{"changes":[...]}`. Inventory and spawn still need a catalog match; everyday
places do not.

The frontend polls `/api/session/live` when the analyst was deferred, because
those changes may arrive after narration is visible. `pending_analyst` is the
deferred worker gate (`analyst_worker_busy`), not a leftover queued stub, so a
reloaded save does not spin the HUD. The play UI marks location as busy (spinner, previous label hidden) while a turn
is still generating *or* until the analyst gate clears. Inventory, status, and
relationships stay on last committed values and only dim while the worker runs.
The UI does not apply live roster/scene from the poll while the worker is still running (that was
how draft location leaked into the HUD). Polls start near model TTFT (~280ms)
instead of waiting 1.5s. Strict Mode skips that poll: the turn response already
includes committed extractions.

## Model routing

`engine/llm_router/` supports:

- Task-specific chains.
- Provider/model fallback.
- Sync and streaming requests.
- Per-provider cooldowns.
- Capability tiers.
- Structured narration helpers.
- Diagnostics and route reporting.

Provider adapters:

- `engine/engine_anthropic.py`
- `engine/engine_openai.py`
- `engine/engine_gemini.py`
- `engine/engine_groq.py`
- `engine/engine_local.py` for Ollama
- `engine/engine_openai_compat.py`

The router uses direct HTTP/provider adapters rather than official OpenAI or Anthropic
SDK dependencies. This reduces SDK coupling but makes capability parity, schema
translation, usage accounting, and API evolution the project's responsibility.

`routing_mode` (`cloud` | `local`) is a live overlay in `model_config`, not a rewrite
of saved task chains. Local mode routes every pipeline task through Ollama
(`llama3.1:8b` narrator/analyst, `llama3.2:3b` utility, `nomic-embed-text` embeddings)
and ignores cloud keys until switched off. Settings still edit the stored cloud chain.
Toggle: Settings → Model assignments → Local mode (`POST /api/settings/models/routing-mode`).

### Required routing contract

A fallback is valid only if it satisfies the same stage contract:

- Strict schema/tool capability.
- Context limit.
- Streaming behavior.
- Required quality/eval threshold.
- Privacy/locality policy.
- Token and finish-reason accounting.

Provider name or “OpenAI-compatible” is not enough. Maintain a capability registry by
exact model revision and verify it with conformance tests.

## Retrieval lanes

### NCE lore

`engine/nce/` compiles lore into FTS, detects activation, expands related entries,
applies decay/gravity/session overrides, and packs the result to a budget. NCE is
world lore retrieval, not episodic play memory.

### Techniques

`engine/technique_retrieval.py` uses deterministic FTS/BM25 over the technique **catalog**
(id, display name, tags, description, cost, requirements, mechanics keywords) plus
permission filters. Retrieved prompt lines are formatted from those fields. Legacy
`ROOT.` / `MECHANISM:` markup is stripped and is not a runtime contract. Python
`mechanics` remain the authority for energy, cooldown, and status application.

The same FTS also indexes world items and library statuses for Lane R mention search.
Character technique grants are seeded onto the memory graph (`techniques.base`) at
world bootstrap the same way inventory is. Authored catalogs stay filesystem truth;
the graph does not duplicate the full technique/item libraries.

### Episodic memory

`engine/memory/retrieval.py` always runs event BM25 (FTS5) and semantic search
(`sqlite-vec` in the same SQLite file; no external vector database), then ranks the
union with reciprocal rank fusion (RRF). Graph relation chains may append leftover
slots when `include_graph=True`; the live narrator path keeps graph off because
authoritative relations are injected separately. Session, witness, recency, and
memory-isolation constraints still apply on the relevant paths.

ESE is not episodic retrieval. It applies analyst-extracted state and writes the
ledger; the narrator does not query ESE for memory.

Set `memory_retrieval_mode: legacy_fill` (world config or token economy) to restore
BM25-first fill. Retrieved episodic text remains untrusted prompt data.

Do not replace FTS with vectors. Exact names, IDs, item terms, and chronology still
benefit from lexical retrieval. A later comparison can add a bounded reranker on top
of RRF if labeled fixtures plateau.

### Session recall

When injectable episodic retrieval is thin (< 2 hits), `search_session_turns`
(`engine/session_store.py`) runs a cheap FTS5 OR over distinctive tokens of the
**current player/NPC line only** — not scene, roster, or live history, which are
already in the narrator prompt. Hits whose `turn_no` falls inside the visible
history window, or whose snippet is the current player line, are dropped so Recalled
does not echo what the model already has. If FTS returns nothing, a LIKE fallback
runs only on a token of length ≥ 5; short pronouns (`You`, `The`) must not match
every prior turn. This is not ESE and not an LLM search. Empty recall is preferred
to stuffing already-in-context details.

### Referenced entities

`engine/referenced_entities.py` detects relevant off-scene names and injects bounded
blurbs. Prompt constraints forbid these entities from acting or speaking.

### Dialogue bank

`engine/dialogue_bank.py` selects examples for character voice. Examples affect style
but are not simulation facts.

## Prompt budget and caching

The waterfall allocator measures scene, current action, NPC decisions, and bounded
history, then allocates selected retrieval lane budgets. Because profiles,
deterministic state, relations, history, voice references, and directives are appended
after allocation, `build_prompt` applies a second and authoritative guard to the complete
assembled narrator **user** message.

`engine.prompt_budget.hard_cap_prompt` enforces `prompt_total_max_chars` as a ceiling
on the assembled narrator **user** message. The system prompt is a separate request
field and is **not** counted (A3 residual). When truncation is required, the cap
prefers block/tag boundaries so tags stay balanced. `<turn_frame>` is kept intact;
`[2] DYNAMIC ENTITY STATE`, relations, `<active_entities>`, and `<logic_constraints>`
outrank `<history>`. Residual: `turn_frame_split` and a final `[:cap]` can still cut
mid-tag. Diagnostics under `prompt_budget` report original/final lengths,
omitted characters, estimated final tokens, truncation strategy, and reason.

Remaining improvements:

- Reserve response and provider-overhead capacity at the provider-chain level.
- Track provider cache-read/cache-write tokens and time-to-first-token.
- Version system prompts, schemas, and examples.

Prompt caching across OpenAI, Anthropic, Gemini, and local vLLM-style runtimes depends
on stable prefixes. Keep stable instructions, schemas, tools, and examples first;
place state, retrieval, timestamps, request IDs, and user action last.

## Structured output assessment

The project is directionally current: major providers now support schema-constrained
output, and ElephantTavern already has a central narrator schema, local validation,
repair, and provider capability tiers.

The structured-output guarantee for a streaming call is the *weakest* tier among the
providers that call can actually reach, not the primary's. `stream_structured_narration`
resolves it through `_reachable_tier`, which walks the routing chain, drops providers the
router would skip, and reduces the rest with `capabilities.weakest_tier`. Without this,
a Groq-primary chain with an Anthropic fallback would point an incremental JSON parser at
a provider that emits prose. Any provider on the incremental path must also forward the
caller's schema in its `ask_stream`, the way the synchronous path does.

Gaps to audit:

- Local validation is weaker than the provider schema in places.
- Marker IDs are not proven unique or one-to-one with dialogue rows.
- Truncated streaming output cannot safely restart on another provider after visible
  chunks have been emitted.
- Unknown fields and semantic state constraints need strict local validation.

JSON-schema validity proves syntax, not domain correctness. Entity existence,
permissions, stale state revision, allowed transitions, and causal consistency remain
Python responsibilities.

## Referee assessment

The referee is asked three questions and only one of them needs a model.

**Deterministic, in Python.** Technique permission, technique requirements, cooldown, and
energy are enforced by `_stage_combat_math` before any referee call. Those gates only fire
once an action matches a known technique, so `engine/code_referee.py` covers the case they
miss: a character who cannot act at all attempting a non-technique action. It reuses the
status catalog's own `block_techniques` mechanic rather than inventing a second notion of
"cannot act", runs on every turn, honours `systems.rules_validation`, and returns a
hard-rule-shaped payload so the block renders through `_build_rule_blocked_turn` before
narration and before any state mutation.

**Relevance-gated, in Python.** Each natural-language hard rule is compiled once at
authoring time into a trigger vocabulary (`engine/rule_compiler.py`), persisted on the
`rules` row. On the turn path, `collect_hard_rules` fetches the scene's rules,
`select_triggered_rules` keeps only those whose vocabulary appears in the action, and
`format_hard_rules_block` renders just those into the prompt. Diagnostics record the
active/triggered/uncompiled counts under `hard_rule_gate`.

The gate is fail-safe by construction: an uncompiled rule always matches, compilation
falls back to the rule's own content words when no provider is reachable, and editing a
rule drops its stale triggers. It may only ever narrow the referee's work for rules it has
actually read.

**Interpreted, by the model.** Whether a triggered rule is genuinely violated, and whether
a named ability exists in no catalog at all. `_should_skip_referee` treats a triggered
rule as outranking every cost gate including DPR social mode **and**
`token_economy.skip_validation_llm`. A social or aggressive-economy turn with no
triggered rule still skips. Residual: a compiled trigger miss (no vocabulary hit)
still skips, so uncatalogued named abilities need the LLM referee when it runs.

An unusable referee response no longer reads as a pass. `parse_referee_verdict` returns
`UNVERIFIED_VERDICT` for empty output, router failure markers, **and unrecognized
first lines** (garbage such as `"Looks fine"`).
`TurnPipeline._resolve_unverified_referee` decides policy: block the turn when the world
has active hard rules, otherwise continue and record `referee_unverified` in diagnostics.

The three rule layers in play today:

- Authored `world.json` prose: always-on narrator/referee baseline, not a retrieval hit.
- Deterministic Python: technique gates and `code_referee` (cannot-act).
- Optional hard rules from `hard_rules.json` (synced to SQLite) and
  character-scoped Rules API rows: compiled triggers, LLM-interpreted only when they fire.

Do not make every social turn expensive merely to compensate for an imprecise gate.
Instead, run cheap deterministic relevance checks and require fail-closed behavior
for applicable hard rules.

## Analyst and state quality

Strengths:

- Separate post-narration extraction role.
- Scene-scoped entity resolution.
- Witness and DM isolation.
- Attribute allowlists and confidence thresholds.
- Validation and ESE audit records.
- Ghost-command reconciliation avoids selected duplicate vitals application.

The analyst fast gate is functional but opt-in. `systems.analyst_fast_path` defaults to
false in every play profile and existing save, so social and non-combat turns continue to
run the analyst normally. When explicitly enabled, only turns accepted by the existing
short, action-free `_is_fast_path_eligible` heuristic skip before extractor work.
Diagnostics report `opt_in_fast_path`, and the master `systems.analyst` toggle remains
authoritative. `systems.analyst_strict` keeps the analyst on even if the fast gate is
also set, and runs the extractor inline before the turn unlocks. Ineligible turns clear
the context marker so eligibility cannot leak from a prior trivial turn.

Risks:

- Deferred persistence happens before stale-snapshot rejection.
- The extraction, state writes, ledger, and live merge are not one atomic transition.
- Narration is a lossy source for authoritative mechanics; deterministic preflight
  outcomes should not need to be re-extracted by an LLM.

Long-term, the narrator should describe a committed deterministic outcome. The
analyst should remain for genuinely semantic discoveries, relationships, and lore,
not reconstruct mechanics already known to Python.

That shrink is already partly done: item grants, status effects, technique costs, and
scene occupancy are Python decisions. What the analyst still owns is interpretation —
what the prose means — and confirmation that an authored entity changed.

## Observability

Current diagnostics capture:

- System toggles and chat mode.
- Stage timings.
- Routes and provider fallbacks.
- Raw prompts/responses.
- Retrieval plans and selected context.
- Token counts.
- Parsed documents and analyst output.
- Occupancy outcome (`diagnostics.encounter`) and refused NPC technique uses
  (`diagnostics.npc_technique_rejections`).

This is strong debugging infrastructure but raw content is written to disk and printed
by default. Private roleplay, OOC instructions, and world content need explicit
retention and redaction policy.

Target one trace per immutable turn ID with child spans for:

- Context assembly.
- Each retrieval lane.
- Every model attempt.
- Structured parsing/repair.
- Domain validation.
- State commit.
- Narration stream.
- Deferred work.

Use an internal telemetry adapter; OpenTelemetry GenAI conventions are useful but
still evolving.

## AI evaluation requirements

Do not evaluate only prose preference. Maintain versioned, representative fixtures
for:

- Referee hard-rule relevance and verdict accuracy.
- NPC intent legality and epistemic isolation.
- Narrator schema and semantic consistency.
- Analyst precision/recall per operation type.
- Retrieval Recall@K, MRR/nDCG, metadata isolation, and grounding.
- Prompt-injection resistance in lore, memories, cards, and imported worlds.
- Provider capability conformance and fallback parity.
- Full turn durability and idempotency.

Track at least:

- Schema-valid and domain-valid rates.
- Repair, refusal, truncation, and fallback rates.
- Unsupported-claim and contradiction rates.
- Retrieval recall and witness/scope violations.
- p50/p95 latency and time-to-first-token.
- Input/output/cache tokens and cost per completed turn.
- State divergence after reload, rewind, and branch.

Model, prompt, schema, retrieval, and tool changes must rerun their stage-specific eval
gates before becoming defaults.

## Security boundary

Treat player input, imported cards/worlds, retrieved lore, episodic memories, tool
results, and model output as untrusted data. RAG does not prevent indirect prompt
injection.

- Keep retrieved data in clearly delimited data sections.
- Never grant models direct SQL/filesystem mutation.
- Validate every proposed operation independently.
- Record provenance, scope, revision, and trust for durable memory.
- Do not promote model-generated summaries into facts without policy.
- Authored secret bodies go only to NPC intent for matching audiences (and to the
  narrator only when the player or `"world"` is an audience). Do not put them in
  NCE, episodic retrieval, or Character Detail unless the player is an audience.
- Keep local services loopback-bound by default.
