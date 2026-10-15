# AI Interaction Architecture

Last verified against the working tree: 2026-09-25.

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
qualifying world site change and is blocked during combat or kinetic DPR, and
Character DM keeps occupancy off (one-character roster) while sandbox Lane R
stays on. Optional starting scenarios are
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

- `engine/pipeline/turn_combat.py` (`TurnPipeline._stage_combat_math`)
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

Python applies unambiguous *site* travel in **player input only** (`enter the burger joint`, `walk into`,
`head to`, `get to the venue`, `park at`, `arrive at`, …) through `commit_scene_move` (`engine/location/travel.py`)
to live `context["scene"]` and the **session player's** `location.current` *before* occupancy.
Narrator prose is **not** scanned for travel regex scene commits (NPC/crowd verbs must not drag the HUD).
Travel verbs only **detect** a move. Python commits a destination only when it is an
authored catalog / session node, an allowlisted interior room, an allowlisted venue
or dwelling (`diner`, `street`, `venue`, `club`, `apartment`, `house`, …), or a short
proper-noun site name. First visit registers on `context["session_locations"]` (same
idea as session items/techniques unlocking during play). Clauses and atmosphere NPs
(`a long moment`, idioms like `head in rebellion`) do not become `scene`. `register_session_location`
must succeed or `commit_scene_move` is a no-op. Player scene commits that should
run occupancy (`/location`, API `body.scene`, god scene, tier-A, safety net, analyst
player follow) use `commit_scene_with_side_effects` or `apply_scene_side_effects`
after `commit_scene_move`.
Bathrooms, doors, booths, and hallways of the
current place are **not** transfers (`should_skip_location_transfer`). Habitable
rooms (kitchen, bedroom, office, living room) **do** update `scene` / the HUD
(displayed as `Site, Room` when nested); occupancy still treats sibling rooms as
`same_site` under the parent. Signposts, **lane**, **path**, **alley** (generic), and "on the way" / "way back"
fragments are waypoints, not sites. Everyday *sites* the catalog never listed
(diners, sidewalks, named markets) are registered on `context["session_locations"]` —
session-scoped nodes, not `worlds/*/locations.json`. Occupancy still
only injects catalogued occupants. On a macro site change it drops inject locals
of the departed site and clears the rest of the active cast except explicit
co-travelers (`sync_cast_on_player_site_change`). Interior `same_site` moves do not
clear the cast.

When the analyst will run, preflight does not move the scene. Player-line travel
regex (`apply_tier_a_location_move` / `resolve_turn_scene_move(..., allow_travel_regex=True)`)
commits only after an analyst error, a worker timeout, or a stage that never ran,
and only when the destination is an existing catalog or session node. An empty
extract or a successful extract that omits `location.current` does not move the
scene. Outdoor and weather prose is not a location. `/location` and a locked
scene stay command writers.
**Unified resolve** (`engine/location/resolve.py::resolve_turn_scene_move`) picks one scene
commit per turn when nothing committed yet: narrator `scene_update`
label, then analyst player `location.current`, then player-line travel only when
`allow_travel_regex` is set. Narrator `scene_update`
still applies immediately at end of narration when present; post-sync and deferred analyst
call the resolver only when `scene_committed_this_turn` is false. Analyst player
`location.current` gap-fills when travel and narrator omitted a move; `apply_player_location_follow`
runs from ESE only when the scene was not already committed this turn. Redundant same-label
`location.current` on the same turn is dropped (`scene_already_committed`). Diagnostics
record `location_resolve` with proposals and winner. Deferred analyst evaluates location/time on the
full turn in the background worker.
`engine/presence/occupancy.py::try_schedule_encounter` then runs after preflight and before any
narrator prompt is built. Occupancy fires on a *site* change, not every room change:
the site is the root of the `locations.json` parent tree (a leaf with no parent is
its own site; sibling rooms share the parent). Belonging walks that tree, so a
character in North Corner counts at Ember Market. Roster anchors use `location`,
`work_location`, and `home_location` (any may match the destination site; restore
prefers `location` → `work_location` → `home_location` on drop). Matching occupants
are moved onto
the active roster, then `context["pending_encounter"]` is set. Authored locals of
the previous site are removed first. `build_prompt` renders
that as an `<encounter>` block plus rule `0b` in the user turn frame (never the
cached system prompt), telling the narrator to write an arrival that is already true
and to introduce nobody else. The flag is cleared in `_stage_post_turn_sync`.

Code decides both who and whether: `combat_active` blocks arrivals, cooldown via
`systems.encounter_cooldown_turns`, cap via `systems.encounter_max_arrivals`,
optional per-character `encounter_chance` (deterministic roll; default 1), and
`systems.encounters` can turn the whole
mechanism off (default off for Character DM). Diagnostics may include `eligible`,
`rolled_in`, `rolled_out`, and reason `chance_miss`. Combat and cooldown still drop
occupancy-injected locals of the old site. Walking Kitchen → Living Room is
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

### 4. NPC intent (referee LLM removed)

Pre-narration **`task=referee` is not called.** Hard rules still compile triggers
and gate on player wording. After combat math, `evaluate_triggered_hard_rules`
(`engine/hard_rules.py`) blocks proven pattern violations (for example named fire
techniques forbidden at the current site) with the same `rule_violation` payload as
the legacy referee; intent may still run, narration does not. The full active set is
also injected for the narrator (`hard_rules_narrator_block`) for prose that was not
code-blocked. `code_referee` still runs earlier for cannot-act checks.

Eligible **NPC intent** runs through `_stage_parallel_referee_intent` when combat DPR
has two or more acting NPCs (`_should_skip_intent`). Social DPR skips intent.

Legacy referee prompt fields (world_rules NCE slice for referee-only context) are
not built on the turn path.

Hard-rule blocks use `INVALID_RULE` and `_build_rule_blocked_turn` (technique charge
rollback). Mechanical invalidity without a hard-rule payload is still narrator-owned.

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

`engine/context/prompts/assemble.py::build_prompt` (package
`engine/context/prompts/`; legacy shim `engine/context/prompt_assemble.py`;
also imported via `engine.context.runtime`)
applies token settings, builds deterministic
state, fans out retrieval lanes, and assembles tagged narrator input.

The prompt includes:

- Stable system kernel, protocols, style, and one narration reply shape.
  Structured turns ask for marker JSON only (`[[D1:Name]]` in `narration`,
  spoken words in `dialogue[]`). `<prose_markers>` then describes how to read
  the player's `<user_action>`, not how to write the reply. Legacy prose mode
  still uses the wrappers as the reply format. Voice samples and dialogue-bank
  lines are rendered as `[Name] words`, and prior narrator turns that were
  stored as screenplay are replayed as the same JSON shape, so history does
  not teach the format the contract forbids. Models at about 24B and under
  (and any narrator whose context window already compacts the system prompt)
  get a shorter contract and a one-beat few-shot via `light_dialogue_contract`.
  Marker settings still come from `GET/POST /api/settings/prose_markers`.
- World lore and rules.
- Character profiles and active deterministic state.
- Active relations and social map.
- Scene, atmosphere, chronology (`<world_time>` whenever chrono is enabled), inventory, and session snapshot.
- Permission-gated techniques (omitted from the narrator user prompt on social
  DPR when combat is inactive; `physics_and_combat` world rules and combat
  vitals/technique lines on character cards are masked the same way).
- NCE lore.
- Episodic memory and session recall.
- Referenced/off-scene entity summaries.
- Feedback and pinned memory. `/good` style steering shows liked turns as marker
  JSON in `<style_steering>` (OOC asides stripped), not raw screenplay.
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
`analyst_mood_base` + combat addon). Prompt-budget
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
must not write in the player's first person. Kernel law 1 (`PLAYER AUTONOMY`),
the turn-frame `Kernel law 1` / `FORBIDDEN TO ACT/SPEAK` lines, and
`<prose_markers>` carry that policy. Gear and inventory passivity live in kernel
law 2 (`GEAR & STATE`) only — not repeated in the turn frame. Social narrator
`<active_entities>` omits per-character inventory lists (analyst extract still
sees bags); GEAR treats gear as stowed-by-default unless the beat or history
draws it. Enforcement is prompt-side only (no post-check).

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
4. Parses and repairs the final raw response (code fences, prose preamble and
   trailing junk around the JSON object are ignored).
5. Validates the local document. Legacy ``Speaker: \"…\"`` lines wrongly pasted
   into ``narration`` are hoisted into ``dialogue`` rows with ``[[Dn:Speaker]]``
   markers before validation. Dialogue rows are validated one by one: a
   near-miss speaker is remapped onto a unique roster name ("Julie" ->
   "Julie Powers"); an off-roster or malformed row is dropped together with its
   marker and listed under `diagnostics.narration_structured.dropped_dialogue`.
   The session player (`is_player` roster row) is not a schema speaker.
6. Splices narration and dialogue into legacy display text (`narration_text` on each turn).
   The storybook **panel** layout and beat-panel stream events are **retired**; the play UI
   renders prose from `narration_text` (streaming uses `chunk` / `stream_clear` NDJSON only).
   Optional `scene_update` in the JSON document (or a prose `<scene_update>` tag when structured
   output is off) commits macro site changes at narration time; analyst `location.current`
   gap-fills when travel regex and narrator both omit a player move (single resolve in post-sync).

`structured_narration_enabled(context)` (`narration_panels/schemas.py`) is the
single switch for the request schema, the system `<output_contract>` (marker +
dialogue-row JSON contract with a one-line example) and the turn-frame final
line; the quote/prose contract applies only when it is off.

When the document does not validate, `salvage_narration_document` recovers the
complete fields of broken/truncated JSON through the same validation; otherwise
`extract_narration_text_fallback` produces display text only. Neither path, nor
`_extract_narration_from_response`, ever passes JSON syntax or `[[Dn:...]]`
markers to the player or history. Legacy/analyst/history text renders dialogue
as `Speaker: "text"`.

Incremental parsing plus final repair/validation does not imply provider-enforced
schema during streaming. Anthropic `ask_stream` and Ollama `ask_stream` **do**
forward the caller's tools/`format` schema (`engine/engine_anthropic.py`,
`engine/engine_local.py`). Remaining P2 weakenings: Groq Llama-class hops stay
`json_object`; HTTP 400 retries still drop `json_schema`, but the hop now records
`schema_dropped` and `structured_output` (`json_schema` / `json_object` /
`prompt_only`) on `diagnostics.llm_routes`. On the synchronous path, a
schema-dropped answer is held while the router tries a later reachable hop that
still enforces the schema (`json_schema_strict` / forced tool call); if that hop
fails, the held answer is returned. Streaming never retries after output was
yielded: a failure chunk or exception after the first yielded chunk ends the
stream (no second provider is spliced on) and is recorded as
`diagnostics.stream_interrupted`. OpenAI `ask_stream` streams Chat Completions deltas with the caller's
`json_schema` as `response_format` and reports usage via `set_last_stream_usage`
(`engine/engine_openai.py`). OpenAI-compatible providers resolve as
`json_object` (their adapters send the schema, but enforcement varies by model).

Legacy prose/XML/beats parsing remains as compatibility fallback.

### 7. Post-turn and analyst

After valid narration, the pipeline advances state and prepares analyst work.
Default HTTP play queues a deferred payload: the API appends/autosaves the
provisional turn and launches a daemon worker. `systems.analyst_strict` (Deploy:
Strict state commit) instead runs the analyst inline before the turn returns.
Extraction still happens after narration, not as a pre-apply schema loop.

The extractor uses a mode-split JSON Schema with dynamic enums when roster and
Known Schema exist. Python fills attribute baselines and commits rows
(allowlists, mood tiers, inventory snap, witness and DM firewalls,
restated-attribute drops). There is no bulk-validator LLM and no pre-extract
durable gate.

Before extract, `_should_skip_analyst` may skip the call so last committed
attrs/moods are reused: `systems.analyst` off; opt-in `analyst_fast_path` on a
short action-free line; continuation turns; or mechanical command turns
(`command_mode`). The material-state regex (`analyst_material` on the turn) is
**observability only** — stable social dialogue still runs extract unless one of
those skip gates applies. Material signals (combat, spawn,
resolved DO/BEAT intent, impact events, travel/place-shift language) remain
documented for diagnostics, not for skipping. Everyday nouns that are the current venue or a room inside it
(booth, diner, bathroom, door mentioned while already at the burger joint) are **not**
material; they used to force an analyst round-trip on every social beat.
Eating collocations ("took a bite", "gave him a look") and "agreed" are also
not material. Invitations ("next week?", "I should be free on Thursday") are
not material and must not skip the clock. Diagnostics record
`analyst_material` (`hit` / `reason`).
Social extractor prompts require NPC `status.mood` only on clear emotional beats;
player mood is dropped (`player_mood_owned`) — the player owns inner state in
their own lines. Banter should return `{"changes":[]}`. Elapsed story time is an
analyst `time_skip` row with a canonical **band id** (`morning`, `evening`, … from
`engine/chrono/bands.py`), optional `day_delta`, and optional `weekday` — never
raw minutes on the extract path. Python resolves `land_band` / `land_weekday` plans
and commits chrono. An empty extract or a successful extract that omits `time_skip`
leaves the clock. After an extractor error, a worker timeout, or a stage that never
ran, closed-form fallback may synthesize the same band shape from a player-line
numeric clock (`until 3:15`, `15:04`) or counted span (`three hours later`,
`two days later`) only. Phrase-only skips without analyst or closed fallback do not
move the clock. `/time`, `/pass`, and `/clock` stay command writers. The separate
**elapsed-time classifier** LLM is not used on the play path. `/time`
and `/clock` set an absolute clock through `commit_clock_set` (no skip marker). Both
writers mirror the result into SQLite `world_clock`.
A committed `time_skip` advances live `chrono` before the HTTP response returns
when the analyst ran inline. When that skip also names a weekday and/or clock ("until Thursday", "until past 1 AM",
"seven o'clock", "seven-oh-two", "Thursday evening"), Python lands on that
weekday and/or clock and sets `chrono.minutes`. "Until past 1 AM" from Evening
is a clock landing (forward to 01:00, Late Night) and does **not** wait on the
deferred analyst. Chat projects a fuzzy time-of-day band from `engine/chrono_bands.py`
(Late Night, Dawn, Morning, Midday, Afternoon, Dusk, Evening, Night), not a running
`HH:MM` watch. **Advance phase** in the Look wing (`POST /api/session/play_prefs`
`advance_chrono_phase`) is a manual host control—same class as `/time`; it does not
run through the analyst. The clock does **not** creep by a few minutes each turn;
`minutes_per_turn` defaults to `0`, and the old factory `5` is frozen on load
unless the player opts into a rate (`chrono.tick_opt_in`). Players move time
with skip language, `/time`, `/pass`, Advance phase, or that
opt-in per-turn rate. The narrator prompt
includes a TIME CUTS hint so prose does not linger after sleep or departure,
and does not invent a clock skip. The same
marker prevents the deferred analyst from applying the skip twice. `maybe_inject_explicit_time_skip`
scopes regex to the **current turn** only (not `<recent_history>`); it may inject a
`time_skip` op for deferred ESE when inline sync did not commit but the gate would
(no-op if already applied). Optional session pins (`session_prefs.lock_time`,
`session_prefs.lock_location`) block automatic skips, travel language, and analyst
`time_skip` / `location.current` (`time_locked` / `location_locked` flags). They do
**not** block `/time`, `/pass`, `/location`, Look panel edits, or God scene writes.

The deferred snapshot is a proposal. `execute_analyst_pipeline` runs with
`persist_changes=False` (RAM on the snapshot only; no `create_entity` minting).
`launch_deferred_analyst` commits live roster/inventory/scene/chrono plus SQLite only when
all of these still match: `GAME_SESSION.session_id`, `memory_session_id`,
`analyst_generation`, `_regen_nonce`, `active_draft_index` on the matching turn-log
row, and `live_turn == turn_no`. If the player has flipped to another take of the
same turn (or regen bumped generation / nonce on the **active** draft), the worker
still writes diagnostics and the post-analyst snapshot onto **that draft's slot**
(`drafts[i]` + `_runtime.draft_contexts[i]`) and does not merge live SQLite. Slot
writes only abort on session swap, turn advance, or a missing draft index — not
because live `_regen_nonce` moved when the player selected a different take.
Draft select never waits on or launches an LLM: it restores the
stored slot and replays that take's ledger (or purges turn-N rows while the slot is
still pending). Rewind uses that same slot. When the anchor turn has
``draft_contexts`` or a draft overlay, Python installs that context and purges
later rows; it does not reconstruct the turn from checkpoints. Replay remains
only for a legacy anchor with neither snapshot nor overlay, and a replay failure
aborts the rewind. Durable saves keep ``turn_log[..]._runtime`` for recent turns (same window
as live RAM retention) so each draft slot restores from disk; older turns fall back to
``drafts[i]`` plus ``coerce_latest_runtime`` rebuild. Regen/rewind/load/init bump `analyst_generation`; draft select does
not. God Mode, character patch, and simulation play prefs bump after a Python write
and do not wait for idle. Editing the latest turn's stored prose also bumps so an
in-flight extract of the old text cannot merge. Before a *live* commit it purges durable writes for that
exact turn (`purge_session_memory_at_turn`) so regenerate drafts replace prior
same-turn analyst state instead of stacking moods/milestones. That purge runs
**before** the replacement draft's extractor as well as at persist, so Known Schema
does not still show the discarded draft's `location.current` / mood. Player
`location.current` that is a restatement of live scene, or a new place the turn
prose never established (travel language or an everyday place noun), is not
committed — otherwise a regen that mentioned a door keeps the HUD there on the
next take that never left the burger joint. Rewind, load, init,
branch, and regenerate bump `analyst_generation`. `persist_changes=False` is not a dry run of
live state: it still mutates the snapshot. Treating it as “no writes” without the
identity gate would not close rewind/regen races.

The analyst receives (ingest message, not the narrator prompt):

| Signal | Narrator prompt | Analyst ingest |
|--------|-----------------|----------------|
| Turn history | `<history>` (large) | Tail `<recent_history>` (~3 turns) |
| Location/time frame | `<session_snapshot>` | `<canonical_frame>` (scene, chrono, roster `location.current`; omitted when session pins block auto writers) |
| Memory RRF | Full `<memory_context>` episodic block | Same rank-fused lane as narrator (`retrieve_memory_context`: BM25 + semantic RRF), assembled as `<analyst_episodic>` with canonical turn quotes — not narrator diagnostics echo |
| This turn | Full user frame | Player + Intent + Narrator lines |
| Budget | ~24k user chars | Task ceiling 8000 (`fit_task_user_prompt`; frame + turn lines preserved) |

Legacy call sites without `context` still send the three-line message only.

Also wired into extract (via roster/schema blocks, not duplicated narrator prompt):

- Scene/world roster and witnesses.
- Existing scoped database attributes.

It proposes typed changes such as vitals (residual injury only), attributes,
relations, milestones, `secret_discover` (authored secret audiences), `lore_invalidate`
(NCE mute by catalog id), agenda completion, and itinerary/time skips. Freeform
`knowledge.*` attributes are not secret discovery.
Python resolves entities, applies confidence/allowlist rules, validates changes,
and dispatches committed operations through ESE. Occupancy, `/spawn`, explicit
clock skips, sticky `combat_active` (DPR + `sync_combat_active_after_analyst` /
`_derive_combat_active` using turn evidence, not frozen `_dpr_mode`), and
same-site cast mutations are Python-owned and are not in the extractor JSON
schema. After extract, the pipeline injects arrival `spawn_entity` only when the
analyst set that NPC's `location.current` to the live scene and the turn names
them (`engine/presence/arrival.py`). Arrival verbs do not spawn anyone.
A milestone alone cannot join or clear cast. Post-narration combat sync
runs on every turn (including deferred analyst); `engine/context/session_hygiene.py`
reconciles stuck flags on session load and at turn end.
`run_extractor` and `run_bulk_validator_detailed` now send JSON Schema
(`engine/analyst_schema.py`, `json_schema_strict=False`) on the same provider path
as narrator/intent. Schema-shaped JSON is still a **proposal**:
`parse_analyst_extraction` + `validate_extraction` + `apply_ese_ops` remain
semantic authority. JSON Schema validity is not domain validity. God Mode writes
are a separate typed API (`POST /api/god/edit`) and may skip the Analyst mood
intensity clamp while still canonicalizing labels.

The analyst is a judge and a witness, not an author. Its remit is soft state (mood,
relations, knowledge, rare climactic milestones) plus residual vitals. Same-site
walk-away prose does not clear the roster. "I head out" without a committed
site change does not clear the cast. Site travel drops NPCs who did not
co-travel; `/remove` and God Mode call `remove_entity_from_active_scene`. Arrivals,
party logistics, and mild social tension are
**not** milestones — scene roster / occupancy / episodic memory own those; Python drops
trivial milestone prose (`milestone_scene_chatter`). Concretely:

- `inventory.<item_id>` is applied by `add_item` / `remove_item` against the
  effective item catalog (Studio `items_catalog` plus session-only rows in
  `context["session_items"]`). A catalog id applies with no regex. An unknown id
  from a successful or empty extract is dropped (`item_not_material`). A session
  mint (`session-*` id, never `worlds/*/items.json`) happens only when the analyst
  errored or never ran, emergent inventory is on, and the player line is a closed
  transfer (`handed her the …`, `picked up the …`). `pay`, `take`, `key`, and
  `ring` alone do not mint. A **loss** uses the same `inventory.<item_id>` with
  `new_value` false/0 when the id resolves (catalog or session row); no mint on
  remove. Manual `/take` applies the same stack rules.
- `technique.<catalog_id>.unlock` with true appends to `state.unlocked_techniques`
  when the id exists in `techniques_catalog` and `systems.techniques` is on.
  With false, Python removes the id from **unlocked_techniques** only (never
  `base_techniques` on the card; `technique_base_loadout` / `technique_not_unlocked`
  when revoke does not apply). Unknown ids are dropped (`technique_not_in_catalog`);
  technique **definitions** are never minted at runtime. `technique.<id>.level`
  remains SQLite progression overlay only.
- `condition_applied` / `condition_removed` are applied by `apply_status_to_character`
  and `remove_status_from_character`, so effects carry authored mechanics. An
  unauthored effect is dropped and reported in `unapplied_kinds`. Soft
  `status.condition` / `status.conditions` use the same `status_is_known` gate.
  `status.mood` / `status.emotional_state` are NPC-only. Python drops mood writes
  on the session player (`flag: player_mood_owned`); the player expresses inner
  state in their own lines. Inventory, location, vitals, and mechanical
  `status.condition` still apply to the player. NPC moods use a fixed tier map
  (`MOOD_TIER_BY_LABEL` in `engine/analyst_attributes.py`): labels normalize to
  canonical spellings, unknown text snaps to the nearest tier (`mood_label_snapped`),
  and pipeline validation sets `old_value` from SQLite/RAM (not the model guess).
  Same-tier proposals (including aliases like annoyed vs irritated) are no-ops
  (`attr_restated`). Intensity-clamped (`clamp_mood_transition`) from that DB
  baseline: known labels sit on a 0–3 tier ladder, and a single turn may rise by
  at most one tier from the stored mood. Extractor Known Schema lists current mood
  values with tier and the allowed label vocabulary.
  Mood-only extracts skip the bulk validator LLM (same bypass path as vitals,
  inventory, and location); tier clamp and material gates remain in Python.
  Extractor/validator prompts live in `engine/prompts/library.yaml`
  (`analyst_*` sections) and teach the same ladder. Player mood is also omitted
  from the narrator state block so a leftover SQLite value cannot puppeteer them.
- `location.current` may be an authored catalog name **or** a short everyday *site*
  the catalog never listed (diner, sidewalk). Bathrooms, doors, booths, and hallways
  of the current site are dropped (`location_interior`), as are signposts and
  "on the way" landmarks. Habitable rooms (kitchen, bedroom, office, living room)
  apply and update the HUD; occupancy still treats sibling rooms as `same_site`
  under the parent. Python registers sites on
  `context["session_locations"]` and moves the live scene; it does not write
  `locations.json`. Occupancy still only injects catalogued occupants.
- `spawn_entity` applies only an authored world-roster key that occupancy already
  scheduled (`context["_turn_allowed_spawns"]`) or that the player summoned with
  `/spawn`. Prose arrival alone is not enough. Unresolved names are dropped
  (`entity_not_in_scene`); the play path does not mint entities.

Narrator text is not a state channel for roster, inventory, location, or HP.
`[SYS_COMMAND]` and rogue `/damage` / `/heal` lines in narration are stripped
from display and never applied; combat HP uses Python `resolve_and_apply_combat_vitals`
before analyst, and player `/damage` `/heal` only in command mode. `<scene_update>` is ignored unless the location index is empty or
`resolve_location_node` matches.

The extractor prompt uses a compact type list plus a minimal anonymous shape
example; Python allowlists remain authoritative. Output shape stays
`{"changes":[...]}`. Inventory and spawn still need a catalog match; everyday
places do not.

The frontend polls `/api/session/live` when the analyst was deferred, because
those changes may arrive after narration is visible. `pending_analyst` is true only
when a deferred worker is busy **for the currently selected draft**
(`analyst_pending_for_live`), not a leftover queued stub and not an extract still
running for a take the player already left. A reloaded save does not spin the HUD. The play UI marks location as busy (spinner, previous label hidden) while a turn
is still generating *or* until the analyst gate clears. Inventory, status, and
relationships stay on last committed values and only dim while the worker runs.
The UI does not apply live roster/scene from the poll while the worker is still running (that was
how draft location leaked into the HUD). Polls start near model TTFT (~280ms)
instead of waiting 1.5s. Strict Mode skips that poll: the turn response already
includes committed extractions. Draft select applies the stored slot HUD immediately
and only polls if that take's own extract is still in flight.

## Off-pipeline: player reply suggestion

`POST /api/turn/suggest` (`engine/player_suggest.py`) asks the **narrator** routing
chain to fill the Chat composer as the player. It is not a turn stage:

- Snapshot under the session mutation lock (scene, present names, recent
  role-tagged history, pending narration, player voice strings), then **release**.
  Narrator hops stay omniscient over the scene; this hop does **not** share
  retrieval, secrets, or NPC internals. Python strips thought wrappers and
  “she thought” / internal-monologue glue from narrator prose first, so the
  suggester only sees what the player character could perceive (speech, visible
  action, environment).
- A second wand press on an unedited fill overwrites it with a new line. Each
  hop gets a fresh `seed` (Groq/OpenAI/Ollama honor it; Anthropic/Gemini ignore
  it). Rerolls also raise temperature, add a presence penalty where supported,
  rotate an angle (speech / action / thought / tactic), and pass every prior
  fill for this beat in `avoid`. Edited composer text is a rewrite draft. The
  hop does not auto-send.
- LLM call happens unlocked so a suggestion cannot hold the live session.
  Provider exhaustion is returned as HTTP 429/503 with a short reason instead of
  a generic 502. The hop copies narrator routing and appends Groq when that
  provider is missing from the narrator chain, so a Gemini free-tier quota miss
  can still fill the composer.
- Returned text is untrusted composer draft only. Python never applies mechanics,
  history, or analyst from it. The player still sends `/api/turn`.
- Output is stripped of markdown fences, narrator-shaped JSON, name prefixes, and
  mechanical slash commands. Empty/failed hops return HTTP 502.
- Continue-scene remains a separate RegularTurn control; suggest does not auto-send.

Primary code: `api/routers/play.py` (`/turn/suggest`), `engine/player_suggest.py`.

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
Toggle: Settings → Models → Local mode (`POST /api/settings/models/routing-mode`).
Ollama `num_ctx` is computed per request from the packed prompt (`engine/model_context.py`),
snapped to a 2k/4k/8k/16k bucket, not hardcoded to 4096.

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

Live `/api/turn` calls `commit_pending_turn_to_history` before the next
`TurnPipeline.run`. That is when the previous beat becomes a canonical
`events` type=`turn` row (FTS included). `process_turn` does not commit;
`process_play_turn` matches the HTTP order so a test can actually build a
recallable corpus. Regeneration still replaces `_pending_turn` instead of
writing a draft.

`engine/memory/retrieval.py` (public barrel over fuse/BM25/semantic/witness/graph/prompt
siblings) always runs event BM25 (FTS5) and semantic search
(`sqlite-vec` in the same SQLite file; no external vector database), then ranks the
union with reciprocal rank fusion (RRF). Graph relation chains may append leftover
slots when `include_graph=True`; the live narrator path keeps graph off because
authoritative relations are injected separately. Session, witness, recency, and
memory-isolation constraints still apply on the relevant paths.

ESE is not episodic retrieval. It applies analyst-extracted state and writes the
ledger; the narrator does not query ESE for memory.

**Session itinerary** (`context["session_itinerary"]`, persisted in the save document)
is authoritative queued travel, **written only by the Analyst** (`itinerary`:
`set_stops`, `complete_stop`, `clear`). The narrator does **not** receive
`<session_itinerary>` or hard-coded “answer with the next stop” rules; it follows
`<history>`, `<session_snapshot>`, and live prose. Analyst ingest still includes an
`Itinerary:` line in `<canonical_frame>` so plans can be updated when dialogue
cancels or retcons them. Scene moves via `commit_scene_move` do **not** auto-complete
itinerary stops — use Analyst `complete_stop` when a stop is actually finished.

Set `memory_retrieval_mode: legacy_fill` (world config or token economy) to restore
BM25-first fill. Retrieved episodic text remains untrusted prompt data. Each hit is
pasted **raw** up to `episodic_snippet_max_chars` from the Models token budget (default
1200), not a paraphrase or rolling summary.

**Short-term continuity (no session brief):** The narrator’s recent beats are the raw
`<history>` block (player + narrator rows for the last `history_turns` from token budget,
stored as `max_his_size = history_turns × 2` rows). Episodic RRF adds older turns as
capped raw excerpts. Caps come from Models settings; `engine/model_context.py` only
**clamps down** on small context windows (≤8192). There is no rolling session brief,
summarizer lane in the narrator prompt, or Analyst turn-picker that scans the full
campaign log—offline FTS/vector pointer lookup stays the discovery path for older beats.

Do not replace FTS with vectors. Exact names, IDs, item terms, and chronology still
benefit from lexical retrieval. A later comparison can add a bounded reranker on top
of RRF if labeled fixtures plateau.

### Session recall

When injectable episodic retrieval is empty and the visible history tail is short
(fewer than three beats), `search_session_turns`
(`engine/session_store.py`) runs a cheap FTS5 OR over distinctive tokens of the
**current player/NPC line only** — not scene, roster, or live history, which are
already in the narrator prompt. Hits whose `turn_no` falls inside the visible
history window, or whose snippet is the current player line, are dropped so Recalled
does not echo what the model already has. If FTS returns nothing, a LIKE fallback
runs only on a token of length ≥ 5; short pronouns (`You`, `The`) must not match
every prior turn. This is not ESE and not an LLM search. Empty recall is preferred
to stuffing already-in-context details.

**Single-source narrator context (assembly):**

- **Voice:** Each NPC keeps one `speech_style` line on the profile. Card example
  lines live in `<voice_reference>` only when that NPC is named in `<user_action>`,
  named in this turn’s NPC intent plan, or not yet mentioned in narrator `<history>`
  (player rows do not count). Idle NPCs already heard drop their samples; profiles
  never duplicate example dialogue when `<voice_reference>` is present.
- **Few-shot:** Narrator uses a **generic format-only** spliced example (markers +
  `dialogue[]`); world `examples.json` tier keys are **retired** — see
  [`docs/whitepaper/NARRATION_STYLE_AND_MODEL_ROUTING.md`](../whitepaper/NARRATION_STYLE_AND_MODEL_ROUTING.md).
- **Entity state:** On social DPR (non-combat), block `[2]` drops `status.*` and per-entity
  Voice verbosity lines already covered by profiles / voice reference; combat and dramatic
  turns keep the full block.
- **Memory vs history:** Episodic injectable turns must not repeat turn numbers already
  in `<history>`; if nothing remains, `<memory_context>` is omitted.
- **Relations:** Off-scene relation memos are capped; in-scene edges stay in
  `<scene_social_map>` with a character budget.
- **Turn frame:** Social turns use a compact directive tail; combat / intent / regen /
  continuation keep the full rule set.
- **NCE:** When NCE `world_block` replaces baseline world prose, redundant
  `<immediate_lore>` prefixes are skipped.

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

Packing is fitted to each **task's primary route** (`engine/model_context.py`), not
the tightest model on a fallback chain. Small windows keep every lane (referee, intent,
analyst, memory, NCE, Lane R) and take a smaller *share* of the same blocks: compact
YAML system prompt, fewer history turns, lower `memory_top_k` / dialogue / waterfall
totals, and a user-message ceiling that leaves room for system + completion. Referee
lore, intent psychology, and analyst examples shrink the same way. Caps never
go to zero to “save context.” There are no off/moderate/aggressive prompt presets;
legacy `system_runtime.token_economy` preset strings are ignored. Large API windows
honor the saved Models token budget (`history_turns`, `prompt_total_max_chars`,
`waterfall_tier1_history_chars`, `episodic_snippet_max_chars`); packing only shrinks
those caps when the primary model window is ≤8192.

Ollama `num_ctx` is requested per call from packed prompt size, snapped to 2k/4k/8k/16k
buckets, and clamped to the model’s usable window (not a hardcoded 4096).

`engine.prompt_budget.hard_cap_prompt` enforces that fitted `prompt_total_max_chars` as a
ceiling
on the assembled narrator **user** message. The system prompt is a separate request
field and is **not** counted (A3 residual). When truncation is required, the cap
prefers block/tag boundaries so tags stay balanced. `<turn_frame>` is kept intact;
`[2] DYNAMIC ENTITY STATE`, relations, `<active_entities>`, and `<logic_constraints>`
outrank `<history>`. Residual: `turn_frame_split` and a final `[:cap]` can still cut
mid-tag. Diagnostics under `prompt_budget` report original/final lengths,
omitted characters, estimated final tokens, truncation strategy, and reason.

After `hard_cap_prompt`, `build_prompt` splits the narrator **user** message at
`<turn_frame>`: everything before the marker is the **stable prefix** (simulation,
relations, history); the marker and tail are **volatile** (regen nonce, avoid-draft
lines, current user action). The assembled string returned to callers is unchanged
(`stable + volatile`). Parts are stored on `context["_narrator_prompt_parts"]` for
the router.

On `task=narrator`, `engine/llm_router` re-splits after `fit_prompt_for_hop`, then
passes `prompt_stable` / `prompt_volatile` to providers when
`token_economy.enable_prefix_cache` is true (default). **Regenerate** freezes
simulation via `pre_context`, so stable prefix matches across regens; **seed**,
temperature, and penalties still change completions. Prefix cache is not semantic
response reuse.

| Provider | Behavior |
|----------|----------|
| **Gemini** | `CachedContent` for system + stable user text; generate with volatile only. Skips when stable est. tokens &lt; ~2048 or when few_shot is set. |
| **Anthropic** | Ephemeral `cache_control` on system and stable user block; volatile user block uncached. |
| **OpenAI / compat** | Stable+volatile order in one user message (prefix-cache friendly); `cache_read_tokens` in status when exposed. |
| **Groq / Ollama** | Concat only; extra kwargs ignored. |

Telemetry: provider `status` JSON (`cache_creation_tokens`, `cache_read_tokens`,
`cached_content_tokens`, `prefix_cache_skipped`, …) merges into turn
`diagnostics.cache_telemetry`.

Remaining improvements:

- Track time-to-first-token alongside cache tokens.
- Version system prompts, schemas, and examples (fingerprint already includes prompt library mtime).

Prompt caching across OpenAI, Anthropic, Gemini, and local vLLM-style runtimes depends
on stable prefixes. Keep stable instructions, schemas, tools, and examples first;
place state, retrieval, timestamps, request IDs, and user action last.

### Stateless LLM calls vs simulation memory

Play routing (`engine/llm_router`, provider modules such as `engine/engine_gemini.py`)
sends **one fresh completion per stage** with a compiled **system** string plus a single
**user** blob (`build_prompt` in `engine/context/prompt_assemble.py`). That blob embeds
`<history>` as tagged text; it is not a provider-native multi-turn `messages[]` thread
that grows automatically with each API call.

Implications:

- A large provider context window is **headroom for one request**, not automatic recall.
  The engine still caps the assembled narrator user message (~24k chars on large routes)
  and keeps rolling history, episodic RRF, and dynamic state in competition for that
  budget (`engine/model_context.py`, `engine/prompt_budget.py`).
- **Prefix / context caching** (Gemini cached content, Anthropic prompt cache, OpenAI
  prefix cache) reduces cost and latency for **identical stable prefixes**; it does not
  inject facts the pipeline did not assemble.
- **OpenAI Responses / Conversations** (`previous_response_id`, server-stored items) can
  shift transcript management to OpenAI only; this project’s multi-vendor fallback chains
  stay **client-assembled** so simulation truth remains in Python/SQLite, not vendor
  conversation storage.

Durable play facts (scene, inventory, relations, **session itinerary**) belong in
deterministic state and Analyst apply (`engine/ese_apply.py`). Episodic retrieval remains
untrusted hint text, not authority over itinerary or location.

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

**No pre-narration referee LLM.** Play uses Python gates only before narration:

**Deterministic, in Python.** Technique permission, requirements, cooldown, and energy
(`_stage_combat_math`). `code_referee.py` blocks characters who cannot act; honours
`systems.rules_validation`; renders via `_build_rule_blocked_turn`.

**Hard rules, code gate + narrator.** Trigger vocabulary (`rule_compiler.py`) narrows
which rules are salient. When triggers match and `evaluate_triggered_hard_rules` can
prove a violation (today: site-scoped named-technique forbids), the turn blocks before
narration with `INVALID_RULE` and charge rollback. Unproven triggered rules still
inject into the narrator prompt; analyst remains the durable backstop.

Rule compile at authoring defaults to **lexical triggers**; pass `use_model=True` to
`compile_rule_text` when synonym expansion is desired.

The three rule layers in play today:

- Authored `world.json` prose: narrator baseline, not a retrieval hit.
- Deterministic Python: technique gates, `code_referee` (cannot-act), and coded hard-rule
  patterns after combat math.
- Optional hard rules from `hard_rules.json` and Rules API rows: compiled triggers;
  pre-narration block when the code matcher applies; otherwise narrator + analyst.

Do not make every social turn expensive merely to compensate for an imprecise gate.
Instead, run cheap deterministic relevance checks on hard-rule triggers.

**Chrono commits.** Band advance and explicit skip commits go through
`engine/chrono/commit.py::apply_chrono_plan` (wraps `commit_chrono_advance`, including
pressure reset and SQLite clock sync). Per-turn `advance_chrono` ticks remain separate.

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

That shrink is already partly done: item grants, status effects, technique costs,
scene occupancy (including arrivals), clock skips, and sticky combat mode are Python
decisions. The extractor focuses on interpretation — mood, relations, knowledge,
agenda, lore — plus residual vitals. Leaving a site drops non-travelers in occupancy;
same-site exit prose does not despawn.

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

Offline CI fixtures (no live LLM, no live embeddings) live in
`tests/gauntlets/`: nDCG@5 and competing-secrets (real FTS + stubbed semantic
ranks), witness / session / Character DM isolation, prompt-injection
neutralization inside `<memory_context>`, dual-charge referee restore,
occupancy retry, spawn allowlist, HP authority vs ghost `/damage`, multi-actor
techniques, authored-secret retrieval firewall, rewind vs deferred analyst,
and turn idempotency. Adversarial ranking fixtures (BM25 saturation, semantic
distractors, milestone collapse, `current_turn` cap, poisoned witness pool,
branch lineage through `retrieve_memory_context`) live in
`tests/gauntlets/test_retrieval_adversarial.py`. `tests/test_memory_hard_eval.py`
remains the optional live-embedder gauntlet.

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
