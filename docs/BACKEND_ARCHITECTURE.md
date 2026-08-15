# ElephantTavern — Backend Architecture

**Authoritative reference for the simulation engine:** LLM pipeline, SQLite memory graph, world data, API runtime, retrieval lanes, and deterministic game logic.

This document covers **backend only** (Python engine, FastAPI, databases, model routing). For player-facing UI flows see [USER_GUIDE.md](./USER_GUIDE.md). For data authoring see [DATA_GUIDE.md](./DATA_GUIDE.md). For a shorter debugging map see [TECHNICAL_GUIDE.md](./TECHNICAL_GUIDE.md).

---

## Table of contents

1. [Design principles](#1-design-principles)
2. [Repository map](#2-repository-map)
3. [Runtime model](#3-runtime-model)
4. [Data layers](#4-data-layers)
5. [HTTP API surface](#5-http-api-surface)
6. [Session initialization](#6-session-initialization)
7. [Turn pipeline](#7-turn-pipeline)
8. [Combat and vitals math](#8-combat-and-vitals-math)
9. [LLM tasks and routing](#9-llm-tasks-and-routing)
10. [Turn tiers and stage gating](#10-turn-tiers-and-stage-gating)
11. [System prompt assembly](#11-system-prompt-assembly)
12. [Narrator user prompt](#12-narrator-user-prompt)
13. [NPC intent prompt](#13-npc-intent-prompt)
14. [Referee and hard rules](#14-referee-and-hard-rules)
15. [Retrieval lanes](#15-retrieval-lanes)
16. [Analyst pipeline](#16-analyst-pipeline)
17. [Session memory](#17-session-memory)
18. [Embeddings](#18-embeddings)
19. [Character DM and sandboxes](#19-character-dm-and-sandboxes)
20. [Personas, roster, and play profiles](#20-personas-roster-and-play-profiles)
21. [Studio backend](#21-studio-backend)
22. [Import and card ingest](#22-import-and-card-ingest)
23. [Session persistence, rewind, and branch](#23-session-persistence-rewind-and-branch)
24. [Slash commands](#24-slash-commands)
25. [Agenda system](#25-agenda-system)
26. [Token economy and prompt budget](#26-token-economy-and-prompt-budget)
27. [Configuration stack](#27-configuration-stack)
28. [Diagnostics and observability](#28-diagnostics-and-observability)
29. [Known gaps and design notes](#29-known-gaps-and-design-notes)

**Appendices**

- [A. Retrieval lane summary](#appendix-a--retrieval-lane-summary)
- [B. Turn flow diagram](#appendix-b--turn-flow-diagram)
- [C. SQLite schema overview](#appendix-c--sqlite-schema-overview)
- [D. File index](#appendix-d--file-index)

---

## 1. Design principles

ElephantTavern separates two concerns:

| Concern | Source of truth | Consumer |
|--------|-----------------|----------|
| **Creative narration** | LLM with a large, structured prompt | Player-facing prose |
| **Simulation truth** | SQLite memory graph + in-memory character `state` | Combat math, inventory, relations, hard rules, episodic retrieval |

**Core rules:**

- **Data is law; the LLM is the camera.** Authoritative HP, CE, techniques, cooldowns, and inventory are enforced in Python before and after narration.
- **KV-cache stability.** Stable prompt blocks (world scaffolding, cast profiles) appear *before* volatile blocks (history, user action, turn frame).
- **Permission gating.** Techniques and abilities are never invented; retrieval is filtered by what the PC is allowed to use.
- **Layered retrieval.** Multiple lanes (NCE lore, technique FTS, episodic memory, dialogue bank, referenced entities) feed different XML tags — not one undifferentiated blob.
- **Skip logic.** Cheap heuristics and `context["systems"]` toggles avoid LLM calls when they add little value.
- **Separation of combat prose and math.** The narrator writes fights naturally; the post-turn Analyst extracts `vitals_delta` severity categories; Python maps severity → HP via world `system_math.damage_tiers`.

---

## 2. Repository map

| Path | Role |
|------|------|
| `api/_app_main.py` | FastAPI app: init, turn, sessions, Studio, import, settings |
| `api/init_runtime.py` | Init helpers: roster tagging, scene sanitization, DM bootstrap |
| `engine/pipeline/__init__.py` | `TurnPipeline` — per-turn orchestration |
| `engine/context/runtime.py` | `create_context`, `build_prompt`, `build_decision_prompt`, tiers, token economy |
| `engine/prompts/library.yaml` | Kernel laws, combat/dramatic/social protocols, style constraints |
| `engine/llm_router.py` | Unified `ask` / `ask_sync` / `ask_stream` with provider fallbacks |
| `engine/_model_config.py` | Per-task routing defaults + SQLite overrides (`model_config` shim) |
| `engine/state_manager.py` | World load, techniques catalog, RAG, NCE, dialogue bank |
| `engine/nce/` | NCE compiler, FTS index, activation, `NceEngine` |
| `engine/technique_retrieval.py` | Lane M — FTS5 over techniques |
| `engine/character_storage.py` | Per-file library/world character JSON + megafile migration |
| `engine/referenced_entities.py` | Lane R — off-scene mention blurbs |
| `engine/memory_store.py` | SQLite schema: entities, attributes, relations, events, rules |
| `engine/memory_retrieval.py` | Hybrid episodic retrieval (semantic + BM25 + graph) |
| `engine/analyst.py` | Post-turn extraction pipeline |
| `engine/vitals_apply.py` | Deterministic HP/CE/condition from `vitals_delta` |
| `engine/combat_state/` | Incapacitation sync, combat status blocks, defeated NPC filtering |
| `engine/dialogue_bank.py` | Ensemble dialogue JSONL selection |
| `engine/hard_rules.py` | Referee prompt + verdict parsing |
| `engine/_prompt_budget.py` | Waterfall char allocation for NCE/RAG/memory |
| `engine/embedding.py` | Pluggable embedder (Ollama / OpenAI / Gemini / auto) |
| `engine/session_store.py` | Saved chat sessions (turn log, metadata, FTS) |
| `engine/_dm_sandbox.py` | Per-chat Character DM sandbox worlds (`dm_*`) |
| `engine/studio_analyst.py` | Studio seed extraction (architect route) |
| `engine/studio/world_authoring.py` | World save, lint, bundle, reload |
| `engine/agenda_manager.py` | NPC agenda tick (post-analyst LLM calls) |
| `engine/chat.py` | Slash commands, `is_combat_move`, technique cost |
| `engine/narration_panels.py` | Parse narration → UI panel structures |
| `engine/narration_checks.py` | Post-narration grounding checks (NPC roster) |

---

## 3. Runtime model

### In-memory session

`GAME_SESSION` in `api/_app_main.py` holds the active play session:

```python
GAME_SESSION = {
    "context": { ... },      # play context dict (see create_context)
    "turn_log": [ ... ],     # persisted turn history
    "session_id": "...",
    "session_label": "...",
    "latest_turn_runtime": ...,
    "studio_dirty": bool,    # hot-reload world from disk on next turn
}
```

Single active game context per server process (local-first model).

### Play context (`create_context`)

Created on `POST /api/init`. Key fields:

| Field | Purpose |
|-------|---------|
| `state_manager` | `StateManager` for active world |
| `characters` | Active roster (dicts with `name`, `state`, techniques, etc.) |
| `user_character` | Canonical player token (id slug or persona id) |
| `user_character_label` | Display name for prompts (`{{user}}` expansion) |
| `scene` | Current scene description string |
| `history` | Alternating user + narrator lines for prompt |
| `turn_count` | Integer; incremented at end of narration stage |
| `systems` | Feature toggles (see §7) |
| `token_economy` | Merged preset caps (RAG, history, max tokens, skip flags) |
| `memory_session_id` | SQLite memory session for episodic events |
| `chat_mode` | `"character_dm"` or absent (world play) |
| `memory_isolated` | Blocks shared-world DB writes; DM uses sandbox-only analyst |
| `persona_id` | Optional linked persona record |
| `important` | Pinned memory strings (`<pinned_memory>`) |
| `inference` | Session temps, optional model override |
| `rp_style` | `balanced` / `romance` / `slice` / `tactical` |
| `nce_active` | Serialized NCE chunk salience for cross-turn decay |
| `nce_muted_entries` | User-muted lore entry ids |

`ENGINE_USER_PROMPT_FORMAT = "2026.07"` — stamped in `<context_manifest>` for cache/debug.

---

## 4. Data layers

### World files (`worlds/<id>/`)

| File | Purpose |
|------|---------|
| `config.json` | World metadata, `nce`, `rag`, `dialogue_bank`, `system_math`, `system_runtime` |
| `world.json` | World rules strings, `sections`, `intro_message`, `default_scene` |
| `characters/<id>.json` | Stub (`{"_link": true}`), `_patch`, override, or persona instance |
| `techniques.json` | Technique definitions / patches |
| `items.json` | Item catalog / patches |
| `examples.json` | Tier few-shot narration examples |
| `dialogue_exchanges.jsonl` | Ensemble dialogue bank |
| `nce_index.json` | Compiled NCE cache |
| `lorebooks/*.json` | SillyTavern-style lore entries |
| `universe.json` | Cross-world progression (optional) |
| `characters.json` | **Legacy** monolith (migrated to per-file on first load) |

### Global library (`library/`)

| Path | Holds |
|------|-------|
| `characters/<id>.json` | Canonical character/persona records |
| `techniques.json` | Technique definitions |
| `items.json` | Item definitions |
| `tracks/` | Shared BGM metadata |

Worlds store **IDs** in `config.json` (`techniques`, `items`, character stubs). `StateManager` merges library + world patches at load.

### SQLite (`saves/engine.db`)

Single database file shared by:

1. **Memory graph** (`memory_store.py`) — simulation truth
2. **Model routing** (`_model_config.py`) — per-task provider chains + token budget
3. **Session store** (`session_store.py`) — turn logs, metadata, FTS search

See [Appendix C](#appendix-c--sqlite-schema-overview) for table list.

### In-memory character state

Each roster entry is a dict:

```json
{
  "name": "Maki Zenin",
  "id": "maki",
  "appearance": "...",
  "base_techniques": ["polearm_strike"],
  "state": {
    "stats": { "hp": 100, "max_hp": 100, "energy": 50 },
    "conditions": [],
    "cooldowns": {},
    "inventory": [],
    "relationships": { "Jack Doyle": "hostile" },
    "unlocked_techniques": []
  }
}
```

`push_state_to_db()` mirrors vitals/location/inventory into SQLite attributes before narration. Analyst and slash commands update both in-memory `state` and DB (unless `memory_isolated`).

---

## 5. HTTP API surface

**Entry:** `uvicorn api._app_main:app` (or `api:app` shim if present).

Grouped by responsibility (not exhaustive of every Studio helper):

### Play runtime

| Endpoint | Role |
|----------|------|
| `POST /api/init` | Create session context, bootstrap turn 0 |
| `POST /api/turn` | Run `TurnPipeline` (optional `stream: true` → NDJSON) |
| `POST /api/turn/regenerate` | Re-run narration for latest turn |
| `POST /api/turn/patch_latest` | Patch latest turn panels/text |
| `POST /api/reset` | Clear active session |
| `POST /api/park` | Park session without full reset |
| `GET /api/session/live` | Live session metadata |
| `GET /api/health` | Health probe |

### Sessions

| Endpoint | Role |
|----------|------|
| `POST /api/save` | Persist turn log + context snapshot |
| `POST /api/load` | Restore session |
| `GET /api/sessions` | List saves |
| `GET /api/sessions/search` | FTS search over turn text |
| `POST /api/session/rewind` | Truncate to turn N |
| `POST /api/session/branch` | Fork save at turn |
| `GET /api/export/{id}` | Export session JSON |
| `POST /api/import` | Import session JSON |

### World and catalog

| Endpoint | Role |
|----------|------|
| `GET /api/worlds` | World list |
| `GET /api/home/catalog` | Featured worlds + deploy metadata |
| `GET /api/world_lore` | World rules text |
| `GET /api/world_config` | World config.json |
| `GET /api/roster` | World character list |
| `POST /api/authoring/create-world` | Scaffold new world bundle |

### Memory and rules

| Endpoint | Role |
|----------|------|
| `GET /api/rules/{scope}/{scope_id}` | Hard rules CRUD |
| `POST /api/memory/analyst/revert` | Revert analyst commit |
| `POST /api/context/patch_character` | Patch in-session character state |

### Settings and admin

| Endpoint | Role |
|----------|------|
| `GET/POST /api/settings/models` | Model routing chains |
| `POST /api/admin/backfill-embeddings` | Re-embed events |

### Studio (authoring backend)

| Endpoint | Role |
|----------|------|
| `GET/POST /api/studio/character/*` | Character CRUD, link, promote |
| `GET/POST /api/studio/world/*` | World save, lint, export, import |
| `POST /api/studio/analyst/character` | LLM seed → character JSON |
| `POST /api/studio/analyst/world` | LLM seed → world bundle |
| `POST /api/import/card` | SillyTavern card ingest |

---

## 6. Session initialization

**Endpoint:** `POST /api/init`

### World play

1. `StateManager(world_name=...)`
2. Optional `persona_id` → `provision_persona_world_instance` + hydrate roster
3. Resolve player + NPC tokens from `characters[]` into `active_chars`
4. **Persona play:** merged library mind + world patch mechanics
5. **World character play:** full NPC sheet as PC (deploy uses one or the other)
6. `create_context(...)` with `systems` defaults; persona semantic bootstrap into memory when `persona_id` set
7. Optional `world.json` `intro_message` → bootstrap turn 0 panel
8. `default_scene` from config preferred over intro prose for scene label

### Character DM

1. `provision_dm_sandbox(source_world_id, target_char_id)` → private `worlds/dm_<hash>/`
2. Runtime world becomes sandbox id
3. Target NPC injected; player is persona or `you` + `user_character_label`
4. Requires real player name (`user_character_label` or persona name)
5. `memory_isolated = True` — blocks shared-world DB pollution
6. `first_message` from character card → bootstrap opening; `{{user}}`/`{{char}}` expanded

### Bootstrap turn

If world intro or character `first_message` exists, API returns `bootstrap_turn` (turn 0, `bootstrap: true`) prepended to `turn_log`.

### Systems toggles at init

| Key | Default (world play) | When `false` |
|-----|---------------------|--------------|
| `rules_validation` | `true` | Skip referee LLM |
| `npc_intent` | `true` | Skip intent LLM |
| `analyst` | `true` | Skip post-turn analyst |
| `memory` | `true` | Skip episodic retrieval + analyst persistence |
| `techniques` | `true` | Disable technique combat math |
| `inventory` | `true` | Omit inventory from prompts |
| `referenced_entities` | `true` | Skip Lane R |
| `referenced_entities_semantic` | `true` | Lexical+FTS only for Lane R |

Character DM defaults `referenced_entities` off; mechanics on unless deploy overrides.

---

## 7. Turn pipeline

**Class:** `TurnPipeline` in `engine/pipeline/__init__.py`  
**Entry:** `POST /api/turn` → `TurnPipeline.run()`

### Stage order

```
1. _stage_preflight_commands       → slash commands; may early-exit
2. _is_fast_path_eligible          → synthetic classifier for dialogue skip
3. _stage_combat_math              → named technique detection, cost, cooldowns
4. _prep_validation_context        → tier detection, system prompt compile, referee skip
5. _stage_parallel_referee_intent  → referee + intent LLMs in parallel (when not skipped)
6. _stage_sync_math                → push_state_to_db, incapacitation sync
7. _stage_llm_narration            → main narrator LLM
8. _stage_post_turn_sync           → panels, history, analyst, log_event, embeddings
```

Referee and intent run concurrently via `asyncio.gather` when both are needed.

### Fast-path heuristic

`_is_fast_path_eligible(message)`:

- ≤12 words, no action verbs (`attack`, `run`, `draw`, …), no `*` or `[` action markers
- Sets synthetic `diagnostics["classifier"]` with `state_relevant: false` → can skip referee and contribute to analyst skip

This is **not** a live classifier LLM call.

### Skip predicates (DPR)

`resolve_dpr()` runs in `_prep_validation_context()` after `_stage_combat_math()`:

| Mode | When |
|------|------|
| **social** | `combat_active` false and no named technique (`tc.is_combat` false) |
| **combat** | `combat_active` true (analyst-set session flag) or named technique in input |

`combat_active` is committed by the post-turn analyst (`combat_state` extraction). Prose that starts a fight sets the flag for the **next** turn unless a named technique triggers combat same turn.

| Stage | Skip when |
|-------|-----------|
| **Referee** | `systems.rules_validation=False`, `skip_validation_llm`, **DPR social mode**, no hard rules and empty NCE referee JSON |
| **Intent** | `systems.npc_intent=False`, **DPR social mode**, no NPCs, **&lt;2 NPCs in combat mode** |
| **Analyst** | `systems.analyst=False` or `systems.memory=False` only — always deferred on `/api/turn`; social turns extract relations/mood/combat_state (no `vitals_delta` unless contact described) |

`diagnostics["dpr"]` records `mode`, `npc_count`, `combat_active`, `is_combat_move`.

### Rule block (hard stop)

If referee returns `INVALID_RULE`, pipeline sets `rule_violation` and returns blocked turn **without** normal narration. `INVALID_MECHANIC` routes to failure narration.

### Post-turn

- Parse `<narration>`, `<scene_update>`, `<music_mood>`, `[SYS_COMMAND:...]`
- Build `panels` (user_action, dialogue lines, narration paragraphs)
- Append to `history`; increment `turn_count`
- Run analyst (or defer to background thread when `defer_analyst=True`)
- `log_event` + background embedding thread
- Agenda tick (if analyst ran)
- Post-narration grounding checks on **NPC roster only** (not PC)

### Streaming

When `stream: true`, narrator tokens emit as NDJSON events; pipeline completes with `sync_complete` payload. Analyst is deferred (`defer_analyst=True`) on both sync and stream paths.

---

## 8. Combat and vitals math

ElephantTavern uses a **hybrid** model:

### Pre-narration: named techniques (`_stage_combat_math`)

`is_combat_move(user_input, context)` matches technique names from `state.techniques` (quoted or substring).

When matched:

1. Verify PC has technique unlocked (`is_technique_allowed`)
2. Check status blockers (stunned, unconscious, …)
3. Check cooldowns
4. Deduct energy (`calculate_tech_cost` from `system_math.ability_tiers`)
5. Set cooldown counter

Early-exit with `ACCESS DENIED` error panel if any check fails.

**Tier detection** (`_detect_tier`) remains for few-shot tier labels only — DPR and prompt protocol use `combat_active` / `_dpr_mode`, not keyword tiers.

### Post-narration: analyst vitals loop

```
Narrator prose  →  Analyst vitals_delta  →  Python severity lookup  →  SQLite + in-memory state
```

**Analyst output example:**

```json
{
  "type": "vitals_delta",
  "entity": "Jack Doyle",
  "impact_severity": "medium",
  "ce_delta": -15,
  "condition_applied": "bleeding"
}
```

**Python mapping** (`engine/vitals_apply.py`):

| `impact_severity` | Default HP delta | Config override |
|-------------------|------------------|-----------------|
| `minor` | -5 | `system_math.damage_tiers.minor` |
| `medium` | -15 | `system_math.damage_tiers.medium` |
| `major` | -30 | `system_math.damage_tiers.major` |
| `fatal` | current HP → 0 | — |
| `none` | 0 | — |

`sync_incapacitation_from_hp()` adds `Incapacitated` when HP ≤ 0.

**Ghost command fallback:** Legacy `[SYS_COMMAND:/damage ...]` parsed from narration; skipped when analyst already applied same stat class for entity (`should_skip_ghost_command`).

### Combat status in prompts

`<combat_status>` block built from roster vitals + conditions (`engine/combat_state`). Defeated NPCs excluded from intent and narration dialogue via `_eligible_npcs` / `suppress_defeated_dialogue`.

### Solo scenes

When no eligible NPCs remain, `build_prompt` injects `<solo_scene>`: third-person prose only, no quoted NPC dialogue, no inventing speakers.

---

## 9. LLM tasks and routing

**Router:** `engine/llm_router.py` — `ask`, `ask_sync`, `ask_stream`

### Task labels

| Task | Pipeline use | Default primary |
|------|--------------|-----------------|
| `narrator` | Main creative output | Anthropic Claude Sonnet |
| `intent` | NPC decision JSON | Ollama llama3.1:8b |
| `referee` | Pre-narration validation | Ollama llama3.2:3b |
| `analyst` | Extractor + bulk validator | Groq llama-3.3-70b |
| `architect` | Studio card/text import | Anthropic Haiku |
| `classifier` | Config/UI only — not called in play | Ollama llama3.2:3b |
| `summarizer` | Config/UI only | Anthropic Haiku |
| `embedder` | `engine.embedding` | Auto: API keys → Ollama |

### Fallback chain

For each task, ordered `ModelAssignment` list (provider + model + temperature + max_tokens). On failure or empty response, try next assignment.

**Provider availability:**

- `groq` — `GROQ_API_KEY` or session override
- `anthropic` / `openai` / `gemini` — env keys
- `ollama` — probes `OLLAMA_BASE_URL/api/tags` (15s cache)

### Session overrides (`context["inference"]`)

- `model` — overrides routed model for intent + narrator
- `narration_temperature`, `decision_temperature`, `failure_temperature`, `top_p`
- `groq_api_key_override` — per-session Groq key

### Typical per-turn LLM sequence

1. **Referee** — small model, temp 0 (often skipped on dialogue)
2. **Intent** — medium model, temp ~0.15 (skipped when no NPCs)
3. **Narrator** — large model, temp ~0.35, largest prompt
4. **Analyst** — 1–2 calls on `analyst` route (extractor + bulk validator)

---

## 10. Turn tiers and stage gating

**Not model size tiers** — these control prompts and examples.

### Tier detection — `_detect_tier(user_input, context)` (legacy prompt hints)

| Tier | Triggers | Protocol |
|------|----------|----------|
| `tier1` | Ultimate keywords (`bankai`, `domain expansion`, …), first use of unseen technique name | combat / dramatic |
| `tier2` | Combat verbs (`attack`, `strike`, `dodge`, …) | combat / dramatic |
| `tier3` | Default (social/exploration) | social |

**DPR routing no longer uses tier keywords.** Combat vs social is driven by `combat_active` + named techniques (see §7).

### Protocol selection — `_protocol_key_for_turn(tier, context)`

Uses `_dpr_mode` (`combat` vs `social`) derived from `combat_active` and `_combat_technique_turn`, not tier keywords.

| Condition | `library.yaml` block |
|-----------|---------------------|
| social mode | `social` |
| `systems.techniques == False` AND `systems.inventory == False` | `dramatic` |
| else (combat mode) | `combat` |

### Dialogue bank state

`"combat"` when `_dpr_mode == combat`, else `"downtime"`.

### DPR routing (implemented)

```python
# resolve_dpr(tc) in engine/pipeline/__init__.py
combat_active = bool(tc.context.get("combat_active"))
mode = "combat" if (combat_active or tc.is_combat) else "social"
```

| Gear | Referee | Intent | Analyst (async) |
|------|---------|--------|-----------------|
| Social (`combat_active` false, no technique) | Skip | Skip | Run — relations/mood/milestones/combat_state |
| Combat, 1 NPC | If rules on disk | Skip | Run — vitals_delta + combat_state |
| Combat, 2+ NPCs | If rules on disk | Run | Run — full extraction |

**Note:** `_detect_tier` still exists for few-shot tier labels and may false-positive on substrings (`"fire"` inside `"campfire"`). It does **not** gate pipeline stages.

---

## 11. System prompt assembly

**Function:** `compile_system_prompt(tier, user_char, context, economy)`  
**Source:** `engine/prompts/library.yaml`

### Assembly order

```
<kernel_logic>           — LAWS 1–6; {user_character} replaced
+ <protocol>             — combat | dramatic | social (one block)
+ <style_constraints>    — register, contrast rules, dialogue markup
+ <output_contract>      — XML schema for <narration> only
```

### Kernel laws (summary)

- **LAW_1:** Player boundary — do not invent PC speech/actions.
- **LAW_2/3:** Terminal resolution — actions reach physical conclusion this tick.
- **LAW_4:** Dialogue integrity — `Name: "Dialogue"`.
- **LAW_5:** Output only `<narration>`; vitals via post-turn analyst.
- **LAW_6:** Markup — `"..."` = dialogue; `*...*` = non-dialogue.

### Caching

Compiled system prompt cached on `(tier, user_char_lower, protocol_key, compact_narration_system flag)`. `library.yaml` reloads on mtime change.

### Style reference

If `context["style_sample"]` exists (auto-captured from first narration, ≤1200 chars), prepended as `<style_reference>` before narration.

### Few-shot examples

From `worlds/<id>/examples.json` by tier key, passed as `few_shot` kwarg to narrator unless `skip_narration_few_shot`.

---

## 12. Narrator user prompt

**Function:** `build_prompt(context, user_input, npc_decisions="", tier=None)`

### Pre-assembly

1. `apply_token_budget(context)` — DB caps history, entities, RAG
2. Sort scene characters; `ensure_state_inventory` for each
3. Build per-character blocks via `_char_to_narrator_block`
4. Run retrieval lanes (NCE, techniques, memory, dialogue bank, referenced entities)
5. Waterfall budget allocation (`_prompt_budget.py`)
6. Assemble final string

### Injection order (prefix stability)

```
<context_manifest>          format, world, user_character

[1] STATIC WORLD STATE      baseline world.json OR NCE world_block

[2] DYNAMIC ENTITY STATE    SQLite attributes, agendas, memos, voices

[3] ACTIVE RELATIONS        session relation edges

<active_entities>           per-NPC/PC profile blocks
  <scene_social_map>
  <combat_status>

<referenced_entities>       Lane R (if enabled)

<logic_constraints>         technique RAG OR allowed-techniques list

<memory_context>            episodic hits

<recall_context>            session FTS recall

<immediate_lore>            NCE immediate tier

<session_snapshot>
  # CURRENT SCENE
  <world_time>
  <global_inventory>
  <player_feedback>
  <pinned_memory>

<history>

<message_format>

<turn_frame>
  <user_action>
  <resolved_npc_actions>    (if intent ran)
  <ensemble_examples>     (dialogue bank)
  <solo_scene>              (if no eligible NPCs)
  [DIRECTIVE: RESOLVE STATE]
```

### Turn 0 vs later turns

| Aspect | Turn 0 | Later turns |
|--------|--------|-------------|
| History | `"No previous actions."` | Last `max_his_size` lines |
| Character profile | Full | Pruned + voice anchor |
| Memory | Usually empty | BM25 + semantic episodic |

### Message format (`engine/message_format.py`)

- `"..."` = spoken dialogue
- `'...'` = internal thought
- `*...*` = character action
- Plain prose = player narration / scene framing

---

## 13. NPC intent prompt

**Function:** `build_decision_prompt(context, user_input)`  
Returns `""` if no NPCs.

### Contents

```
<scene>
<message_format>
<user_action>
<social_map>
<npcs>                      Goals, psychology, techniques, examples
<combat_status>
[SPAWNABLE ENTITIES]
[RELATIONSHIP INSTRUCTIONS + JSON template]
```

**Excludes:** world rules RAG, history, memory, dialogue bank, full deterministic state, NCE.

**Output:** JSON map NPC → `{action, dialogue, target}` → `format_npc_decisions_for_narrator` → `<resolved_npc_actions>`.

---

## 14. Referee and hard rules

**System:** `REF_VALIDATE_SYSTEM` (`engine/hard_rules.py`)  
**User:** `compose_validate_prompt(...)`

### Referee user message

```
Player character: {name}
<hard_rules>           SQLite rules table
<world_rules>          NCE compact JSON (~800 chars)
<scene>
<available_abilities>  PC technique summary
<user_action>
```

**Verdicts:** `VALID`, `INVALID_RULE`, `INVALID_MECHANIC` → `parse_referee_verdict`.

### Hard rules storage

SQLite `rules` table (`scope`: `world` | `character`). `INVALID_RULE` blocks turn entirely.

Skipped for `standalone`, `character_dm`, `dm_*` worlds (no shared rule entity ids).

---

## 15. Retrieval lanes

### Lane A — NCE (Narrative Context Engine)

**Modules:** `engine/nce/` — compiler, FTS5 index, keyword activation, graph expand, salience decay.

**Data sources:** `world.json`, `world_lore.json`, `lorebooks/*.json` → `nce_index.json`

**`NceEngine.run_turn()` pipeline:**

1. Scan buffer — history + scene + user + NPC decisions
2. Activate — constants + keyword-matched entries
3. BM25 direct hits
4. Graph expand (1-hop)
5. Chunk pick + salience merge/decay
6. Gravity tiers → Immediate / Context / Background blocks

**Prompt landing:**

| Output | Tag |
|--------|-----|
| `world_block` | `[1] STATIC WORLD STATE` (when present) |
| `immediate_block` | `<immediate_lore>` |
| Referee JSON | `<world_rules>` |

### Lane M — Technique RAG

**File:** `engine/technique_retrieval.py`

- FTS5 over merged techniques catalog
- Query: `user_input + scene + npc_decisions`
- **Permission gate:** PC `base_techniques` + `unlocked_techniques`
- Landing: `<logic_constraints>`

### Lane B — Episodic memory

**File:** `engine/memory_retrieval.py`

- Semantic (`event_vec` via sqlite-vec) + BM25 (`events_fts`) + graph relations
- Query: `user_input` only
- Landing: `<memory_context>`

### Lane R — Referenced entities

**File:** `engine/referenced_entities.py`

- Off-scene mentions → minimal blurbs (characters, techniques, items, world sections)
- Lexical + technique FTS + optional semantic fallback (threshold 0.72)
- Landing: `<referenced_entities>`
- Default off in Character DM

### Dialogue bank

**Source:** `dialogue_exchanges.jsonl`  
**Scoring:** participants + combat/downtime state + tier  
**Landing:** `<ensemble_examples>` in `<turn_frame>`

### Baseline world rules

When NCE world block absent: `_baseline_world_rules_text(state)` from flat `world.json` string fields.

---

## 16. Analyst pipeline

**File:** `engine/analyst.py`  
**Entry:** `execute_analyst_pipeline(message, context, ask_fn)` — post-turn only

### Stages

1. **Extractor** (`run_extractor`) — single LLM call → `changes[]`
2. **Bulk validator** (`run_bulk_validator`) — one LLM call for ambiguous items
3. **Commit** — `apply_vitals_delta`, `bulk_set_attributes`, `bulk_set_relations`, `log_event`

### Extraction types

| Type | Purpose |
|------|---------|
| `vitals_delta` | HP/CE/conditions from combat prose |
| `attribute` | Allowlisted fields (mood, location, inventory, knowledge, …) |
| `relation` | Graph edges between scene entities |
| `milestone` | Irreversible story beats |
| `lore_invalidate` | Retire outdated NCE entries |

### Confidence tiers

| Confidence | Behavior |
|------------|----------|
| ≥ 0.85 | Auto-commit |
| ≥ 0.60 | Commit + flag |
| < 0.60 | Reject (`uncertain`) |

### Character DM firewall

`_build_dm_firewall()` — only target NPC + player names commit; others `firewalled`.

### Sandbox lore promotion

`maybe_promote_sandbox_lore()` — milestones → `dm_*/world.json` sections → NCE recompile.

### Deferred execution

`TurnPipeline(defer_analyst=True)` queues analyst on background thread after API response. State merge happens in `_deferred_analyst_worker`.

---

## 17. Session memory

### Write path

1. `log_event(session_id, turn_number, "turn", content)` — FTS-indexed
2. Background: `_embed_and_store_event()` → `event_embeddings` + `event_vec` (dim 768)

Skipped when `memory_isolated=True` or `systems.memory=False`.

### Read path

`retrieve_memory_context()` before narration in `build_prompt`.

### Pinned memory

`context["important"]` → `<pinned_memory>` (user `/pin` commands).

### Active relations block

`[3] ACTIVE RELATIONS` from `get_active_relations(memory_session_id)` — deterministic, not BM25.

### Single writer

The analyst stage is the only episodic write path. `memory_router` retains just
`resolve_memory_router_tier` and `resolve_memory_embeddings_enabled`; its tiered LLM
writer was removed rather than left uncalled.

---

## 18. Embeddings

**File:** `engine/embedding.py`

| Provider | Default model |
|----------|---------------|
| Ollama | `nomic-embed-text` |
| OpenAI | `text-embedding-3-small` |
| Gemini | `gemini-embedding-001` |
| auto | First available API key, else Ollama |

**Uses:**

- Event semantic search (`memory_retrieval.py`)
- Referenced entities semantic fallback (lazy, fail-soft)
- Admin backfill endpoint

Embeddings never block the turn pipeline synchronously — background thread only.

**Config merge:** Global Settings embedding defaults + per-world `config.json` → `rag` overrides.

---

## 19. Character DM and sandboxes

**File:** `engine/_dm_sandbox.py`

### Provisioning

`provision_dm_sandbox(source_world_id, target_char_id)`:

- Creates `worlds/dm_<uuid>/` private folder
- Forks character card (strips world-coupled techniques)
- Minimal world scaffold
- Hidden from worlds shelf (`is_dm_sandbox_world`)

### Effects of `memory_isolated=True`

| Path | Behavior |
|------|----------|
| `push_state_to_db` | Skipped in sync math |
| Deterministic state block | Isolation message |
| Shared episodic `log_event` | Skipped |
| Analyst | Runs sandbox-only (`persist_changes=False`) |
| Lore promotion | Into sandbox `world.json` only |

### Player identity

- Required `user_character_label` or persona name
- `{{user}}` / `{{char}}` expanded in card fields

---

## 20. Personas, roster, and play profiles

### Persona

Library character with mind fields; mechanics live in world `_patch` when provisioned.

`provision_persona_world_instance` creates `worlds/<w>/characters/<persona_id>.json` patch with vitals from `system_math`.

### Roster merge

`engine/roster_merge.py` — restore characters from save snapshots on load/rewind.

### Play profile

`engine/play_profile.py` — merges deploy `systems` and token economy preset at init.

### Session player detection

`is_session_player(character, context)` — distinguishes PC from NPCs for intent skip and grounding checks.

---

## 21. Studio backend

Studio is a set of FastAPI routes + `engine/studio/*` modules. No separate service.

### World authoring

| Module | Role |
|--------|------|
| `world_authoring.py` | Save world.json, config, reload active session |
| `world_bundle.py` | Import/export full bundle |
| `world_linter.py` | Lint warnings + autofix suggestions |
| `library_manager.py` | Character load/save across library + world |

### Studio analyst (`studio_analyst.py`)

Tiered extraction for authoring (not play pipeline):

- **Tier A:** Groq (API key)
- **Tier B:** Ollama local
- **Tier C:** Empty structure, no error

Uses `architect` task route via `llm_router.ask_sync` with optional JSON schema.

### NCE recompile

World save / lore promotion triggers `nce.compiler.compile_world()` when sources stale.

---

## 22. Import and card ingest

| Path | Role |
|------|------|
| `engine/card_parser.py` | Parse ST v2 cards |
| `engine/card_ingestor.py` | Normalize to engine character shape |
| `POST /api/import/card` | Upload → library character |
| `POST /api/import/text` | Plaintext → architect extraction |
| `engine/studio/studio_character_import.py` | Bulk character import |

Placeholder expansion: `{{user}}`, `{{char}}` via `engine/authoring.py`.

---

## 23. Session persistence, rewind, and branch

**Store:** `engine/session_store.py`

Each save row contains:

- `session_id`, `world`, `label`, metadata
- `turn_log_json` — full turn array with panels, diagnostics, `_runtime` (NCE state per turn)
- `context_json` — serialized play context (minus non-serializable handles)

### Rewind (`timeline_ops.py`)

1. Validate target turn
2. Truncate `turn_log` and `event_log`
3. Rebuild `history` from remaining turns
4. Restore `nce_active` from turn `_runtime` when present
5. Merge character roster snapshot

### Branch

Fork at turn N → new `session_id`, copy truncated state.

### Legacy migration

`db_migration.py` + `import_legacy_json_files()` on startup consolidate old JSON saves into SQLite.

---

## 24. Slash commands

**Handler:** `handle_command()` in `engine/chat.py`

| Command | Effect |
|---------|--------|
| `/damage N "Name"` | Deterministic HP loss |
| `/heal N "Name"` | HP restore (capped at max) |
| `/stat ce N "Name"` | CE/energy adjust |
| `/spawn "Name"` | Add character from world roster to scene |
| `/remove "Name"` | Remove from scene |
| `/dead "Name"` | Defeat + remove |
| `/pin text` | Add pinned memory |
| `/good`, `/bad` | Player feedback steering |
| `/save`, `/load` | Session commands (when wired) |

Preflight stage runs commands before any LLM call.

---

## 25. Agenda system

**File:** `engine/agenda_manager.py`

- `agendas` table — NPC goals with priority, deadline, progress
- Injected in deterministic state block
- Post-analyst: `tick_agendas()` — **one LLM call per active agenda** to evaluate off-screen progress

**Cost note:** Agenda tick is not capped; many active agendas multiply post-turn LLM calls.

---

## 26. Token economy and prompt budget

### Presets (`TOKEN_ECONOMY_PRESETS` in `context/runtime.py`)

| Key | `off` (default) | `moderate` | `aggressive` |
|-----|-----------------|------------|--------------|
| `max_history_turns` | 10 (DB) | 5 | 2 |
| `rag_top_k` / `rag_max_chars` | DB default | 3 / 1200 | 2 / 800 |
| `dialogue_bank_top_k` | default | 1 | **0** (off) |
| `skip_validation_llm` | — | — | **true** |
| `skip_narration_few_shot` | — | — | **true** |

Presets target **API rate limits** (Groq TPM/RPM), not dollar cost.

### DB budget (`TokenBudgetConfig`)

Stored as `task='budget'` in SQLite. Applied by `apply_token_budget()`:

- `history_turns`, `max_active_entities`, `rag_max_tokens`, `inject_inactive_memos`
- `prompt_total_max_chars` (default 24000)
- Waterfall tier shares

### Waterfall (`engine/_prompt_budget.py`)

1. **Tier 1 (fixed):** scene, user line, NPC decisions, history slice (sizing)
2. **Tier 2 (reserved):** dialogue bank (~800 chars)
3. **Tier 3 (remainder):** 15% techniques, 70% NCE / 30% memory with reallocation

Integrated in `build_prompt()`; budgets exposed in `diagnostics.waterfall`.

---

## 27. Configuration stack

```
.env keys (ANTHROPIC, OPENAI, GROQ, GEMINI, OLLAMA_BASE_URL)
    ↓
SQLite model_config (per-task routing + budget) — Settings API
    ↓
world config.json (nce, rag, dialogue_bank, system_math, token_economy)
    ↓
POST /api/init (token_economy_preset, systems, persona_id, chat_mode)
    ↓
session context.inference (temps, model override, groq key override)
    ↓
per-turn token_economy dict (merged preset + overrides)
```

---

## 28. Diagnostics and observability

Each turn populates `diagnostics` in the API response:

| Key | Content |
|-----|---------|
| `referee_skip` / `intent_skip` / `analyst_skip` | Skip flags + reasons |
| `dpr` | Mode (`social`/`combat`), `combat_active`, NPC count, technique flag |
| `llm_stages` | Which LLM stages ran |
| `stage_timing_ms` | Per-stage wall time |
| `narration_prompt` | Full narrator user prompt |
| `prompt_blocks` | Extracted XML sections |
| `retrieval` | Technique RAG debug |
| `memory_retrieval` | Episodic hit counts |
| `referenced_entities` | Lane R debug |
| `waterfall` | Allocation debug |
| `nce` | NCE activation debug |
| `analyst_pipeline` | Extraction results or defer flag |
| `vitals_applied` | Per-entity HP/CE/condition commits |
| `turn_tokens` / `token_totals_session` | Cumulative tokens |

`engine/llm_debug.py` records stage skips.

---

## 29. Known gaps and design notes

| Topic | Status |
|-------|--------|
| DPR social/combat routing | **Implemented** — `combat_active` + named technique; not tier keywords |
| Intent DPR gate | **Implemented** — social skip; combat requires 2+ NPCs |
| Tier keyword false positives (e.g. campfire→fire) | Legacy `_detect_tier` only — not used for DPR |
| Agenda tick LLM multiplier | Active — uncapped per-agenda calls |
| `classifier` task in Settings UI | Config only; analyst uses `analyst` route |
| Pre-2026 saves | May lack `_runtime` in turn log → rewind cannot restore NCE activation |
| Stream `list index out of range` | Intermittent streaming edge case — investigate per repro |
| Legacy `HybridRetriever` (`engine/retrieval.py`) | Not used by current `StateManager` |

### Remediated (2026)

- Case-insensitive entity uniqueness + idempotent `create_entity()`
- `BEGIN IMMEDIATE` for attribute/relation writes
- OpenAI streaming branch in router
- `asyncio.to_thread` for SQLite in pipeline
- Waterfall memory/RAG caps applied to char budgets
- NCE narrator injection + `nce_active` persistence
- Analyst `vitals_delta` as primary combat math path
- Solo scene narrator constraints
- Scene label sanitization (`default_scene` vs intro prose)

---

## Appendix A — Retrieval lane summary

| Lane | Name | Index | Query inputs | Gating | Prompt tag |
|------|------|-------|--------------|--------|------------|
| A | NCE lore | FTS5 + graph | history, scene, user, NPC decisions | keyword activation | `world_block`, `<immediate_lore>`, referee `<world_rules>` |
| M | Techniques | FTS5 | user + scene + NPC decisions | PC allowed techniques | `<logic_constraints>` |
| B | Episodic memory | FTS5 + vectors | user input | session id | `<memory_context>` |
| R | Referenced entities | lexical + FTS + optional embed | scan buffer | off-scene only | `<referenced_entities>` |
| — | Baseline world | none | n/a | n/a | `[1] STATIC WORLD STATE` |
| — | Dialogue bank | JSONL scan | user + scene + tier | participants in scene | `<ensemble_examples>` |
| — | Relations | SQLite | n/a | session id | `[3] ACTIVE RELATIONS` |
| — | Deterministic state | SQLite | n/a | active entities | `[2] DYNAMIC ENTITY STATE` |

---

## Appendix B — Turn flow diagram

```mermaid
flowchart TD
    subgraph turn [Single Turn]
        A[Player input] --> B{Slash command?}
        B -->|yes| Z[Early exit panels]
        B -->|no| FP[Fast-path heuristic]
        FP --> C[Combat math - named techniques]
        C --> D[Prep: tier + system prompt]
        D --> E{Skip referee?}
        E -->|no| F[LLM referee]
        E -->|yes| G[VALID]
        F --> H{INVALID_RULE?}
        H -->|yes| X[Block turn]
        H -->|no| G
        G --> I{Skip intent?}
        I -->|no| J[LLM intent]
        I -->|yes| K[Empty decisions]
        J --> L[sync_state_to_db]
        K --> L
        L --> M[build_prompt + LLM narrator]
        M --> N[Parse narration + panels]
        N --> O{Skip analyst?}
        O -->|no| P[LLM analyst vitals_delta + attrs]
        O -->|yes| Q[Skip]
        P --> R[Ghost SYS_COMMAND deduped]
        Q --> R
        R --> S[log_event + embed bg]
        S --> T[history + turn_count++]
    end
```

Referee and intent run **in parallel** when both are enabled.

---

## Appendix C — SQLite schema overview

### Memory graph (`memory_store.py`)

| Table | Purpose |
|-------|---------|
| `entities` | Characters, locations, items, factions (unique name, case-insensitive) |
| `attributes` | Tier-1 facts (`vitals.*`, `location.*`, `inventory.*`, …) with supersession chain |
| `relations` | Knowledge graph edges |
| `agendas` | NPC goals |
| `voices` | NPC speech fingerprints |
| `relationship_memos` | Tier-2 relationship prose |
| `scene_summaries` | Location summaries |
| `events` | Append-only turn log for memory (`witnesses_json` = scene roster who attended) |
| `events_fts` | FTS5 over event content |
| `event_embeddings` | Vector blobs per event |
| `event_vec` | sqlite-vec virtual table (dim 768) |
| `rules` | Hard rules (world/character scope) |
| `world_clock` | In-world time ticks |
| `memory_sessions` | Session metadata |
| `snapshots` | Compressed DB dumps for rewind |

### Session store (`session_store.py`)

| Table | Purpose |
|-------|---------|
| `sessions` | Save metadata + `context_json` + `turn_log_json` |
| `sessions_fts` | Search over turn narration text |

### Model config (same DB file)

| Storage | Purpose |
|---------|---------|
| `model_routing` rows | Per-task fallback chains |
| `task='budget'` row | `TokenBudgetConfig` JSON |

---

## Appendix D — File index

```
api/_app_main.py              FastAPI routes, GAME_SESSION, turn persistence
api/init_runtime.py           Init roster/scene/DM helpers
engine/pipeline/__init__.py   TurnPipeline
engine/context/runtime.py     build_prompt, create_context, tiers, token economy
engine/prompts/library.yaml   System kernel + protocols
engine/llm_router.py          Provider routing
engine/_model_config.py       Task defaults + DB overrides
engine/state_manager.py       World load + retrieval facades
engine/nce/                   Narrative Context Engine
engine/technique_retrieval.py Lane M
engine/memory_store.py        SQLite graph
engine/memory_retrieval.py    Lane B retrieval
engine/referenced_entities.py Lane R
engine/analyst.py             Post-turn extraction
engine/vitals_apply.py        Severity → HP math
engine/combat_state/          Incapacitation + combat status
engine/chat.py                Commands + is_combat_move
engine/embedding.py           Embedder providers
engine/session_store.py       Save/load/search
engine/_dm_sandbox.py         Character DM worlds
engine/studio_analyst.py      Studio architect extraction
engine/agenda_manager.py      Agenda tick
engine/hard_rules.py          Referee
engine/_prompt_budget.py      Waterfall allocation
engine/dialogue_bank.py       Ensemble examples
engine/narration_panels.py    Panel parser
engine/narration_checks.py    Grounding checks
```

---

*Generated from codebase inspection (July 2026). Update §29 when wiring changes.*
