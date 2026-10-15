# ElephantTavern Backend Integration Audit

> **Historical snapshot (2026-09-18).** Not live design authority. For current
> navigation use [`AGENTS.md`](AGENTS.md) and
> [`docs/architecture/MODULE_MAP.md`](docs/architecture/MODULE_MAP.md); for
> invariants use [`docs/architecture/AGENT_ARCHITECTURE.md`](docs/architecture/AGENT_ARCHITECTURE.md).
> Some paths below are stale (e.g. prompt assembly is the package
> `engine/context/prompts/`, not a `prompts.py` file).

**Date:** 2026-09-18  
**Scope:** Turn pipeline, memory retrieval lanes, deterministic combat math, Analyst/ESE, deferred-analyst identity.  
**Method:** Source indexing against `docs/architecture/` plus mocked multi-turn simulation (`scripts/audit_integration.py`, `tests/test_audit_integration.py`). No live provider calls. No frontend.

**Harness results**

- Integration audit beats: **13/13 passed** (`logs/AUDIT_INTEGRATION.json`)
- Related regression modules: **78 passed** (`test_dpr_pipeline`, `test_epistemic_isolation`, `test_referenced_entities`, `test_analyst_validate_retry`, `test_vitals_delta`, `test_combat_state_analyst`, `test_scene_roster_spawn`, `test_combat_move`, `test_simulate_state_pipeline`, `test_analyst_strict`, `test_prompt_hygiene_sizes`)

Passing a beat means the observed behavior was recorded correctly. Several beats **confirm defects**, not that the product is safe.

---

## 0. Path map (directive vs current tree)

The directive’s names are close. These replacements are the current system:

| Directive name | Current authority |
|---|---|
| `engine/memory_store.py` as a monolith | Public **barrel** over `memory_schema.py`, `memory_identity.py`, `memory_attributes.py`, `memory_events.py` |
| `engine/vitals_apply.py` / `engine/combat_state/` | Both exist. Combat helpers live in `engine/combat_state/__init__.py` |
| `<resolved_physics>` | **Does not exist.** Pre-prompt technique cost is live `stats.energy`, then `<combat_status>` + `<active_entities>` vitals |
| `LAW_7` as “off-scene NPCs cannot speak” | `LAW_7` in `engine/context/runtime.py` is **idle roster actors**. Off-scene speak-ban is the `<referenced_entities>` header |
| Lane B FTS + `witnesses_json` | **Intent only** (`retrieve_witnessed_episodic`). Narrator Lane B (`retrieve_memory_context`) is session-scoped BM25+RRF with **no** witness filter |
| DPR `tier3` | Social mode → `tier3`. Combat → `tier2`. Kinetic input forces combat **before** `combat_active` |
| Sync Analyst | Default HTTP play sets `defer_analyst=True` unless `systems.analyst_strict` |

Canonical turn order is `TurnPipeline.run` in `engine/pipeline/turn.py` (public import `engine.pipeline`; not older stage tables). Live session is `GAME_SESSION` in `api/state.py`. Post-turn persist + deferred Analyst: `api/play_runtime.py`. Prompt assembly: package `engine/context/prompts/` (`build_prompt` in `assemble.py`; shim `prompt_assemble.py`).

---

## 1. Execution trace — downtime → combat

This is the observed path for a world Play session (Ashfall Crossing, Jordan + Mira). Inline Analyst was used in the diagnostic (`defer_analyst=False`) so `combat_active` is visible on the same turn. Default HTTP play defers that write; see §3.1.

### 1.1 Process objects that mutate

| Store | Role during a turn |
|---|---|
| `GAME_SESSION["context"]` | Immediate truth: roster dicts, `scene`, `combat_active`, `turn_count`, inventories, cooldowns, statuses, `_pending_turn` |
| `GAME_SESSION["turn_log"]` | Provisional drafts; Analyst diagnostics patched later |
| SQLite `save_sessions` / `session_turns` | Autosave after HTTP persist |
| SQLite `events` + `events_fts` | Episodic rows, ESE ledger, witness JSON |
| SQLite versioned `attributes` / `relations` | Analyst-applied durable facts |
| `StateManager` | Authored catalogs, Lane M FTS, Lane A NCE — not playthrough HP |

### 1.2 `TurnPipeline.run` order (current)

```
preflight slash commands
ingest player turn + fast-path heuristic
_stage_combat_math          # named technique CE/cooldown on live roster
_stage_occupancy_encounter  # travel extract + occupancy; blocked if combat_active
_prep_validation_context    # code_referee, hard-rule gate, DPR
_stage_parallel_referee_intent
hard-rule block? → return (restore technique snapshot)
_stage_llm_narration        # build_prompt then narrator
  turn_count += 1
  ghost /damage|/heal collected, not applied yet
_stage_post_turn_sync
  sync_incapacitation_from_hp
  analyst (inline or defer payload)
  cooldown/status ticks
  push_state_to_db (skipped while defer_analyst)
  chrono + post-narration location extract
HTTP persist_turn_from_data
  append turn_log, autosave
  launch_deferred_analyst(snapshot)  OR write_turn_checkpoint
next /api/turn: commit_pending_turn_to_history (episodic)
```

Older docs that place state sync *before* narration are obsolete.

### 1.3 Recorded three-turn trace

From `downtime_to_combat_trace`:

| Turn | Player | DPR | LLM tasks | `combat_active` after turn | `turn_count` |
|---|---|---|---|---|---|
| 1 social | `Hey Mira, you ready?` | social / tier3 | `narrator` only | `false` | 1 |
| 2 opening hit | `*I punch Mira.*` | combat / tier2 (`kinetic_input`) | `referee`, `narrator` | `true` (inline Analyst `combat_state`) | 2 |
| 3 hold | `I hold my ground.` | combat (flag, not kinetic) | `referee`, `narrator` | `true` | 3 |

Intent never ran: one NPC → `single_npc_no_coordination`.

Turn 1 Analyst skipped (`no_material_change`). Turn 2 Analyst ran because DPR combat is a material-state signal (`_turn_has_material_state_signal` → `combat_mode`).

### 1.4 What actually flipped `combat_active`

`resolve_dpr` does **not** write `combat_active`. On the opening punch:

1. `_looks_like_active_combat` sets `kinetic_input=True` → DPR `combat` for **this** prompt (tactical protocol, referee eligible).
2. Narrator still sees `combat_active=False` in the context dict (`kinetic_one_npc_combat` recorded `combat_active: False` in DPR while mode was already combat).
3. After narration, Analyst `combat_state` / `vitals_delta` / hostile signal goes through `ese_apply._derive_combat_active`.
4. Only then is `context["combat_active"] = True` published (inline) or queued on a snapshot (deferred).

So “tactical mode” is two clocks: **DPR for this prompt**, **`combat_active` for the next turn and occupancy**. Occupancy is blocked only by the flag, not by kinetic DPR. A first punch at a new site can still schedule an arrival.

### 1.5 SQLite vs RAM on this transition

**Always on live RAM before the prompt (named technique only):** `commit_technique_use` mutates `state.stats.energy` and cooldowns in `_stage_combat_math`. The diagnostic charged Caldera Sprint **8** Stamina (Ashfall Standard `ability_tiers` catch-all; the catalog card has no `mechanics.energy_cost`) and `build_prompt` saw **92** in `<combat_status>`.

**Analyst-owned, after narration:** HP, `combat_active`, spawn/despawn, mood, relations. With `defer_analyst=True` (default HTTP), those wait for `launch_deferred_analyst`. `persist_applied_ese_ops` is one `memory_transaction`. Live merge is `merge_character_roster_from_snapshot` and **requires** matching session id, `analyst_generation`, regen nonce, draft index, and `live_turn == turn_no`.

**Episodic memory:** `_pending_turn` is set in post-sync; `events`/`events_fts` get the previous provisional turn only when the **next** accepted `/api/turn` calls `commit_pending_turn_to_history`. Regenerations do not become canonical.

---

## 2. Area-by-area verification

### 2.1 Chat & DPR routing

**Social, 1 NPC** (`Hey Mira, want to walk down to the gate?`)

- DPR `social` / `tier3`, `npc_count=1`
- Referee skipped `dpr_social_mode`
- Intent skipped `dpr_social_mode`
- LLM tasks: **`['narrator']` only**
- Single-pass Narrator: yes (`llm_stages.narrator=True`)

**Physical attack, 1 NPC** (`*I punch Mira in the ribs.*`)

- DPR `combat` / `tier2` via `kinetic_input`, **not** via `combat_active` (still false at DPR time)
- Intent skipped `single_npc_no_coordination` — **no** intent LLM
- Referee **ran** (`rules_present`): Ashfall `world.json` is non-empty. Skip would only happen with empty world rules, `token_economy.skip_validation_llm` (aggressive preset only), or no triggered hard rules in social mode
- Mundane punch does not charge energy (`100→100`)
- After inline Analyst: `combat_active=True`

**Physical attack, 2 NPCs** (Ren added)

- Intent **ran** (`2_active_npcs`)
- Tasks: `['referee', 'intent', 'narrator']`

**Named technique** (`/use Caldera Sprint`)

- `is_combat_move=True` → combat DPR even without kinetic verbs
- CE deducted **before** `build_prompt` (`100→92`, `energy_at_prompt=92`)
- No `<resolved_physics>` tag. Cost is visible in `<combat_status>` and character vitals under `<active_entities>`
- `<logic_constraints>` listed allowed techniques, not resolved physics

**Referee nuance (not in the original prompt):** `_should_skip_referee` after social still runs the LLM when compiled hard-rule vocabulary hits (`hard_rule_triggered`). Residual D4 remains: an uncatalogued named ability on a social line with no trigger words never reaches the referee.

### 2.2 Memory & lore (Lane B / A / R / M)

**Lane R — off-scene mention (`Ren Carver` while roster is Jordan + Mira)**

- `<referenced_entities>` injected a 120-char appearance blurb
- Header: *cannot act, speak, or spawn stats; do not duplicate `<active_entities>`*
- Ren **absent** from `<active_entities>`
- `LAW_7` **is present**, but it governs **idle on-roster NPCs**, not Lane R. Kernel law 7 in `library.yaml` is inventory passivity. Off-scene mute is the referenced-entities header, not LAW_7

**Lane B — narrator episodic**

- `retrieve_memory_context` → `events_fts` BM25 fused with sqlite-vec (RRF). **No `witnesses_json` predicate**
- A Jordan-only event (`witnesses=["Jordan Reed"]`, watchword `cinder-nine`) **was injected** into the narrator prompt (`narrator_turns=[4]`)
- This is narrator omniscience over **session history**, not over the current scene’s witnesses. An NPC who was absent can be written as if the narrator “knows” a private whisper

**Witnessed BM25 (intent Lane)**

- `search_events_bm25_witnessed` / `retrieve_witnessed_episodic` **does** filter `events_fts` with `json_each(witnesses_json)`
- Mira: `mira_turns=[]`. Jordan: `jordan_turns=[4]`
- Empty `'[]'` is nobody; SQL `NULL` remains public (legacy). Confirmed in `tests/test_epistemic_isolation.py`

**Intent cross-NPC leak (confirmed)**

- `build_decision_prompt` concatenates **every** NPC’s witnessed-memory block into **one** planner prompt
- `intent_cross_npc_leak=True`: Mira’s planner saw Jordan-only `watchword` text even though Mira’s own BM25 returned nothing
- This is the practical “telepathic NPC” bug for combat/intent turns. Narrator Lane B is a second, broader leak into prose

**Lane A (NCE)** and **Lane M (technique FTS)** run from `StateManager.run_retrieval_bundle` during `build_prompt`. Graph relation retrieval is off the narrator path (`include_graph=False`). Secrets stay off narrator unless the player/`world` is an audience.

**Lane B vs the directive:** the directive’s “does Lane B query `events_fts` using `witnesses_json`?” answer is **no**. That filter is intent-only.

### 2.3 Combat mechanics & deterministic state

**Named technique CE**

- `_stage_combat_math` → `commit_technique_use` before occupancy, referee, intent, and prompt
- Blocked uses charge nothing; player charge is snapshotted and restored on a later hard-rule block
- Catalog `caldera-sprint` has no `mechanics` object; Ashfall `ability_tiers` Standard (`triggers: [""]`) supplies cost 8 / cooldown 0. `ember` in `ember-lance` matches the Ash-rite tier (15/1) by substring
- Result is **not** `<resolved_physics>`. It is live stats + `<combat_status>`

**HP → 0**

- `apply_vitals_delta` clamps HP to `max(0, …)`, then `sync_incapacitation_from_hp` appends `Incapacitated`
- Fatal severity zeros current HP; events: “took 100 damage” / “is defeated”
- Pipeline also calls `sync_incapacitation_from_hp` in `_stage_sync_math` **before** Analyst, so same-turn HP from Analyst is handled inside `apply_vitals_delta`, not that earlier sync
- `code_referee.evaluate` only tests the **player** actor. A defeated NPC does not block the player turn

**Defeated NPCs are not removed from intent**

- `_should_skip_intent` counts all non-player roster entries. A dead Mira + living Ren still yields `2_active_npcs`
- `build_decision_prompt` still emits a `## Mira Ashford` planning slot (`intent_still_has_mira=True`)
- `<combat_status>` labels `[DEFEATED - cannot act or speak]`
- `suppress_defeated_dialogue` only drops lines matching `Name: "…"` or `Name said, "…"`. Structured narration’s legacy flatten is **just** `"text"` (`format_segment_as_legacy_text`). **Defeated speech in the structured JSON path is not stripped from `final_output`.** UI panels still carry speaker ids from `segments_to_panels`

### 2.4 Analyst & ESE

**Damage + leave-the-room (canned extractor JSON)**

Pragmatic schema accepted both ops in one extract:

```json
{ "type": "vitals_delta", "entity": "Mira Ashford", "impact_severity": "medium", … }
{ "type": "despawn_entity", "entity_id": "mira_ashford", … }
```

- Both `committed: true`
- `apply_ese_ops` applied HP then `remove_entity_from_active_scene`
- Live roster after persist: `['Jordan Reed']` only
- `vitals_delta`, `despawn_entity`, `spawn_entity`, `location.current`, `inventory.*`, `time_skip` **bypass** the 8B validator (`_physical_validator_bypass`). Mood/relations still go through it

**Malformed JSON**

- `parse_analyst_extraction` → `[]`
- `execute_analyst_pipeline` returns `status=skipped` (“Extractor returned no durable changes”)
- **No SQLite event rows** (`events=0`)
- No auto-heal loop on parse failure

**Validator contradiction (default play)**

- `analyst_validate_retry` is **off** unless Strict Mode
- One extract + one validate; contradicted mood flagged `contradiction`, `committed=False`
- Dropped; not written

**Strict Mode retry**

- `enable_strict_analyst_runtime` sets `analyst_validate_retry=True` and forces inline Analyst (`defer_analyst=False`)
- Observed: extract → validate contradiction → corrective re-extract → validate clean → mood `irritated`
- Max retries default 1, cap 3 (`token_economy.analyst_validate_max_retries`)

**Default HTTP Analyst**

- `defer_analyst_for_systems` → `True` unless `analyst_strict`
- Snapshot runs `persist_changes=False` (RAM on copy)
- SQLite + live merge only if identity still matches
- If identity fails **after** persist, `purge_session_memory_after_turn` and merge is skipped (`KNOWN_DEFECTS.md` ESE residual)

---

## 3. Vulnerability identification

Severity is simulation-truth impact, not crash rate.

### 3.1 High — deferred Analyst vs the next user turn

**What:** Default play returns the HTTP turn, then runs Analyst on a daemon thread. `session_mutation` is released after persist launches that thread. The next `/api/turn` is allowed immediately.

**Identity guard works** (`deferred_analyst_stale_turn`): after `turn_count` advanced to 4 and `analyst_generation` bumped, persist did **not** run and live `combat_active` stayed `False` even though the snapshot had `True`.

**Why it still hurts:** the guard prefers **drop** over **corrupt**. Opening-hit HP, `combat_active`, despawn, and mood from turn N vanish if turn N+1 starts first. The player already saw the punch land. Occupancy and DPR on N+1 still see downtime unless the new line is itself kinetic.

**Also:** `_stage_sync_math` skips `push_state_to_db` while `defer_analyst=True`. Technique CE is already on live RAM (good), but Analyst vitals are not. The worker still **calls the extractor LLM** before the identity check that would skip persist (`_still_same_session` only), so you pay for work you will throw away.

**Files:** `api/play_runtime.py` (`launch_deferred_analyst`), `api/routers/play.py`, `engine/play_profile.py::defer_analyst_for_systems`, `engine/roster_merge.py`

### 3.2 High — shared intent prompt is telepathic

Per-NPC BM25 is correct. `build_decision_prompt` then pastes every NPC’s `**Witnessed memory:**` into one planner request. Mira, who failed the witness filter, still sees Jordan’s private watchword when both are on the roster and intent runs (2+ NPCs, combat).

**Files:** `engine/context/runtime.py::_witnessed_memory_lines_for_npc`, `build_decision_prompt`

### 3.3 Medium — narrator Lane B ignores witnesses

`retrieve_memory_context` has no `witnesses_json` clause. Private, witnessed events become `<memory_context>` for the scene narrator. Kernel “NO MIND READING” only covers **player thoughts**, not off-witness episodic rows.

**Files:** `engine/memory_retrieval.py::retrieve_memory_context`, `engine/context/runtime.py` (Lane B assembly)

### 3.4 Medium — defeated NPCs still plan and can still speak (structured path)

- Intent roster is not filtered by `is_defeated` / `Incapacitated`
- `suppress_defeated_dialogue` does not match structured-panel flatten (`"line"` with no speaker)
- Dialogue panels from `segments_to_panels` still include speaker

**Files:** `engine/pipeline/__init__.py::_should_skip_intent`, `engine/context/runtime.py::build_decision_prompt`, `engine/combat_state/__init__.py::suppress_defeated_dialogue`, `engine/narration_panels/splice.py::format_segment_as_legacy_text`

### 3.5 Medium — `combat_active` lags one Analyst commit (by design, but occupancy/DPR diverge)

Kinetic DPR is immediate; occupancy and “I wait” social follow-ups key off `combat_active`. Combined with 3.1, a punch then wait can go fully social if the deferred worker has not merged.

**Files:** `engine/pipeline/__init__.py::resolve_dpr`, `engine/encounter.py`, `engine/ese_apply.py::_derive_combat_active`

### 3.6 Low–medium — prompt bloat / leftover channels

Observed on a social `You cold?` prompt (~7390 chars user message):

| Tag | Status |
|---|---|
| `<resolved_physics>` | Unused (never emitted) |
| `<music_mood>`, `<world_update>`, `<analysis>` | Not in user prompt; still parsed from raw narrator XML in `TurnPipeline` |
| `<defeated_npcs>` | Gone (hygiene test asserts absence) |
| `<logic_constraints>` | Always present; social turn often `Allowed techniques for Jordan Reed: caldera-sprint` or `No additional technique constraints loaded.` |
| `<combat_status>` | Injected in **social** downtime whenever roster has HP/energy |

System prompt is still uncounted by the user-message hard cap (residual A3).

**Files:** `engine/context/runtime.py` (assembly around `mechanics_block` / `combat_status_text`), `engine/pipeline/__init__.py` (`_AUX_NARRATOR_TAG_NAMES`, `scene_update` / `music_mood` regex)

### 3.7 Low — first-turn few-shot contamination

Turn-console on a social “Hey Mira” used a **Rite of Unbinding boss** world example (`source=world`). Combat punches used the Caldera Rim ambush example. World `examples.json` keyed by `tier3`/`tier2` can yank downtime into a fight vignette. Pipeline already prefers generic few-shot only on regen reprime.

**Files:** `engine/pipeline/__init__.py::_stage_llm_narration`, world `examples.json`

### 3.8 Already guarded (do not re-open as new)

- D8-style live-session lock: mutating routes take `session_mutation` (HTTP 409). Not a general SQLite lock; not multi-user.
- Deferred identity is generation + nonce + draft + exact turn, not session-id only.
- Empty `'[]'` witnesses ≠ public.
- Spawn cannot mint; occupancy/player `/spawn` allowlist only.
- Player mood is owned (`PLAYER_MOOD_OWNED_FLAG`).
- Narrator ghosts limited to `/damage` `/heal`, skipped if Analyst already applied that vitals class.

---

## 4. Strict code recommendations

Ordered by simulation-truth impact. Each item is a concrete change, not a slogan.

### 4.1 Do not drop Analyst commits just because the next turn started

**`api/play_runtime.py` — `launch_deferred_analyst`**

- Run the identity check **before** `execute_analyst_pipeline`. If `live_turn != turn_no` or generation moved, return without an LLM call.
- Do **not** treat “next turn exists” as “discard turn N’s ESE”. Queue a **turn-scoped** apply: persist ESE against session+turn N, then merge only fields that cannot collide (or merge into the draft snapshot stored on `turn_log[N]`, not onto a newer live roster).
- Minimum viable fix: hold `session_mutation` until the deferred worker finishes **or** run Analyst inline whenever `combat` DPR / named technique / pending ghosts / occupancy spawn fired this turn.

**`engine/play_profile.py`**

- Consider `defer_analyst=False` automatically when `diagnostics.dpr.mode == "combat"` even if Strict Mode is off.

**Test:** extend `beat_deferred_analyst_stale_turn` so a punch’s `combat_active` still lands on the turn-N draft after turn N+1 has begun.

### 4.2 Isolate witnessed memory per NPC in the intent call

**`engine/context/runtime.py::build_decision_prompt`**

- Stop concatenating all `**Witnessed memory:**` blocks into one prompt **or**
- Split intent into per-NPC calls (costly) **or**
- Label each block `VISIBLE ONLY TO {name}; other NPCs must not use this` **and** strip other NPCs’ memories from each subject’s section if you keep a single JSON object (models ignore the label).

The correct fix is structural: Mira’s request must not contain Jordan-only rows. Reuse `retrieve_witnessed_episodic` per NPC into **separate** user messages if the provider supports it; otherwise run intent only for NPCs who need coordination **without** packing foreign witness text.

**Test:** `intent_cross_npc_leak` must become false in `beat_lane_b_unwitnessed_vs_intent`.

### 4.3 Decide Lane B’s epistemic contract and implement it

**`engine/memory_retrieval.py::retrieve_memory_context`**

If the narrator is omniscient over **session** history, document that and stop calling Lane B “witness-scoped”.

If NPCs must not be narrated from unwitnessed events:

- Add a narrator filter: inject only events whose `witnesses_json` intersects the **current** scene roster (or `NULL` legacy public rows).
- Keep `retrieve_witnessed_episodic` for intent.

**Test:** Jordan-only watchword must not appear in `build_prompt` while Mira is on stage unless Jordan is the sole audience of that prose.

### 4.4 Suppress defeated actors at the planner and the panel layer

**`engine/pipeline/__init__.py::_should_skip_intent` / `_active_npc_roster`**

- Exclude `is_defeated(c)` from the coordination count and from `build_decision_prompt`.

**`engine/combat_state/__init__.py`**

- Filter structured `dialogue[]` by speaker **before** splice (`engine/narration_panels/dispatch.py` / pipeline after `parse_narration_response`).
- Do not rely on `suppress_defeated_dialogue` regex against `"text"`-only flatten.

**`engine/narration_panels/splice.py`**

- Either put `Speaker: "text"` back into legacy flatten so the existing suppressor works, or delete the regex path and filter panels only.

**Test:** fatal Mira + living Ren → intent skip or single-NPC skip; no Mira dialogue panel.

### 4.5 Align occupancy with kinetic DPR

**`engine/encounter.py` / `_stage_occupancy_encounter`**

- Treat `diagnostics.dpr.mode == "combat"` (or `kinetic_input` / `_combat_technique_turn`) as a combat block, not only `context["combat_active"]`.
- Stamp `_encounter_last_location` policy stays as-is for combat blocks (do not mark site seen).

### 4.6 Cut unused prompt mass

**`engine/context/runtime.py`**

- Omit `<logic_constraints>` when there is no retrieved technique body (do not emit `No additional technique constraints loaded.`).
- Emit `<combat_status>` only when `combat_active` or DPR combat / named technique this turn.

**`engine/pipeline/__init__.py`**

- Drop `music_mood` / `world_update` / `analysis` parsing if structured JSON is the contract; keep `scene_update` only if something still emits it (structured schema does not).

### 4.7 Technique cost authoring

**`library/techniques.json` (Ashfall cards)**

- Put real `mechanics.energy_cost` / `cooldown` on `caldera-sprint`, `ember-lance`, `ash-veil`. Relying on `ability_tiers` `""` catch-all makes every unmatched name cost 8.

### 4.8 Contradiction / malformed JSON (no silent world mutation — keep this)

Current drop-on-parse and drop-on-contradiction (non-strict) is correct. Do **not** auto-commit invalid JSON. Strict retry is enough. Add a player-visible Logs chip when extract JSON fails so “nothing changed” is not confused with “Analyst ran clean.”

---

## 5. GAME_SESSION mutation checklist (opening punch, default deferred HTTP)

| Step | RAM `GAME_SESSION["context"]` | SQLite |
|---|---|---|
| Combat math | energy/cooldowns if named technique | none |
| Occupancy | roster + `pending_encounter` if site change and not `combat_active` | none |
| DPR | `_dpr_mode`, diagnostics only | none |
| Narration | `turn_count += 1`, `scene` if XML `scene_update` (legacy), `style_sample` | none |
| Post-sync | `_pending_turn`, event_log, cooldown ticks, chrono | `push_state_to_db` **skipped** while deferred |
| HTTP persist | `turn_log` append | `save_sessions` autosave; checkpoint **delayed** |
| Deferred worker (if identity matches) | merge roster, `combat_active`, `scene`, chrono, mutes | `persist_applied_ese_ops` one transaction; then checkpoint |
| Deferred worker (if next turn won the race) | **no merge** | **no persist** (or persist-then-purge if identity flips mid-write) |
| Next `/api/turn` | history + episodic commit of previous pending | `events` + `events_fts` for turn N-1 |

---

## 6. Test artifacts

| Artifact | Purpose |
|---|---|
| `scripts/audit_integration.py` | 13 mocked integration beats |
| `tests/test_audit_integration.py` | CI wrapper |
| `logs/AUDIT_INTEGRATION.json` | Last script run |
| Existing `tests/test_dpr_pipeline.py`, `test_epistemic_isolation.py`, `test_analyst_validate_retry.py`, `test_scene_roster_spawn.py` | Unit contracts this audit relied on |

Re-run:

```text
python scripts/audit_integration.py
pytest tests/test_audit_integration.py -q
```
