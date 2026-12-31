# Module map

Last verified: 2026-12-23.

Navigability index for ElephantTavern. For invariants and turn-stage detail, read
[`AGENT_ARCHITECTURE.md`](AGENT_ARCHITECTURE.md). For a one-page agent landing,
see repo-root [`AGENTS.md`](../../AGENTS.md).

**Convention:** paths ending in `/` are packages. Prefer the canonical path when
editing behavior.

### Shim / barrel / aggregator legend

Module docstrings use these first-line markers:

| Marker | Meaning |
|--------|---------|
| `SHIM → <canonical>` | Re-export / `sys.modules` alias. Do not add behavior; edit the canonical module. |
| `PUBLIC BARREL → <package>` | Stable import surface over a package (e.g. `memory_store` → `engine.memory`). |
| `COMPAT AGGREGATOR → <parts>` | Multi-module compatibility surface (e.g. `context.runtime`). |

In tables below, **SHIM** / **BARREL** / **AGGREGATOR** label those roles.

---

## Turn spine

| Concern | Path | Notes |
|--------|------|--------|
| HTTP turn / stream | `api/routers/play.py` | Mutating play routes |
| Post-turn persist, deferred Analyst | `api/play_runtime.py` | After `TurnPipeline.run` returns |
| Turn orchestration | `engine/pipeline/turn.py` | `TurnPipeline.run` — **authoritative stage order** |
| Public import | `engine.pipeline` | Barrel over pipeline package |
| Combat stage mixin | `engine/pipeline/turn_combat.py` | |
| Referee / intent | `engine/pipeline/turn_referee_intent.py` | |
| Narration stage | `engine/pipeline/turn_narration_stage.py` | |
| Post-sync | `engine/pipeline/turn_post_sync.py` | Ledger commit, optional ledger-only repair, analyst gate |
| DPR / social-combat stations | `engine/pipeline/dpr.py` | |
| Narration station | `engine/pipeline/narration.py` | |
| Turn rail | `engine/pipeline/turn_rail.py` | |
| Social stage (Talk/social) | `engine/director/` | Facts + legal tags; not per-NPC agents |
| Play ledger projection | `engine/ledger_view.py` | Cards, relations, knowledge, secret ids, commitments |
| Live systems projection | `engine/systems_view.py` | Stage/take/firewall/occupancy; no secret bodies |
| Visual map | `docs/media/turn-spine.svg` | |

---

## Prompts

| Concern | Path | Notes |
|--------|------|--------|
| Prompt package (canonical) | `engine/context/prompts/` | Not a single `prompts.py` file |
| Assemble / `build_prompt` | `engine/context/prompts/assemble.py` | |
| System / laws | `engine/context/prompts/system.py` | |
| Decision / planner prompts | `engine/context/prompts/decision.py` | |
| Prompt blocks | `engine/context/prompts/blocks.py` | |
| Package barrel | `engine/context/prompts/__init__.py` | |
| **SHIM** assemble | `engine/context/prompt_assemble.py` | → `prompts.assemble` |
| **SHIM** blocks | `engine/context/prompt_blocks.py` | → `prompts.blocks` |
| **SHIM** system | `engine/context/prompt_system.py` | → `prompts.system` |
| **SHIM** decision | `engine/context/prompt_decision.py` | → `prompts.decision` |
| **AGGREGATOR** | `engine.context.runtime` | prompts + roster_labels + session lifecycle/persist |
| Public context barrel | `engine.context` | Re-exports prompts once |
| Authored prompt YAML | `engine/prompts/library.yaml` | Templates, not assembly |
| Prompt overrides | `engine/prompt_overrides.py` | SQLite prose over `library.yaml` |
| Budget / hard cap | `engine/prompt_budget.py` | |
| Markup helpers | `engine/prompt_markup.py` | |
| Live history / epoch compact | `engine/turn_history.py` | Append-only until `compact_live_history` |
| Narrator history prefix | [`NARRATOR_HISTORY_PREFIX.md`](NARRATOR_HISTORY_PREFIX.md) | Append-only history and prefix-cache compact |

---

## Presence vs location

**Wrong-package trap:** `presence` = who is on scene; `location` = where places are.
Do not put occupancy logic in `location/` or place-graph edits in `presence/`.

| Concern | Package | Notes |
|--------|---------|--------|
| Who is on scene, arrivals, occupancy | `engine/presence/` | Cast / occupancy. Site travel drops non-travelers; `/remove` and God Mode despawn. `carried.py` keeps the pocket across leave/rejoin and heals pools over five turns |
| Occupancy limits / cooldowns | `engine/presence/occupancy.py` | |
| Factions: members, goals, allies, enemies, group secrets | `engine/factions.py` | `<factions>` prompt block, planner line, audience expansion. Authored in `worlds/<id>/factions.json` |
| Arrival / commit / boundary | `arrival.py`, `commit.py`, `boundary.py`, `roster.py` | under `presence/`. No prose despawn or arrival-verb spawn |
| Places, resolve, travel, scene snapshot text | `engine/location/` | Geography / place graph |
| Narrator scene framing | `engine/location/narrator_scene.py` | |
| Authored facts about the current place | `engine/location/place_facts.py` | Description, holder, house rules, after dark, ways out |
| Location travel | `engine/location/travel.py` | Distinct from presence travel helpers |

If you need “can this NPC walk in?” start in **presence**. If you need “where is X / how do we describe the place?” start in **location**.

---

## Analyst + ESE

| Concern | Path | Notes |
|--------|------|--------|
| Analyst package | `engine/analyst/` | Extract / validate / pipeline |
| Public import | `engine.analyst` | |
| Extraction | `engine/analyst/extract.py` | A ledger callback asks for this beat's durable facts. Callback promise rows are recorded in `callback_promises.py` |
| Validation | `engine/analyst/validate.py` | |
| Analyst pipeline | `engine/analyst/pipeline.py` | |
| ESE apply package | `engine/ese/` | Deterministic apply |
| Public import | `engine.ese` | |
| Apply ops | `engine/ese/apply.py` | |
| Combat-related ESE | `engine/ese/combat.py` | |
| Persist applied ops | `engine/ese/persist.py` | |
| **SHIM** | `engine/ese_apply.py` | → `engine.ese` / `ese.apply`; tests/patches often import the shim |

---

## Memory + session durability

| Concern | Path | Notes |
|--------|------|--------|
| **BARREL** | `engine/memory_store.py` | → `engine.memory`; prefer for imports |
| Implementation package | `engine/memory/` | `schema`, `identity`, `attributes`, `events`, … |
| Off-screen beats | `engine/world_events/` | Relation, place, stat, and live status blocks; witnessed sentence. Own `world_event` model (default temperature 1.1). No lore block. The beat does not write the relation. |
| Goals while time passes | `engine/goal_moves.py` | Story time since the last moves decides how many. Python picks who and rolls how it goes, the `world_event` model writes one sentence. Rows are `world_event` with `source: goal_move`. `[NEWS]` holds only what a stranger could notice |
| Storylines | `engine/storylines/` | `authored` (the world file), `record` (rows and their fold), `moves` (dice, one model call), `telling` (`[STORYLINES]`, analyst block, the player's list), `scene` (what a reply changed), `commands` (`/storyline`). State is the fold of `events` rows of type `storyline`; nothing is kept in the context |
| Relation label steps | `engine/relation_steps.py` | Analyst proposes the next word. A live row retires the old predicate and sits above the card triple. The hostile-to-neutral line is `session_prefs.relation_neutral_below` (default 0.35). |
| Episodic retrieval | `engine/memory/retrieval.py` | Barrel over fuse/bm25/semantic/mentions/… |
| Turn notes | `engine/memory/turn_notes.py` | Up to six plain sentences per finished turn, each with its own vector in `event_notes`. Written in the background with the analyst's model. The scene search uses them to find turns. |
| Lasting facts | `engine/memory/lasting_facts.py` | Marks the notes that stay true, and lets the analyst's model pick the ones a message calls for. Shown as `[LASTING]`. |
| Telling a secret | `engine/secret_telling.py` | Asks whether somebody here tells the player a secret in this reply. |
| Dice | `engine/skill_rolls.py` | Off unless `systems.rolls`. Asks whether a message is a try that could fail, rolls a d20, and gives the narrator the decided result. |
| Is this right? | `engine/memory/check_reply.py` | Names the notes one reply contradicts, when the player asks. |
| Corrected memories | `engine/memory/note_fixes.py` | The player rewords or forgets a note, or forgets a scene, for this chat. |
| Entity mentions | `engine/memory/mentions.py` | Derived `event_mentions` index. Known phrases only. Injection still uses the turn quote. |
| Person and place aliases | `engine/memory/entity_aliases.py` | Authored and session aliases for characters and locations. A unique beat pairing can bind a title. Query expansion appends the canonical name. |
| Memory system (thinking map) | `docs/architecture/EPISODIC_RETRIEVAL.md` | History, ledger, quotes, BM25 + CPU embedder, story-object cards vs the pocket |
| Connect OpenRouter | `engine/openrouter_connect.py`, `/connect/openrouter` | Sign-in (OAuth PKCE) that ends in a saved key. One attempt at a time, secret stays in this process |
| Second start, busy port | `engine/already_open.py` | Shows the running app instead of opening the same saves twice |
| Tuning sets | `engine/prompt_overrides.py`, `engine/tuning.py`, `/settings/tuning/*` | Edited prompts, numbers and switches; per world; saved as files. A new job adds its prompt to `_IN_CODE` and its numbers to `KNOBS` |
| Ask the narrator | `engine/ask_narrator.py`, `POST /turn/ask` | A question outside the story. Player's scenes, facts of scenes they were in, public world pages. Writes nothing |
| People the story made up | `engine/story_people.py` | `kind` on a story card says person or thing. Sorted behind the turn. `<story_people>` block, `/session/people`, and `keep`, which writes a library card linked by a `kept` fact of this chat |
| Story-object cards | `engine/story_objects.py` | Session item/concept entities, versioned facts, holds beside the pocket |
| Replay | `engine/memory/replay.py` | |
| Policy / tiers | `engine/memory/policy.py` | |
| Save documents / turn search | `engine/session_store.py` | SQLite owner for saves |
| Daily backups / restore | `engine/backups.py`, `api/routers/backups.py` | Hard-linked folders in `backups/`; a restore is applied at the next start |
| Context save/load helpers | `engine/context/session_persist.py` | |
| Session create / history | `engine/context/session_lifecycle.py` | |
| World/catalog owner | `engine/state_manager.py` | |
| Visual map | `docs/media/memory-recall.svg`, `state-truth.svg` | |

---

## Combat (split intentionally)

**Wrong-package trap:** `combat/` = turn vitals helpers; `combat_state/` = incap /
combat flags. DPR lives in the pipeline (`dpr.py`), not in either package.
Do not merge these casually.

| Concern | Path | Notes |
|--------|------|--------|
| Turn vitals / combat helpers | `engine/combat/` | e.g. `turn_vitals.py` |
| Incapacitation / combat-state flags | `engine/combat_state/` | Including `incapacitation.py` |
| DPR (combat_active or named technique) | `engine/pipeline/dpr.py` | Station inside turn pipeline |
| Vitals apply | `engine/vitals_apply.py` | Root helper |

---

## Providers + routing

| Concern | Path | Notes |
|--------|------|--------|
| Router / capabilities / cooldowns | `engine/llm_router/` | Routing + structured output |
| Provider adapters (canonical) | `engine/providers/` | `anthropic`, `gemini`, `openai`, `openai_compat`, `groq`, `local`; `stream_lines` reads blocking streams off the event loop |
| **SHIM** adapters | `engine/engine_*.py` | → `engine.providers.*` (kept import paths) |
| Local backends | `engine/local_backends.py` | |
| Model config / ready routing | `engine/model_config.py` | |
| Model catalog | `engine/model_catalog.py` | |
| OpenAI-compat config | `engine/openai_compat_config.py` | Cerebras, SambaNova, OpenRouter, Mistral, GitHub Models, Cohere, DeepSeek, Qwen |
| Gemini safety | `engine/gemini_safety.py` | |

---

## Narration

**Wrong-package trap:** all narration helpers live under `narration_panels/`; root
`narration_*.py` paths are **SHIMs** only. Edit canonical modules in the package.

| Concern | Path | Notes |
|--------|------|--------|
| Panels / stream / schemas / repair | `engine/narration_panels/` | Parse and structure |
| `[Name]` / `[Present]` read as tags | `engine/narration_panels/square_tags.py` | Runs first on every reply; other brackets are story text |
| Ledger peel / commit / coverage / repair | `engine/narration_panels/ledger_tail.py`, `ledger_commit.py`, `ledger_coverage.py`, `ledger_repair.py` | Narrator proposes; Python applies a named change. A missing or cut close may ask the narrator for the ledger alone. Restated on-file repair rows are stripped; a repaired character fact stays only when this beat used its value words; an empty remainder closes as `none` |
| Pacing / quality / checks | `engine/narration_panels/pacing.py`, `quality.py`, `checks.py` | Canonical |
| Same-turn regen beat | `engine/narration_panels/regen_variety.py` | Experiment: alternate beat after repeated regens; hotter temperature and a new seed |
| **SHIM** pacing / quality / checks | `engine/narration_pacing.py`, etc. | Kept import paths |
| Legacy prose path | `engine/narration_panels/legacy_prose.py` | |
| Player speech helpers | `engine/narration_panels/player_speech.py` | |
| Style steering | `engine/style_steering.py` | |
| Message format / prose markers | `engine/message_format.py` | |

---

## Chronology

| Concern | Path | Notes |
|--------|------|--------|
| Canonical package | `engine/chrono/` | `commit`, `tick`, bands, display |
| **SHIM** commit | `engine/chrono_commit.py` | → `engine.chrono` |
| **SHIM** bands | `engine/chrono_bands.py` | → `engine.chrono.bands` |
| Live `context["chrono"]` writes | only via `chrono.commit` / `chrono.tick` | See AGENT_ARCHITECTURE |

---

## Import / ingest / library

| Concern | Path | Notes |
|--------|------|--------|
| Import package (canonical) | `engine/importing/` | `chat_import`, `chat_archives`, `card_*`, `ingest`, `st_folder_import` |
| **SHIM** import paths | `engine/chat_import.py`, `chat_archives.py`, `card_ingestor.py`, `card_parser.py`, `ingest.py`, `st_folder_import.py` | Kept import paths |
| Import memory scan (sandbox) | `engine/import_memory_scan.py` | Character DM only |
| Library package (canonical) | `engine/library/` | `io`, `ops`, `items`, `techniques`, `status`, `tracks`, `bulk_import` |
| **SHIM** library paths | `engine/library_*.py` | Kept import paths (`library_import` → `bulk_import`) |
| HTTP import routes | `api/routers/import_chats.py`, `import_cards.py` | |

Engine import/studio modules must **not** import `GAME_SESSION`.

---

## Character DM / adaptive play

| Concern | Path | Notes |
|--------|------|--------|
| Sandbox topology | `engine/dm_sandbox.py` | Character DM isolation |
| Adaptive profile | `engine/play_profile.py` | Talk/Play depth defaults |
| Demo seeds | `engine/demo_session.py` | Does not assign `GAME_SESSION` |
| Runtime roster bootstrap | `engine/runtime_roster.py` | |

---

## Studio / authoring

| Concern | Path | Notes |
|--------|------|--------|
| Studio engine package | `engine/studio/` | World authoring, linter, media |
| Authoring helpers | `engine/authoring.py` | |
| Ids and words of names in any alphabet | `engine/name_ids.py` | The browser has the same id rule in `frontend/src/utils/nameId.js` |
| Pronouns | `engine/pronouns.py` | From the card as it is now, never from a name. On stage they stand on the card; for people who are only named, a `Pronouns:` line closes `<now>`, and the Analyst, goal moves, `/ask` and suggestions get one too |
| Studio HTTP | `api/routers/studio.py` | |
| Studio UI | `frontend/src/studio/` | `WorldEditor.jsx`, `CharacterEditor.jsx` |

---

## Session HTTP

| Concern | Path | Notes |
|--------|------|--------|
| Route table | `api/routers/session.py` | |
| Init | `api/routers/session_init.py` | |
| Load | `api/routers/session_load.py` | |
| Timeline / rewind / branch | `api/routers/session_timeline.py` | |
| Copy a save's memory (branch, import) | `engine/memory/session_copy.py` | Also `carry_session_identity` for snapshots |
| Prefs | `api/routers/session_prefs.py` | |
| Live session dict | `api/state.py` → `GAME_SESSION` | Process-global |

Flow: **HTTP router → `play_runtime` / session helpers → `TurnPipeline` / stores**.

---

## Extensions

| Concern | Path | Notes |
|--------|------|--------|
| Five-hook Python host | `engine/extensions/host.py` | `Contribution`, `on_turn`, `commands`, `notebook`, `quiet`, `in_chat` depth |
| Built-in summary extension | `engine/extensions/summary.py` | Gated by `systems.extension_summary` |

SillyTavern folder import copies cards, chats, lore, and personas. Extensions, regex, presets, and scripts stay in the source folder and do not run.

---

## Frontend play UI

| Concern | Path | Notes |
|--------|------|--------|
| App shell | `frontend/src/App.jsx` | |
| Play chat state | `frontend/src/hooks/useChatState.jsx` | Projection, not truth |
| Play chrome | `frontend/src/components/play/PlayChatChrome.jsx` | Large hub |
| Play components | `frontend/src/components/play/` | Dense; start from filenames |
| Deploy | `frontend/src/home/DeploymentPanel.jsx` | |
| Narrow / phone layout | `frontend/src/utils/playNarrow.js`, `hooks/useNarrowLayout.js`, `styles/mobile.css` | Play: Around sheet + wing trees; Studio: list + section pager; not presentation-only |

---

## Tests + scripts

| Concern | Path | Notes |
|--------|------|--------|
| Unit / integration tests | `tests/test_*.py` | Flat; prefixes often mirror domains (`test_analyst_*`, `test_memory_*`) |
| Offline gauntlets | `tests/gauntlets/` | Marker `gauntlet` |
| Markers | `pytest.ini` | `live`, `slow`, `gauntlet` |
| Default safe run | `pytest tests -m "not live"` | |
| Source play bootstrap | `scripts/start.py` | venv, packages, shipped `frontend/dist`, embedder, then `desktop/run_desktop.py`. Node rebuilds the UI only with `--rebuild-ui` or when `frontend/dist` is missing. | |
| Legacy surface audit | `scripts/audit_legacy_surface.py` | |
| Live probes / dumps | Local-only on disk (`.gitignore`). There are no tracked `scripts/live_*.py` files. Tracked dump helper: `scripts/dump_role_prompts.py`. Local probes include `scripts/_live_*.py` and gitignored soaks / gauntlets listed in `.gitignore`. | |

See [`tests/README.md`](../../tests/README.md).

---

## Moved packages

Four clusters live **behind root SHIMs** (kept import paths unchanged):

| Cluster | Canonical package | Kept root shims |
|---------|-------------------|-----------------|
| Providers | `engine/providers/` | `engine/engine_*.py` |
| Narration helpers | `engine/narration_panels/{pacing,quality,checks}.py` | `engine/narration_*.py` |
| Library CRUD | `engine/library/` | `engine/library_*.py` (`library_import` → `bulk_import`) |
| Import surface | `engine/importing/` | `chat_import`, `chat_archives`, `card_*`, `ingest`, `st_folder_import` |

**Still deferred:** `llm_router/__init__.py` internals, `session_store.py`,
frontend megamodules (`PlayChatChrome`, `useChatState`, etc.).
