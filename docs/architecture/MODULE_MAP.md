# Module map

Last verified: 2026-10-09.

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
| Post-sync | `engine/pipeline/turn_post_sync.py` | |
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
| Why history stopped sliding | [`NARRATOR_HISTORY_PREFIX.md`](NARRATOR_HISTORY_PREFIX.md) | Plain-language cache note |

---

## Presence vs location

**Wrong-package trap:** `presence` = who is on scene; `location` = where places are.
Do not put occupancy logic in `location/` or place-graph edits in `presence/`.

| Concern | Package | Notes |
|--------|---------|--------|
| Who is on scene, arrivals, occupancy | `engine/presence/` | Cast / occupancy. Site travel drops non-travelers; `/remove` and God Mode despawn. `carried.py` keeps the pocket across leave/rejoin and heals pools over five turns |
| Occupancy limits / cooldowns | `engine/presence/occupancy.py` | |
| Arrival / commit / boundary | `arrival.py`, `commit.py`, `boundary.py`, `roster.py` | under `presence/`. No prose despawn or arrival-verb spawn |
| Places, resolve, travel, scene snapshot text | `engine/location/` | Geography / place graph |
| Narrator scene framing | `engine/location/narrator_scene.py` | |
| Location travel | `engine/location/travel.py` | Distinct from presence travel helpers |

If you need “can this NPC walk in?” start in **presence**. If you need “where is X / how do we describe the place?” start in **location**.

---

## Analyst + ESE

| Concern | Path | Notes |
|--------|------|--------|
| Analyst package | `engine/analyst/` | Extract / validate / pipeline |
| Public import | `engine.analyst` | |
| Extraction | `engine/analyst/extract.py` | |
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
| Relation label steps | `engine/relation_steps.py` | Analyst proposes the next word. A live row retires the old predicate and sits above the card triple. The hostile-to-neutral line is `session_prefs.relation_neutral_below` (default 0.35). |
| Episodic retrieval | `engine/memory/retrieval.py` | Barrel over fuse/bm25/semantic/… |
| Memory system (thinking map) | `docs/architecture/EPISODIC_RETRIEVAL.md` | History, ledger, quotes, BM25 + CPU embedder, story-object cards vs the pocket |
| Story-object cards | `engine/story_objects.py` | Session item/concept entities, versioned facts, holds beside the pocket |
| Replay | `engine/memory/replay.py` | |
| Policy / tiers | `engine/memory/policy.py` | |
| Save documents / turn search | `engine/session_store.py` | SQLite owner for saves |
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
| Provider adapters (canonical) | `engine/providers/` | `anthropic`, `gemini`, `openai`, `openai_compat`, `groq`, `local` |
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
| Pacing / lint / quality / checks | `engine/narration_panels/pacing.py`, `prose_lint.py`, `quality.py`, `checks.py` | Canonical |
| Same-turn regen beat | `engine/narration_panels/regen_variety.py` | Experiment: alternate beat after repeated regens; hotter temperature and a new seed |
| **SHIM** pacing / lint / quality / checks | `engine/narration_pacing.py`, etc. | Kept import paths |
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
| Prefs | `api/routers/session_prefs.py` | |
| Live session dict | `api/state.py` → `GAME_SESSION` | Process-global |

Flow: **HTTP router → `play_runtime` / session helpers → `TurnPipeline` / stores**.

---

## Extensions + SillyTavern compatibility

| Concern | Path | Notes |
|--------|------|--------|
| Five-hook Python host | `engine/extensions/host.py` | `Contribution`, `on_turn`, `commands`, `notebook`, `quiet`, `in_chat` depth |
| Built-in summary extension | `engine/extensions/summary.py` | Gated by `systems.extension_summary` |
| Static gap scanner | `engine/extensions/st_gap.py` | Reads `frontend/public/et-st/surface.json` + `FACADE_EXPORTS` |
| Extension HTTP + registry | `api/routers/st_ext.py` | Multi-extension registry, `st_extra`, read-only World Info, compat endpoints |
| Surface generator | `scripts/gen_st_surface.py` | Generates `/script.js`, `/lib.js`, `/scripts/**`, and `surface.json` (names only) |
| Corpus harness | `scripts/st_ext_corpus.py`, `scripts/st_ext_corpus_runner.mjs` | Evaluates load/init/play-effect across real extensions |
| Browser runtime backing | `frontend/public/et-st/impl.js` | Real DOM `$`, event bus, `runGenerationInterceptors`, STscript runner |
| Folder discovery | `engine/extensions/st_discover.py` | From an ST install or `data/<user>`, lists third-party extensions without running them |
| Loader UI + auto-boot | `frontend/src/home/StExtensionTry.jsx` | Parked behind `ST_EXTENSION_HOST_ENABLED` in `frontend/src/utils/stExtensionHost.js` (false). When flipped on: scan lists extensions; Import or Load registers and starts them; settings panels stay in `#et-st-extension-mount` on Settings → Extensions. |
| Hosted ST page contract | `frontend/public/et-st/impl.js`, `frontend/public/lib/` | Host-as-is for any extension, not a curated list. `ensureStDom()` materializes SillyTavern ids from `surface.json` so a missing node is a hidden element instead of `null`. `t` / `translate` return the source string. Secret reads are empty (extensions do not receive API keys). Real `Popup`, jQuery, `/lib/*` as JS/CSS, drawers, `#movingDivs`, `.mes_buttons`. Python `engine/extensions/host.py` is the turn-hook path. Ledger writes stay refused. |

### ST extension host acceptance set (settings / chrome)

Scored from a temp clone of the [X00LA gist](https://gist.github.com/X00LA/ea409ec5541e56cf3c4166845fcb226b) slice — never vendored. First host cut is settings/chrome, not authoring studios.

| Extension | Repo | Host role | Remaining static misses after this cut |
|-----------|------|-----------|----------------------------------------|
| Dialogue Colorizer | `XanadusWorks/SillyTavern-Dialogue-Colorizer` | Settings + message chrome | none (was `EventEmitter`, `user_avatar`) |
| Input History | `LenAnderson/SillyTavern-InputHistory` | Input chrome (`#send_textarea`) | none (was `delay`) |
| Message Actions | `LenAnderson/SillyTavern-MessageActions` | `.mes_buttons` + settings | `quickReplyApi`, `QuickReplySet` (QR is not this cut) |
| MoreFlexibleContinues | `LenAnderson/SillyTavern-MoreFlexibleContinues` | Continue chrome | none (was `Generate`, `messageFormatting`, `saveChatConditional`, `delay`) |
| Message Summarize | `qvink/SillyTavern-MessageSummarize` | Settings + interceptor / `setExtensionPrompt` | `i18n` (`t`, `translate`), `formatInstructModePrompt`, regex engine, `itemizedPrompts` — instruct / regex / itemize stay out of product |

Parked until a later Popup + `/lib` studio cut: Character Creator (now *starts* — `/lib/dialog-polyfill.esm.js` is JS, not the SPA HTML fallback), FileExplorer, LandingPage, AnotherCharManager, `*Plugin` / Extras / Live2D / MCP.

World-info **writes** stay a ledger miss. The product UI for this host is parked (`ST_EXTENSION_HOST_ENABLED = false`): no Settings → Extensions tab, no Import → extension, no folder-scan load, no auto-boot. Code and APIs stay. When the flag is on, Settings → Extensions is the settings home; Play chrome stays ElephantTavern; extensions inject into the ST IDs we already keep (`#sheld`, `#chat`, `#form_sheld`, `#qr--bar`, `#extensions_settings`, `#movingDivs`).

Corpus after this host cut (`python scripts/st_ext_corpus.py --limit 25`): load/init/play-effect all 100%. Top static misses are `secrets.js`, `i18n.js`, `openai.js`, `react` — **not** `Popup`. `callGenericPopup` / `Popup` resolve on the facade.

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
| Legacy surface audit | `scripts/audit_legacy_surface.py` | |
| Live probes / dumps | `scripts/live_*.py`, `dump_*.py` | |

See [`tests/README.md`](../../tests/README.md).

---

## Phase 2 status (2026-10-09)

Four clusters moved **behind root SHIMs** (kept import paths unchanged):

| Cluster | Canonical package | Kept root shims |
|---------|-------------------|-----------------|
| Providers | `engine/providers/` | `engine/engine_*.py` |
| Narration helpers | `engine/narration_panels/{pacing,prose_lint,quality,checks}.py` | `engine/narration_*.py` |
| Library CRUD | `engine/library/` | `engine/library_*.py` (`library_import` → `bulk_import`) |
| Import surface | `engine/importing/` | `chat_import`, `chat_archives`, `card_*`, `ingest`, `st_folder_import` |

**Still deferred:** `llm_router/__init__.py` internals, `session_store.py`,
frontend megamodules (`PlayChatChrome`, `useChatState`, etc.).
