# ElephantTavern - Full System Architecture

> **Backend-only reference:** [BACKEND_ARCHITECTURE.md](./BACKEND_ARCHITECTURE.md) is the consolidated engine document (LLM pipeline, SQLite, API, retrieval, combat math) without UI sections. Prefer it for backend work.

This document is the authoritative technical reference for how ElephantTavern turns a player message into narration, state updates, and persisted session data. It covers prompt injection, retrieval lanes (NCE, RAG, memory), the turn pipeline, model routing, budgeting, Character DM mode, and what is **fully wired today** versus **implemented but not yet connected**.

For a shorter debugging-oriented map see [TECHNICAL_GUIDE.md](./TECHNICAL_GUIDE.md).

---

## Table of contents

1. [Design principles](#1-design-principles)
2. [Repository map](#2-repository-map)
3. [Runtime model](#3-runtime-model)
4. [Session initialization](#4-session-initialization)
5. [Turn pipeline](#5-turn-pipeline)
6. [LLM tasks and routing](#6-llm-tasks-and-routing)
7. [Narration tiers and protocols](#7-narration-tiers-and-protocols)
8. [System prompt assembly](#8-system-prompt-assembly)
9. [Narrator user prompt - full injection order](#9-narrator-user-prompt--full-injection-order)
10. [NPC decision prompt](#10-npc-decision-prompt)
11. [Referee (validation) prompt](#11-referee-validation-prompt)
12. [NCE - Narrative Context Engine (Lane A)](#12-nce--narrative-context-engine-lane-a)
13. [Technique RAG (Lane M)](#13-technique-rag-lane-m)
14. [Referenced entities (Lane R)](#14-referenced-entities-lane-r)
15. [World rules in the narrator](#15-world-rules-in-the-narrator)
16. [Session memory (Lane B)](#16-session-memory-lane-b)
17. [Deterministic state block](#17-deterministic-state-block)
18. [Dialogue bank and per-character examples](#18-dialogue-bank-and-per-character-examples)
19. [Hard rules](#19-hard-rules)
20. [Analyst pipeline](#20-analyst-pipeline)
21. [Token economy and prompt budget](#21-token-economy-and-prompt-budget)
22. [Character DM mode](#22-character-dm-mode)
23. [Data stores](#23-data-stores)
24. [Frontend orchestration](#24-frontend-orchestration)
25. [Configuration layers](#25-configuration-layers)
26. [Diagnostics and observability](#26-diagnostics-and-observability)
27. [Known gaps and wiring status](#27-known-gaps-and-wiring-status)

---

## 1. Design principles

ElephantTavern separates two concerns:

| Concern | Source of truth | Consumer |
|--------|-----------------|----------|
| **Creative narration** | LLM with a large, structured prompt | Player-facing text |
| **Simulation truth** | SQLite memory graph (`engine/memory_store.py`) | Combat math, inventory, relations, hard rules, episodic retrieval |

**Prompt design goals:**

- **KV-cache stability** - stable blocks (world scaffolding, cast profiles) appear *before* volatile blocks (history, user action, turn frame).
- **Permission gating** - techniques and abilities are never invented; retrieval is filtered by what the PC is allowed to use.
- **Layered retrieval** - multiple “lanes” (NCE lore, technique FTS, episodic memory, dialogue bank) feed different tags; not everything is one blob.
- **Skip logic** - cheap heuristics and `systems.*` toggles avoid LLM calls when they add little value.
- **Honest wiring** - legacy hooks still exist, but core retrieval lanes (NCE narrator injection, waterfall budgeting, recall context) are now wired into `build_prompt()`.

---

## 2. Repository map

| Path | Role |
|------|------|
| `api/__init__.py` | FastAPI app: `/api/init`, `/api/turn`, settings, Studio, import |
| `engine/pipeline/__init__.py` | `TurnPipeline` - per-turn orchestration |
| `engine/context/__init__.py` | `build_prompt`, `build_decision_prompt`, `compile_system_prompt`, tiers, token economy |
| `engine/prompts/library.yaml` | Kernel laws, combat/dramatic/social protocols, style constraints |
| `engine/llm_router.py` | Unified `ask` / `ask_sync` with provider fallbacks |
| `engine/model_config.py` | Per-task routing defaults + SQLite overrides |
| `engine/state_manager.py` | World load, techniques catalog, RAG, NCE, dialogue bank |
| `engine/nce/` | NCE compiler, FTS index, activation, `NceEngine` |
| `engine/technique_retrieval.py` | Lane M - FTS5 over techniques |
| `engine/character_storage.py` | Per-file library/world character JSON + megafile migration |
| `engine/referenced_entities.py` | Lane R - off-scene mention blurbs |
| `engine/memory_store.py` | SQLite schema: entities, attributes, relations, events, rules |
| `engine/memory_retrieval.py` | Hybrid episodic retrieval (semantic + BM25 + graph) |
| `engine/analyst.py` | Post-turn extraction pipeline |
| `engine/dialogue_bank.py` | Ensemble dialogue JSONL selection |
| `engine/hard_rules.py` | Referee prompt + verdict parsing |
| `engine/prompt_budget.py` | Waterfall char allocation (partially integrated) |
| `engine/message_format.py` | RP markup block (`"dialogue"` vs plain prose) |
| `engine/session_store.py` | Saved chat sessions (turn log, metadata) |
| `engine/dm_sandbox.py` | Per-chat Character DM sandbox worlds |
| `frontend/src/hooks/useChatState.jsx` | Client turn/init/session state |

---

## 3. Runtime model

### In-memory session

`GAME_SESSION` in `api/__init__.py` holds the active play session:

```python
GAME_SESSION = {
    "context": { ... },      # play context dict (see create_context)
    "turn_log": [ ... ],     # persisted turn history for UI + save
    "session_id": "...",
    "session_label": "...",
    "latest_turn_runtime": ...,
}
```

Single-player local model: one active game context at a time.

### Play context (`create_context`)

Created on `/api/init`. Key fields:

| Field | Purpose |
|-------|---------|
| `state_manager` | `StateManager` for active world |
| `characters` | Active roster (dicts with `name`, `state`, techniques, etc.) |
| `user_character` | Canonical player token (id slug or persona id) |
| `user_character_label` | Display name for prompts/UI (`{{user}}` expansion) |
| `scene` | Current scene description string |
| `history` | Alternating user + narrator lines for prompt |
| `turn_count` | Integer; incremented at end of narration stage |
| `systems` | Feature toggles: `inventory`, `techniques`, `npc_intent`, `rules_validation`, `analyst`, `memory` |
| `token_economy` | Merged preset caps (RAG, history, max tokens, skip flags) |
| `memory_session_id` | SQLite memory session for episodic events |
| `chat_mode` | `"character_dm"` or absent (world play) |
| `memory_isolated` | When true, blocks DB writes + episodic log; Character DM still allows sandbox-only analyst extraction |
| `persona_id` | Optional linked persona record |
| `important` | Pinned memory strings (`<pinned_memory>`) |
| `inference` | Session temps, optional model override |
| `rp_style` | `balanced` / `romance` / `slice` / `tactical` |

`ENGINE_USER_PROMPT_FORMAT = "2026.07"` - stamped in `<context_manifest>` for cache/debug.

---

## 4. Session initialization

**Endpoint:** `POST /api/init` (`InitRequest`)

### World play

1. Load `StateManager(world_name=...)`.
2. Optional `persona_id` → `provision_persona_world_instance` (empty mechanics patch + vitals from `system_math`) + hydrate roster.
3. Resolve player + NPC tokens from `characters[]` into `active_chars`.
4. **Persona play** (`user_character == persona_id`): merged library mind + world patch mechanics.
5. **World character play** (`user_character` = cast id, no `persona_id`): full NPC sheet as PC. Deploy UI uses one or the other — not both. (Legacy API conjoin for old saves may still load; new sessions do not use it.)
6. `create_context(...)` with full `systems` defaults (mechanics on); persona semantic bootstrap into memory when `persona_id` set.
7. Optional `world.json` `intro_message` → bootstrap turn 0 panel.

### Character DM

1. `provision_dm_sandbox(source_world_id, target_char_id)` → private `dm_*` world folder.
2. Runtime world becomes sandbox id (not source world).
3. Target NPC injected into roster; player is persona or `you` + `user_character_label`.
4. **Requires** a real player name (`user_character_label` or persona name).
5. Default `systems`: inventory/techniques/rules_validation **on** (same as world play unless deploy toggles off); npc_intent, analyst + memory **on**; referenced_entities **off**.
6. `memory_isolated = True` - blocks shared-world DB pollution (see §21).
7. `first_message` from character card → bootstrap opening panel; `{{user}}`/`{{char}}` expanded at init.

### Bootstrap turn

If world intro or character `first_message` exists, API returns `bootstrap_turn` (turn 0, `bootstrap: true`) prepended to `turn_log` before first player input.

---

## 5. Turn pipeline

**Class:** `TurnPipeline` in `engine/pipeline/__init__.py`  
**Entry:** `POST /api/turn` → `TurnPipeline.run()` (optional `stream: true` → NDJSON; consumed by `useChatState.jsx`)

### Stage order

```
1. _stage_preflight_commands     → slash commands; may early-exit
2. _stage_combat_math            → technique detection, cost, cooldowns
3. _stage_llm_validation         → referee LLM (optional)
4. _stage_llm_decision           → NPC intent JSON (optional)
5. _stage_sync_math              → push_state_to_db before prompt
6. _stage_llm_narration          → main narrator LLM
7. _stage_post_turn_sync         → panels, history, analyst, log_event, embeddings
```

### Fast-path heuristic (pre-referee)

`_is_fast_path_eligible(message)`:

- ≤12 words, no action verbs, no `*` or `[` action markers
- Sets synthetic `diagnostics["classifier"]` → can skip referee and pre-skip analyst

This is **not** a live classifier LLM call; it is a cheap Python heuristic.

### Skip predicates

| Stage | Skip when |
|-------|-----------|
| **Referee** | `systems.rules_validation=False`, `skip_validation_llm`, no hard rules and empty NCE referee JSON, fast-path classifier skip |
| **Intent** | `systems.npc_intent=False`, no NPCs in scene |
| **Analyst** | `systems.analyst=False`, `systems.memory=False`, classifier skip (conf ≥0.85), and (outside Character DM) no `memory_session_id` |

### Rule block (hard stop)

If referee returns `INVALID_RULE`, pipeline sets `rule_violation` and returns a blocked turn **without** narration or intent advances.

### Post-turn

- Parse `<narration>`, `<scene_update>`, `<music_mood>`, `[SYS_COMMAND:...]` (legacy `<world_update>` is **not** parsed post-turn; old UI may still display historical `turn.world_update` panels)
- Build UI `panels` (user_action, dialogue lines, narration paragraphs)
- Append to `history`; increment `turn_count` (done in narration stage)
- Analyst + `log_event` + background embedding thread
- Agenda tick (if analyst ran)

---

## 6. LLM tasks and routing

**Router:** `engine/llm_router.py` - `ask_sync(task, prompt, system, routing_config, **kwargs)`

### Task labels (`engine/model_config.py`)

| Task | Play pipeline use | Default primary |
|------|-------------------|---------------|
| `narrator` | Main creative output | Anthropic Claude Sonnet |
| `intent` | NPC decision JSON | Ollama llama3.1:8b |
| `referee` | Pre-narration validation | Ollama llama3.2:3b |
| `analyst` | Classifier + extractor + validators (all use this route) | Ollama llama3.1:8b |
| `architect` | Card/text import | Anthropic Haiku |
| `classifier` | **Config/UI only** - not called by router in play | Ollama llama3.2:3b |
| `summarizer` | **Config/UI only** — not the primary memory path. If wired later, it should only supplement long sessions (rolling chronicle), never replace NCE / hybrid episodic / graph retrieval. | Anthropic Haiku |
| `embedder` | `engine.embedding` - Ollama / OpenAI / Gemini / auto | Default auto: API keys → Ollama |

### Fallback chain

For each task, ordered assignments (provider + model + temperature + max_tokens). On failure or empty response, try next assignment.

**Provider availability:**

- `groq` - `GROQ_API_KEY` or session `api_key` override
- `anthropic` / `openai` / `gemini` - env keys (`GEMINI_API_KEY` for Google AI Studio)
- `ollama` - probes `OLLAMA_BASE_URL/api/tags` (15s cache)

**Session overrides** (`context["inference"]`):

- `model` - overrides routed model for intent + narrator
- `narration_temperature`, `decision_temperature`, `failure_temperature`, `top_p`
- `groq_api_key_override` - per-session Groq key

**Known provider quirks:**

- `engine_local.py` (Ollama) uses routed `model` from `llm_router` (default `llama3.1:8b` if unset).
- OpenAI adapter has no streaming implementation.
- Legacy `get_engine(context)` returns `engine_groq.ask` but pipeline uses `llm_ask` router, not `tc.ask`.

### Session systems toggles (`context["systems"]`)

Set at **`POST /api/init`** via `systems` (Setup advanced panel or Deployment checkboxes). Persisted in saves and restored on **`POST /api/load`**.

| Key | When `false`, pipeline skips |
|-----|------------------------------|
| `rules_validation` | Referee LLM (`systems_rules_validation_off`) |
| `npc_intent` | Intent LLM (`systems_npc_intent_off`) |
| `analyst` | Post-turn analyst (`systems_analyst_off`) |
| `memory` | Memory retrieval + analyst persistence |

**Character DM** defaults mechanics off (`inventory`, `techniques`, `rules_validation`) but keeps the planning loop on (`npc_intent`, `analyst`, `memory`) unless the init request sends explicit `systems` overrides.

Turn **diagnostics** include `systems`, `llm_stages`, per-stage skip reasons, and `provider/model` on each LLM call in `llm_raw_responses`.

### Per-turn LLM call sequence (typical)

1. **Referee** - small model, temp 0 (skipped when `rules_validation` off or fast-path dialogue)
2. **Intent** - medium model, temp ~0.15 (skipped when `npc_intent` off)
3. **Narrator** - large model, temp ~0.35, largest prompt
4. **Analyst** (post-turn) - 1–3 calls on `analyst` route (skipped on pure-dialogue fast path or `analyst` off)

### Streaming

`llm_router.ask_stream` supports Groq, Ollama, Anthropic, Gemini. **`/api/turn` returns full JSON** after pipeline completes; frontend does not consume SSE today.

---

## 7. Narration tiers and protocols

**Not model tiers** - these control prompts and examples.

### Tier detection - `_detect_tier(user_input, context)`

| Tier | Triggers | Few-shot key |
|------|----------|--------------|
| `tier1` | Ultimate/bankai keywords, first use of unseen technique name | `tier1` |
| `tier2` | Combat verbs (attack, strike, dodge, …) | `tier2` |
| `tier3` | Default (social/exploration) | `tier3` or `downtime` |

### Protocol selection - `_protocol_key_for_turn(tier, context)`

| Condition | Protocol in `library.yaml` |
|-----------|---------------------------|
| `tier == tier3` | `social` |
| `_use_dramatic_protocol(context)` | `dramatic` |
| else | `combat` |

**Dramatic protocol** when:

- `systems.techniques == False` AND `systems.inventory == False`

(Character DM uses **combat** protocol by default with current init defaults unless both systems are disabled.)

### Dialogue bank state

`"combat"` if tier ∈ {tier1, tier2}, else `"downtime"`.

---

## 8. System prompt assembly

**Function:** `compile_system_prompt(tier, user_char, context, economy)`  
**Source:** `engine/prompts/library.yaml`

### Assembly order

```
<kernel_logic>           - LAWS 1–6; {user_character} replaced
+ <protocol>             - combat | dramatic | social (one block)
+ <style_constraints>    - register, contrast rules, dialogue markup
+ <output_contract>      - XML schema for <narration> only
```

### Kernel laws (summary)

- **LAW_1:** Player boundary - do not invent PC speech/actions; only NPCs + world react.
- **LAW_2:** Terminal resolution - actions reach physical conclusion.
- **LAW_3:** Terminal resolution - actions reach physical conclusion this tick.
- **LAW_5:** Output only `<narration>` — no analysis blocks or `[SYS_COMMAND]` in narrator contract.
- **Vitals:** Post-turn analyst `vitals_delta` (`impact_severity` tiers) is primary; `[SYS_COMMAND]` parser remains a silent fallback (analyst wins on dedup).
- **LAW_4:** Dialogue integrity - `Name: "Dialogue"`.
- **LAW_5:** Gear lock - props from Inventory/Appearance only.
- **LAW_6:** Markup - `"..."` = dialogue; `*...*` = non-dialogue.

### Caching

Compiled system prompt cached on `(tier, user_char_lower, protocol_key, compact_narration_system flag)`.

### Style reference prepend

If `context["style_sample"]` exists (auto-captured from first narration, ≤1200 chars):

```xml
<style_reference>
Example of this character's voice:
"...excerpt..."
</style_reference>
```

Prepended in validation stage before narration.

### Few-shot examples (not in system prompt body)

Loaded from `worlds/<id>/examples.json` by tier key, passed as `few_shot` kwarg to narrator `llm_ask` unless `skip_narration_few_shot`.

---

## 9. Narrator user prompt - full injection order

**Function:** `build_prompt(context, user_input, npc_decisions="", tier=None)`  
**File:** `engine/context/__init__.py`

### Pre-assembly

1. `apply_token_budget(context)` - DB `TokenBudgetConfig` trims history, caps entities, sets RAG char cap.
2. Sort scene characters; `ensure_state_inventory` for each.
3. Build per-character blocks via `_char_to_narrator_block`.
4. Run retrieval lanes (techniques, memory, dialogue bank).
5. Assemble final string (order below).

### Injection order (designed for prefix stability)

```
<context_manifest>
  format, world, user_character

[1] STATIC WORLD STATE (KV-cached)
  → world_text (baseline world.json OR standalone override)

[2] DYNAMIC ENTITY STATE
  → deterministic_state (SQLite attributes, agendas, memos, voices)

[3] ACTIVE RELATIONS
  → session relation edges from memory graph

<active_entities>
  → char_text (per-NPC/PC profile blocks)
  <scene_social_map>
  → relationship/enemy edges among scene cast
  <combat_status> (if stats/conditions present)
</active_entities>

<referenced_entities>       (Lane R - off-scene mentions, if enabled)
  → character/technique/item/location blurbs

<logic_constraints>
  → technique RAG bodies OR allowed-techniques list

<memory_context>          (if episodic hits)
  [EPISODIC]
  - Turn N: snippet...

<recall_context>            (session FTS recall hits, if any)

<immediate_lore>            (NCE immediate tier, if any)

<session_snapshot>
  # CURRENT SCENE
  {scene}

<world_time>                (if chrono enabled)
<global_inventory>          (if inventory on, not romance/slice)
<player_feedback>           (/good /bad steering, if any)
<pinned_memory>             (user pins)

<history>
  recent user + narrator lines (max_his_size)

<message_format>
  RP markup rules

<turn_frame>
  turn, rp_style
  <user_action>
  <resolved_npc_actions>    (if NPC intent ran)
  <ensemble_examples>       (if dialogue bank hits)
  [DIRECTIVE: RESOLVE STATE] + style hints
```

### Turn 0 vs later turns

| Aspect | Turn 0 | Later turns |
|--------|--------|-------------|
| History | `"No previous actions."` | Last `max_his_size` lines |
| Character profile | Full (appearance, psych, speech, inventory, examples) | Pruned + voice anchor |
| Example dialogue | Full block (≤900 chars) | Full if NPC silent 4+ turns; else ~100 char anchor |
| Memory | Usually empty | BM25 + semantic episodic hits |
| `style_sample` | Empty until after 1st narration | May prepend to system prompt |

### Character block fields (`_char_to_narrator_block`)

**Full (turn 0):** name, vitals, appearance, inventory, goals, psychology, speech style, techniques, example dialogue.

**Pruned:** vitals, appearance, inventory (shorter), combat behavior, goals, speech, scene stance, truncated psychology, voice anchor or re-injected full example.

**Token expansion:** `{{user}}`, `{{char}}` expanded in appearance, psychology, speech via `expand_dialogue_placeholders`.

**Inventory suppressed** when `use_inventory=False` or `systems.inventory=False`.

### Message format

`engine/message_format.py`:

- `"..."` = spoken dialogue
- `'...'` = internal thought
- `*...*` = character action
- Plain prose = player narration / scene framing
- No required order
- User line: `Name: {raw body}` without wrapping entire input in quotes

---

## 10. NPC decision prompt

**Function:** `build_decision_prompt(context, user_input)`  
Returns `""` if no NPCs.

### Contents

```
<scene>
<message_format>
<user_action>
<social_map>
<npcs>
  per NPC: Goals, Enemies, Psychology, Combat Behavior,
           Available Techniques, Example dialogue (≤500 chars)
<combat_status>
[SPAWNABLE ENTITIES]
[RELATIONSHIP INSTRUCTIONS + JSON template]
```

**Excludes:** world rules RAG, history, memory, dialogue bank, full deterministic state, NCE.

**System prompt:** `SYSTEM_PROMPTS["decision"]` from `system_prompts.json`.

**Output:** JSON map of NPC → `{action, dialogue, target}` → `format_npc_decisions_for_narrator` → `<resolved_npc_actions>` in narrator prompt.

---

## 11. Referee (validation) prompt

**System:** `REF_VALIDATE_SYSTEM` (`engine/hard_rules.py`)  
**User:** `compose_validate_prompt(...)`

### Injected into referee user message

```
Player character: {name}
<hard_rules>           (from SQLite rules table, if any)
<world_rules>          (NCE compact JSON - see §12)
<scene>
<available_abilities>  (PC technique summary)
Does this action violate...
<user_action>
```

**NCE here:** `_build_referee_world_context()` → `NceEngine.build_referee_world_context()` (~800 char budget). Built only when the referee LLM actually runs; skipped when referee is gated off (continuation, `skip_validation_llm`, social DPR, no rules, etc.).

**Verdicts:** `VALID`, `INVALID_RULE`, `INVALID_MECHANIC` → parsed by `parse_referee_verdict`.

---

## 12. NCE - Narrative Context Engine (Lane A)

ST-style lorebook retrieval: BM25 + keyword activation + multi-hop graph + salience decay.

### Modules (`engine/nce/`)

| Module | Role |
|--------|------|
| `compiler.py` | `compile_world()` - ingest sources, chunk, adjacency, write `nce_index.json` |
| `index.py` | In-memory SQLite FTS5 (`entries_fts`, `chunks_fts`) |
| `activation.py` | Keyword gate: constants always; others need primary-key hit on scan buffer |
| `engine.py` | `NceEngine.run_turn()`, `build_referee_world_context()` |
| `models.py` | `LoreEntry`, `LoreChunk`, `NceInjectionResult`, `NceConfig` |

### Data sources (compiler order)

1. `worlds/<id>/world.json` - string fields + `sections` dict (`chunk_*` → constant)
2. `worlds/<id>/world_lore.json` (optional)
3. `worlds/<id>/lorebooks/*.json` - SillyTavern-style `entries[]`

**Chunking:** paragraphs (`\n\n+`) → `entry_id#0`, `entry_id#1`, …

**Adjacency:** edge A→B if A's body contains B's key or title (≥3 chars).

### `nce_index.json`

Path: `worlds/<id>/nce_index.json`

```json
{
  "format_version": 1,
  "source_mtime": <float>,
  "entries": [...],
  "chunks": [...],
  "adjacency": { "entry_id": [{ "target_id", "weight" }] }
}
```

FTS index is **rebuilt in RAM** on load (not persisted).

**Staleness:** `is_stale()` compares index mtime vs source files → auto-recompile on load.

### `NceEngine.run_turn()` pipeline

**Entry:** `StateManager.run_lore_context(history, scene, extras, active_state, max_token_budget)`

1. **Scan buffer** - last N history lines + scene + extras (user input, NPC decisions)
2. **Activate** - constants + keyword-matched entries; inclusion groups resolve by `insertion_order`
3. **BM25** direct hits on gated entries
4. **Graph expand** - breadth-first to `max_graph_depth` hops. Each hop multiplies the edge weight (set at compile time from how many of the target's names the source mentions) and attenuates by `graph_hop_decay`, so a two-hop association scores below a one-hop one. Traversal stops when a path can no longer clear `min_salience` or once `max_graph_nodes` entries are collected. `max_graph_depth: 0` disables expansion; per-entry factors are reported in debug as `graph_factors`.
5. **Chunk pick** - up to `max_chunks_per_entry` per entry (batched FTS `MATCH` + `entry_id IN (...)`; BM25 scores fold into salience via `direct_base + 0.2 * norm`)
6. **Salience merge** - decay prior `nce_active` chunks (`decay_rate`, `min_salience`)
7. **Budget pack** by salience
8. **Gravity tiers** (thresholds scale with `direct_base_score`):
   - salience > 0.8 → **Immediate**
   - salience ≥ 0.4 → **Context**
   - else → **Background**

**Output (`NceInjectionResult`):**

- `world_block` - Background + Context sections
- `immediate_block` - Immediate tier (intended near `<user_action>`)
- `next_active` - serialized chunk state for next turn's decay

### Config (`worlds/<id>/config.json` → `nce`)

`enabled`, `scan_depth`, `max_token_budget`, `decay_rate`, `min_salience`, `max_graph_depth`, `max_graph_nodes`, `graph_hop_decay`, `max_chunks_per_entry`, `match_whole_words`, score weights. The Studio config endpoint accepts every `NceConfig` field.

**Units:** the waterfall allocates lane budgets in *characters*; NCE packs by *estimated tokens* (`len // 4`). `prompt_budget.chars_to_tokens` converts at the boundary — passing the char budget straight through would let NCE pack roughly four times its share.

### Where NCE lands today

| Consumer | Wired? |
|----------|--------|
| Referee `<world_rules>` JSON | **Yes** |
| Narrator `[1] STATIC WORLD STATE` | **Yes** when NCE `world_block` present; else baseline `world.json` rules |
| `<immediate_lore>` | **Yes** - injected from NCE `immediate_block` |
| `nce_active` session persistence | **Yes** - `context_json` + per-turn `_runtime` in `turn_log_json` |
| `diagnostics["nce"]` | Populated via `_last_nce_debug` in `build_prompt` |

---

## 13. Technique RAG (Lane M)

**File:** `engine/technique_retrieval.py` - `TechniqueRetriever`

### Data source

`StateManager.techniques` - merged catalog from world `techniques.json` + library.

### Index

In-memory SQLite FTS5 `techniques_fts` (title, root, body), Porter tokenizer.

### Retrieval call

Every narrator turn in `build_prompt()`:

```python
retrieval_query = user_input + scene + npc_decisions
retrieved = state.retrieve_knowledge(query, allowed_for_user, top_k, max_chars)
```

`allowed_for_user` = PC `base_techniques` + `state.unlocked_techniques`.

### Permission gating

`_is_allowed_technique()` - exact title, root, or `root:*` prefix.

If BM25 returns nothing and `permission_fallback_inject=True` (default), inject allowed list at minimal score so prompt still names PC capabilities.

### Prompt landing

**Tag:** `<logic_constraints>` (inside narrator user prompt)

```
**Technique Name**: description text...
```

Clamped by `technique_text_max_chars` (token economy / preset).

### Disabled when

- `config.rag.enabled == false`
- `token_economy.rag_top_k == 0`
- Character DM with techniques off (empty allowed list → fallback message)

---

## 14. Referenced entities (Lane R)

**File:** `engine/referenced_entities.py` - `ReferencedEntityIndex`, `build_referenced_entities_block()`

### Purpose

When user/NPC text mentions entities **not in the active scene**, inject minimal reference blurbs so the narrator knows who/what was named without promoting them to `<active_entities>`.

### Index (built at `StateManager` init, cached on `referenced_entity_index`)

| Source | Blurb |
|--------|--------|
| World roster (`state.characters`) | `appearance` or trimmed `psychology` (~120 chars) |
| Techniques catalog | Title + first description line (~100 chars); FTS via `TechniqueRetriever.retrieve_mentioned()` (no permission gate) |
| Items catalog | `item_prompt_blurb()` |
| `world.json` section keys | Title + ~200 char snippet (not NCE chunks) |

### Matching

1. **Lexical** - whole-word (tokens ≥ 3 chars) + fuzzy name match for longer names; skip anyone already in `context["characters"]`.
2. **Technique FTS** - `retrieve_mentioned(scan_buffer)` on turn retrieval `primary_query`.
3. **Semantic fallback** (optional) - when lexical+FTS yield zero hits, configured embedder compares query to blurb vectors (threshold 0.72, max 2 hits). Embeddings are **lazy** (only on semantic miss). Fail-soft if embedder unavailable.

**Relationship bridge:** for matched off-scene characters, append one line from an in-scene speaker’s `state.relationships[target]` when present.

### Prompt placement

After `</active_entities>`, before `<logic_constraints>`:

```xml
<referenced_entities>
[character] Gojo Satoru - … (not in scene; reference only)
</referenced_entities>
```

### Budget (`token_economy` defaults)

- `referenced_entities_max_hits` = 5
- `referenced_entities_max_chars` = 900

### Systems toggles (`context["systems"]`)

| Flag | World play default | Character DM |
|------|-------------------|--------------|
| `referenced_entities` | `true` | `false` |
| `referenced_entities_semantic` | `true` (fail-soft) | `false` |

### Diagnostics

- `context["_last_referenced_entities_debug"]` - matches, sources, chars used, drops by cap
- Pipeline: `diagnostics.referenced_entities`, `prompt_blocks.referenced_entities`
- UI: DeploymentPanel checkboxes; AnalystLogs Lane R summary

### Relation to other lanes

- **Lane A (NCE)** - deep lore chunks; Lane R does not index NCE.
- **Lane M** - permission-gated PC techniques in `<logic_constraints>`; Lane R FTS is mention-only for any technique name.
- **Session memory** - episodic recall; Lane R is static catalog blurbs.

### Legacy note

`engine/retrieval.py` `HybridRetriever` also indexed `world_rule` docs. **Not used** by current `StateManager`. `build_prompt` still has a dead branch for `source_type == "world_rule"` hits that never occur from `TechniqueRetriever`.

---

## 15. World rules in the narrator

When RAG returns no `world_rule` hits (always, with current retriever), narrator uses:

**`_baseline_world_rules_text(state)`** - sorted keys from `state.world_rules` (flat `world.json` string fields only; **not** lorebooks - those are NCE-only).

Clamped by `world_rules_max_chars`.

**Overrides:**

- `context.standalone_world_context` - replaces entire world text (Character DM / standalone)
- `persona_only` init - caps world rules to ~900 chars

**NCE world lore** (lorebooks, sections, graph-expanded chunks) is **not** in narrator static world block until wired (§12).

---

## 16. Session memory (Lane B)

### Write path (post-turn)

1. `log_event(session_id, turn_number, "turn", content, witnesses=[...])` - FTS-indexed row in `events`
2. `witnesses_json` stores scene roster display names who attended the turn (v1: all `context.characters` names)
3. Background thread: `_embed_and_store_event()` - Ollama `nomic-embed-text` → `event_vec` (sqlite-vec, dim 768)

Also written by **analyst** (`log_event` type `analyst_extraction`, milestones).

**Skipped when:** `memory_isolated=True` or `systems.memory=False`.

**Legacy saves:** events with `witnesses_json` NULL or `[]` remain visible to all witnesses (backward compatible).

### Read path (pre-narration)

`retrieve_memory_context()` in `engine/memory_retrieval.py` (**narrator — omniscient**):

| Layer | Function |
|-------|----------|
| BM25 (first) | `search_events_bm25()` - `events_fts` |
| Semantic (fill) | `search_events_semantic()` - cosine on `event_vec`; only if BM25 underfills `total_limit` |
| Graph | `query_relations_recursive()` for up to 2 active entity names (depth ≤ 3); narrator path uses `include_graph=False` |

**Order in `build_prompt`:** episodic retrieve (+ optional broaden) runs **before** narrator NCE / technique RAG. Unused memory char budget is donated into `waterfall.nce_budget` via `reallocate_unused(..., favor="nce")`.

**Session recall gate:** `search_session_turns` runs only when injectable episodic hits are fewer than **2** (and `recall_top_k > 0`); otherwise recall is skipped with debug `reason: episodic_sufficient`.

**NPC intent (actors — epistemic isolation):** `build_decision_prompt()` calls `retrieve_witnessed_episodic()` per NPC using BM25-first then semantic fill (same witness filter).

**Analyst gating:** `execute_analyst_pipeline()` passes `<active_witnesses>` to the extractor and `filter_extractions_by_witnesses()` at commit time so off-screen characters cannot receive attribute/knowledge updates from scenes they did not attend.

**Query in `build_prompt`:** `user_input` only (not scene + NPC decisions).

**Caps:** `memory_top_k` (hits) and `memory_context_max_chars` (block size; set from the waterfall memory budget).

**Corrective broaden (Phase 2):** when `token_economy.memory_broaden_once` is set (default on `moderate` / `aggressive`) and the first episodic pass yields nothing injectable, `build_prompt` re-queries once with a broadened plan (`recall_query` → else `primary_query`). Diagnostics: `memory_retrieval.broadened`, `query_preview_before` / `_after`.

### Prompt landing

```xml
<memory_context>
[EPISODIC]
- Turn 12: User: ... Narrator: ... (≤220 chars per line)
</memory_context>
```

### Separate: active relations block

`[3] ACTIVE RELATIONS` from `get_active_relations(memory_session_id)` - deterministic session graph, not BM25 retrieval.

**Skipped when:** `memory_isolated=True` → isolation message in deterministic block too.

### Pinned memory

`context["important"]` → `<pinned_memory>` (user `/pin` commands).

### Single writer

The analyst stage in `engine.pipeline` is the only episodic write path. The tiered
LLM writer that once lived in `memory_router` was removed; `memory_router` now only
resolves the extraction tier and whether embeddings are available. A second writer
in the play loop races the event log, so route new memory needs through the analyst.

---

## 17. Deterministic state block

**Function:** `_build_deterministic_state_block(context)`

Pulls from SQLite via bulk queries:

- Attributes grouped by prefix (vitals, status, inventory, location, knowledge, …)
- **Suppressed prefixes:** `profile`, `legacy`, `world`, `procedural_rule`
- Active agendas per character
- Entity voice settings
- Entity memos (inactive suppressed if `_budget_suppress_inactive_memos`)

**Truncated by:** `token_economy.max_state_chars` (default 3000).

Synced **before** prompt via `push_state_to_db` in `_stage_sync_math` (unless `memory_isolated`).

---

## 18. Dialogue bank and per-character examples

Three distinct voice mechanisms:

### A. Per-character example dialogue

**Source:** character card `mes_example`, `example_dialogue`, `dialogue_templates`

**Function:** `character_example_dialogue_for_prompt()` - expands `{{user}}`/`{{char}}`

**Location:** Inside `<active_entities>` per character block

**Purpose:** Single-character voice reference

### B. Ensemble dialogue bank

**Source:** `worlds/<id>/dialogue_exchanges.jsonl`

**Selector:** `DialogueExchangeBank.select()` via `state.select_dialogue_exchanges()`

**Scoring:** participant match + state (`combat`/`downtime`) + tier + trigger_tags + priority

**Caps:** `dialogue_bank_top_k`, `dialogue_bank_max_chars` (aggressive preset → 0 = disabled)

**Location:** `<ensemble_examples>` inside `<turn_frame>`

**Purpose:** Multi-character chemistry (STYLE REFERENCE ONLY)

### C. Tier few-shot examples

**Source:** `worlds/<id>/examples.json`

**Passed as:** `few_shot` kwarg to narrator LLM call (separate from user prompt string)

**Purpose:** Shape narration XML structure and beat style per tier

---

## 19. Hard rules

**Storage:** SQLite `rules` table (`scope`: `world` | `character`)

**Load:** `get_active_rules(world_entity_id, character_entity_ids)`

**Injection:** Referee only - `<hard_rules>` block

**World/character entity IDs for rules:**

- Skipped for `standalone`, `character_dm`, `dm_*` worlds
- Otherwise world slug → entity id; roster names → character entity ids

**Verdict:** `INVALID_RULE` blocks turn entirely (no narration).

Studio **Library Rules** UI writes these scopes.

---

## 20. Analyst pipeline

**File:** `engine/analyst.py`  
**Entry:** `execute_analyst_pipeline(message, context, ask_fn)` - post-turn only

### Stages

1. **Extractor** (`run_extractor`) — single LLM call; returns `changes[]` or `[]` (no separate classifier).  
2. **Bulk validator** (`run_bulk_validator`) — one LLM call for all items needing validation (high-confidence / DM firewall items skip).  
3. **Validate retry (Phase 2, opt-in)** — when `token_economy.analyst_validate_retry` is explicitly set and any targeted item is `contradiction`, re-extract once with feedback and validate once more. Cap: 1 retry. **Off by default** (extra LLM); prefer code-side gates. Diagnostics: `analyst_pipeline.validate_retry`.  
4. **Commit** — `apply_vitals_delta`, `bulk_set_attributes`, `bulk_set_relations`, `log_event`

### Confidence tiers (`get_confidence_tier`)

| Confidence | Behavior |
|------------|----------|
| ≥ 0.85 | Auto-commit |
| ≥ 0.60 | Commit + flag |
| < 0.60 | Reject |

### Character DM firewall

`_build_dm_firewall()` - only target NPC + player names; other entities get `firewalled` on relations.

### Sandbox lore promotion

`maybe_promote_sandbox_lore()` - milestones (conf ≥ 0.70) and firewalled relations → `dm_*/world.json` sections → NCE recompile.

In Character DM, analyst now runs in **sandbox-only mode** (`persist_changes=False`) even when `memory_isolated=True`, then promotions are applied to sandbox `world.json`.

---

## 21. Token economy and prompt budget

### Presets (`TOKEN_ECONOMY_PRESETS`)

Merged at init via `resolve_token_economy(config, init_preset)`. **`off` is default play** — engine `TokenBudgetConfig` + NCE defaults apply. Use presets only for free-tier API throughput (Groq TPM/RPM), not dollar savings.

| Key | off (default) | moderate | aggressive |
|-----|---------------|----------|------------|
| `max_history_turns` | 10 (DB budget) | 5 | 2 |
| `rag_top_k` / `rag_max_chars` | DB (`600` tok → 2400 chars) | 3 / 1200 | 2 / 800 |
| `dialogue_bank_top_k` | default | 1 | **0** (off) |
| `world_rules_max_chars` | default | 8000 | 5000 |
| `narration_max_tokens` | default | 768 | 640 |
| `decision_max_tokens` | default | 512 | 384 |
| `skip_validation_llm` | - | - | **true** |
| `skip_narration_few_shot` | - | - | **true** |
| `always_pruned_character_profiles` | - | - | **true** |

### DB budget (`TokenBudgetConfig` in `model_config.py`)

Stored as `task='budget'` in SQLite. Applied by `apply_token_budget()`:

- `history_turns` - trim history list
- `max_active_entities` - cap roster (PC kept first)
- `rag_max_tokens` → `rag_max_chars = tokens * 4`
- `inject_inactive_memos` - suppress inactive memos in state block
- `prompt_total_max_chars` (default **24000**), `waterfall_tier1_history_chars` (default **2000** — history slice counted for allocation only), waterfall shares

### Waterfall budget (`engine/prompt_budget.py`)

**Designed allocation:**

1. **Tier 1 (fixed):** scene, user line, NPC decisions, capped history slice (budget sizing only)
2. **Tier 2 (reserved):** dialogue bank (~800 chars default)
3. **Tier 3 (remainder):** 15% techniques, then 70% NCE / 30% session memory with reallocation

**NCE defaults (play):** `max_token_budget` **2800**, `max_chunks_per_entry` **3**. Waterfall may allocate more when tier-1 is small.

**Integration status:** Waterfall allocation is applied in `build_prompt()` (`measure_tier1_for_waterfall()` + `allocate()`), with dialogue reservation and NCE/technique budgeting exposed in diagnostics.

---

## 22. Character DM mode

### Provisioning

`engine/dm_sandbox.py` - copies target character into private `worlds/dm_<hash>/` with minimal world scaffold.

### Init flags

| Setting | Character DM default |
|---------|---------------------|
| `chat_mode` | `"character_dm"` |
| `memory_isolated` | `True` |
| `systems.inventory` | `True` |
| `systems.techniques` | `True` |
| `systems.npc_intent` | `True` |
| `systems.rules_validation` | `True` |
| `systems.analyst` | `True` |
| `systems.memory` | `True` |
| `systems.referenced_entities` | `False` |

### Effects of `memory_isolated=True`

- `push_state_to_db` skipped in sync math
- `_build_deterministic_state_block` returns isolation message
- `_build_active_relations_block` skipped
- Shared-world episodic `log_event` + embeddings skipped
- **Analyst still runs** in sandbox-only mode (`run_sandbox_only_analyst`) — extracts/promotes lore inside the DM sandbox without polluting the source world's memory graph
- Episodic `<memory_context>` from shared sessions stays sparse in DM

### Protocol

Uses **combat** kernel by default (mechanics on). **Dramatic** only if deploy disables both `techniques` and `inventory`.

### Player identity

- Required `user_character_label` (or persona name)
- `{{user}}` expanded in first_message, example dialogue, profile fields
- Optional `persona_id` → semantic bootstrap at init

### UI

Opening message renders as mixed prose (`RegularTurn.jsx` `kind: 'opening'`) - not framed as single dialogue line.

---

## 23. Data stores

### World files (`worlds/<id>/`)

| File | Purpose |
|------|---------|
| `config.json` | World metadata, `nce`, `rag`, `dialogue_bank`, `system_runtime` |
| `world.json` | World rules strings, `sections`, `intro_message` |
| `characters/<id>.json` | Per-cast entry: stub, `_patch`, override, or persona instance |
| `techniques.json` | Technique definitions / patches |
| `items.json` | Item catalog / patches |
| `examples.json` | Tier few-shot narration examples |
| `dialogue_exchanges.jsonl` | Ensemble bank |
| `nce_index.json` | Compiled NCE cache |
| `lorebooks/*.json` | ST-style lore entries |
| `characters.json` | **Legacy** monolith (migrated to per-file on first Studio/API load) |

### Global library (`library/`)

`characters/<id>.json`, `techniques.json`, `items.json`, portraits — shared across worlds. Legacy `characters.json` monolith auto-migrates to per-file layout.

### SQLite (`saves/engine.db`)

**Memory graph** (`memory_store.py`): entities, attributes, relations, events, event embeddings, rules, agendas, voices, memos, world clock.

**Model config** (`model_config.py`): per-task routing chains, token budget.

**Sessions** (`session_store.py`): turn logs, metadata, branch info, autosave.

---

## 24. Frontend orchestration

**Hook:** `frontend/src/hooks/useChatState.jsx`

| Action | API |
|--------|-----|
| Init | `POST /api/init` |
| Turn | `POST /api/turn` |
| Load | `POST /api/load` |
| Regenerate | `POST /api/turn/regenerate` |

Init passes: `world`, `user_character`, `user_character_label`, `persona_id`, `chat_mode`, `target_character_id`, `systems`, `scene`.

Character DM wizard (`DeploymentPanel.jsx`) requires player name before start.

Panels rendered by `RegularTurn.jsx` / `MangaPage.jsx` from `turn.panels[]`.

Model settings UI (`ModelSettings.jsx`) edits `/api/settings/models` - does not affect play until saved to DB (loaded each turn into `routing_config`).

---

## 25. Configuration layers

```
.env keys (ANTHROPIC, OPENAI, GROQ, OLLAMA_BASE_URL)
    ↓
SQLite model_config (per-task routing + budget) - Settings UI
    ↓
world config.json (nce, rag, dialogue_bank, token_economy preset)
    ↓
/api/init (token_economy_preset, systems, persona_only)
    ↓
session context.inference (temps, model override, groq key override)
    ↓
per-turn token_economy dict (merged preset + overrides)
```

---

## 26. Diagnostics and observability

Each turn populates `diagnostics` in API response:

| Key | Content |
|-----|---------|
| `referee_skip` / `intent_skip` / `analyst_skip` | Skip flags + reasons |
| `llm_stages` | Which LLM stages actually ran |
| `narration_prompt` | Full narrator user prompt |
| `prompt_blocks` | Extracted XML sections |
| `retrieval` | Technique RAG debug |
| `memory_retrieval` | Episodic hit counts |
| `dialogue_bank` | Exchange selection debug |
| `waterfall` | Full allocation debug (tier usage + lane budgets/reallocation) |
| `nce` | Reserved; not populated from build_prompt today |
| `analyst_pipeline` | Extraction results or skip |
| `cache_telemetry` | Anthropic prompt cache stats |
| `token_totals_this_turn` / `token_totals_session` | Cumulative tokens |

`engine/llm_debug.py` records stage skips.

---

## 27. Known gaps and wiring status

Honest status as of June 2026:

| Feature | Implementation | Narrator prompt |
|---------|----------------|-----------------|
| Technique FTS RAG | Complete | **Wired** → `<logic_constraints>` |
| Episodic memory retrieval | Complete | **Wired** → `<memory_context>` |
| Dialogue bank | Complete | **Wired** → `<ensemble_examples>` |
| Baseline world.json rules | Complete | **Wired** → `[1] STATIC WORLD STATE` |
| NCE `run_turn` | Complete | **Wired** (referee + narrator blocks) |
| NCE `immediate_block` | Complete | **Wired** → `<immediate_lore>` |
| NCE `world_block` | Complete | **Wired** into static world section when present |
| NCE `nce_active` decay | Complete | **Persisted** in session context + turn runtime |
| Waterfall `allocate()` | Complete | **Called** in `build_prompt`; technique + memory budgets applied to `rag_max_chars` / `memory_context_max_chars` |
| `<recall_context>` | Complete | **Filled** when session FTS recall hits |
| `_session_atmosphere_block` / `_narration_length_hint` | Complete | **Called** in `build_prompt`; empty when `session_prefs` use defaults (UI does not set weather/verbosity yet) |
| `classifier` / `summarizer` tasks | Config only | Analyst uses `analyst` route; classifier inside analyst |
| Character DM lore promotion | Complete | **Wired** via sandbox-only analyst |
| Ollama routed model | Complete | Uses `kwargs["model"]` from router (default `llama3.1:8b`) |
| `/api/turn` streaming | Complete | **Exposed**; frontend consumes NDJSON when enabled |
| Post-turn `<world_update>` parser | Removed | Legacy UI may show old turn panels |
| `player_template` provisioning | Removed | Persona vitals from `system_math`; mechanics edited per instance |

### Remaining gaps

- Saves created before June 2026 may lack `_runtime` in turn log → rewind cannot restore per-turn lore activation on those sessions
- **Agenda tick** — `tick_agendas` issues one LLM call per active agenda row (cost multiplier; not capped)
- **Settings `classifier` task** — UI slot exists; analyst pipeline routes classifier calls through the `analyst` task label

### Remediated (June 2026 audit)

| Issue | Fix |
|-------|-----|
| Duplicate `entities.name` rows | Case-insensitive unique index + idempotent `create_entity()` |
| `set_attribute` / `set_relation` races | `BEGIN IMMEDIATE` transactions |
| OpenAI streaming gap | `openai` branch in `_call_provider_stream` |
| Event loop blocked by SQLite in pipeline | `asyncio.to_thread` for `push_state_to_db` / `advance_world_time` |
| Case-sensitive entity lookup | `COLLATE NOCASE` / `lower(name)` bulk lookup |
| Waterfall memory/RAG caps ignored | `technique_budget` → `rag_max_chars`; `memory_budget` → memory block caps |
| Relation validator bypass | `run_bulk_validator` invokes LLM for `relation` extractions |

Narrator slim-down (`world_update` removal, analyst vitals as primary path) is described in §5 (turn pipeline) and §20 (analyst pipeline).

---

## Appendix A - Retrieval lane summary

| Lane | Name | Index | Query inputs | Gating | Prompt tag |
|------|------|-------|--------------|--------|------------|
| A | NCE lore | FTS5 + graph | history, scene, user, NPC decisions | keyword activation, inclusion groups | Referee `<world_rules>`; narrator `world_block` + `<immediate_lore>` |
| M | Techniques | FTS5 | user + scene + NPC decisions | PC allowed techniques | `<logic_constraints>` |
| B | Episodic memory | FTS5 + vectors | user input only | session id | `<memory_context>` |
| - | Baseline world | none | n/a | n/a | `[1] STATIC WORLD STATE` |
| - | Dialogue bank | JSONL scan | user + scene + NPC decisions | participants in scene | `<ensemble_examples>` |
| - | Relations | SQLite | n/a | session id | `[3] ACTIVE RELATIONS` |
| - | Deterministic state | SQLite | n/a | active entities | `[2] DYNAMIC ENTITY STATE` |

---

## Appendix B - LLM call diagram

```mermaid
flowchart TD
    subgraph turn [Single Turn]
        A[Player input] --> B{Slash command?}
        B -->|yes| Z[Early exit panels]
        B -->|no| C[Combat math]
        C --> D{Skip referee?}
        D -->|no| E[LLM referee]
        D -->|yes| F[VALID]
        E --> G{INVALID_RULE?}
        G -->|yes| H[Block turn]
        G -->|no| F
        F --> I{Skip intent?}
        I -->|no| J[LLM intent]
        I -->|yes| K[Empty decisions]
        J --> L[sync_state_to_db]
        K --> L
        L --> M[build_prompt + LLM narrator]
        M --> N[Parse narration strip commands]
        N --> O{Skip analyst?}
        O -->|no| P[LLM analyst vitals_delta]
        O -->|yes| Q[Skip]
        P --> P2[Ghost SYS_COMMAND fallback deduped]
        Q --> P2
        P2 --> R[log_event + embed]
        R --> S[Panels + history]
    end
```

---

## Appendix C - File index (injection-related)

```
engine/context/__init__.py     build_prompt, build_decision_prompt, compile_system_prompt
engine/pipeline/__init__.py    TurnPipeline stages
engine/prompts/library.yaml    System kernel + protocols
engine/message_format.py       RP markup block
engine/nce/engine.py           NceEngine.run_turn
engine/technique_retrieval.py  TechniqueRetriever
engine/memory_retrieval.py     retrieve_memory_context
engine/memory_store.py         SQLite graph + events
engine/dialogue_bank.py        Ensemble selection
engine/hard_rules.py           Referee composition
engine/analyst.py                Post-turn extraction
engine/prompt_budget.py        Waterfall allocation
engine/llm_router.py           Provider routing
engine/model_config.py         Task defaults + DB
engine/state_manager.py        World load + retrieval facades
engine/authoring.py            {{user}}/{{char}} expansion
api/__init__.py                  Init, turn, settings API
```

---

*Document generated from codebase inspection. When wiring changes, update §26 first.*
