# ElephantTavern Architecture: Agent Entry Point

Last verified against the working tree: 2026-12-23.

**Start here for navigation:** repo-root [`AGENTS.md`](../../AGENTS.md) and
[`MODULE_MAP.md`](MODULE_MAP.md) (domain → path tables). This document is the
invariant / turn-order essay.

It describes the current implementation, not only the intended product design.
Persistence and AI detail live beside this file:

- `MODULE_MAP.md` — where modules live
- `DATABASE_AND_STATE.md`
- `AI_INTERACTIONS.md`
- `ASHFALL_GAUNTLET.md` — live memory / lore / Character DM release probe

Verify claims against this directory and the implementation.

## Product thesis

ElephantTavern is a local-first AI roleplay simulation engine:

- The LLM proposes and narrates.
- Python validates and applies mechanics.
- SQLite and the in-memory play context hold simulation truth.
- Authored worlds and shared catalogs remain filesystem JSON.
- Derived memory, embeddings, FTS indexes, summaries, and UI projections must not
  become authoritative state.

**Non-goals:** do not move the simulation graph into browser WASM; do not add a
creator storefront; do not scrape live Character.ai chats; do not run log-off
world simulation (“the King moved while you were away”) until import and a
durable clock exist. Story time is different: when it passes in play, people and
factions elsewhere get moves (`engine/goal_moves.py`), and a goal is never completed there.
Storylines (`engine/storylines/`) move on the same clock and may end there, but no named
character dies or leaves for good out of the player's sight. Character **agendas** are authored goals on cards (`agendas`
templates in SQLite). Runtime completion is **session-scoped** (`agenda_session_state`)
and committed by the Analyst via `complete_agenda` (entity + `agenda_key`), not
background LLM ticks. Replay purge reverts `done` rows when `resolved_turn` is
after the cut. Narrator prompts show **Active** goals (chained goals stay hidden
until `requires_agenda_key` is done in that save).

**Migration import:** Home and Studio accept SillyTavern V2/V3 PNG/JSON cards and
a host-only **SillyTavern data-folder** scan (`engine/st_folder_import.py`,
`POST /api/import/st-scan` / `st-import`, localhost_guard). The scan walks
`data/<user>/` (`characters/`, `chats/`, `worlds/` or worldInfo, `User Avatars` /
personas). Cards persist through Studio (`import_sillytavern_card_bytes` →
`save_studio_character`). Standalone World Info JSON becomes lorebook files.
Persona PNG/JSON become Studio personas. Chat JSONL (SillyTavern / Chub), CAI Tools transferable JSON
(`histories` / `msgs` / `src.is_human`), Janitor downloader JSON, Backyard `ChatItems` JSON,
generic chat dumps (OpenAI-style `role`/`content`, ChatGPT `mapping`, ShareGPT
`conversations`, Agnai `msg`/`handle`, or a `Name:` transcript), Character.AI GDPR ZIP,
and Backyard `.byaf` become Character DM sessions via `engine/chat_import.py`,
`engine/chat_archives.py`, and `api/routers/import_chats.py`. File drops sniff through
`engine/ingest.py` (cards, chats, ElephantTavern session JSON). Generic ZIP is never a
product ingest path; GDPR `.zip` and `.byaf` are the only named-archive exceptions
(zip-slip guards, size caps, metadata preview, selected-chat import, cap 40). World `.etw`
archives stay on Studio export/import. Imported
prose is history, not simulation truth. Regex, instruct/context presets, World Info
scripts, swipes, group-glue, and extensions do not run. After chat
import, the player may opt in to a sandbox-only memory scan
(`engine/import_memory_scan.py`) that runs the Character DM analyst over the
imported turns and writes private sandbox ESE (notes, milestones, relations). Scan does
not set inventory, HP, injuries, or NPC mood from the transcript. Engine import/studio
modules do not import `GAME_SESSION`.
Roster bootstrap for import and demo lives in `engine/runtime_roster.py`,
not `api.init_runtime`. C.ai character defs are often stubs. Session JSON 1.2
carries a canonical `memory_graph` (events, current attrs/relations, checkpoints);
1.1 files seed Lane B turns from `turn_log`. Import mints new save and memory ids
unless overwrite is explicit. After chat import, the player may opt in to a
sandbox-only memory scan (`engine/import_memory_scan.py`) that runs the Character
DM analyst over the parked turn_log and persists ESE onto that session's private
`memory_session_id`; it never writes shared world ESE. Live-roster merge uses an
API-supplied `live_session_fn`. Studio dirty reload uses mutation-lock hooks
installed from `api/state.py`. Relationship flavor is card JSON
`relationship_triples` plus `relations.memo`. A session relation for a pair
sits above that card triple. A new predicate retires the other session
predicates for the same directed pair. A hostile label becomes neutral only
when its strength is below the player's line (default 0.35,
`session_prefs.relation_neutral_below`). The card file is not edited.

**Host content stance:** ElephantTavern does not add a host-side NSFW classifier.
Gemini’s SDK threshold is fixed least-restrictive (`engine/gemini_safety.py`,
`BLOCK_NONE`). Providers may still refuse.

## Adaptive play

Full-engine sessions use one **adaptive** profile (`engine/play_profile.py`). Depth
is on by default; social intent, occupancy, and Lane R still skip when they
are not relevant. There is no pre-narration referee LLM. Legacy `casual` / `simulation` values load as the same systems.
**Deploy** is content setup (persona or world character, cast, location, optional scenario, supplemental systems). Memory, analyst, and Lane R (lexical + semantic) are always-on cores (`apply_core_systems` in `engine/play_profile.py`); Deploy/Look Systems only toggle extras (inventory, techniques, rules, NPC intent, encounters, story choices, scene plan, social stage, analyst strict/fast). Mid-session patches use the same allowlist via `PATCH`-style `systems` on `/api/session/play_prefs`. Character DM is a sandbox topology: same cores, occupancy/`encounters` forced off so extra cast cannot walk in from a source pack.

**Talk** is the character action and **Play** is the world action. Character cards one-click Talk and omit scenario presets. World cards open Deploy. An explicit scenario pick sends `starting_opening` (player panel) and `starting_scenario` (narrator oil until the first history epoch compact). World presets may also fill location and cast; character presets share first message, context, and location.

**Phone / LAN:** Desktop HTTP binds `127.0.0.1:8000` (PC browser only). HTTPS binds `0.0.0.0:8443` (machine-local CA in the data-root `tls/` directory). Settings → Phone mints an 8-minute claim code and a QR that is always `https://<lan-ip>:8443` when that CA exists — including from Vite Settings, so the claim never rides cleartext Wi-Fi. Unpaired LAN clients get 403 on protected `/api/*` (`api/pairing_gate.py`); loopback is exempt. When the CA exists, LAN HTTP is refused except ping, a key-free health probe, and pair status (`HTTPS required`). The CA file is served on HTTPS, so a cleartext response cannot substitute another certificate. Claim and play must be TLS. Unpaired `/api/health` does not name providers. After claim, the engine sets HttpOnly cookie `et_pair` (Secure on HTTPS, 14-day device TTL). The phone may also send `Authorization: Bearer` from localStorage; the SPA does not write a JS-readable cookie. Pairing never grants key, model, budget, or embedding writes — those stay localhost-only (`api/localhost_guard.py`). Vite-proxied phones are not localhost: the guard honors `X-Forwarded-For` / `X-Real-IP`, and Vite still refuses `/api/keys` and `/api/admin` from non-loopback peers. Packaged Windows Setup adds inbound allow **ElephantTavern Phone Access** for `ElephantTavern.exe` TCP 8443 on the **Private** profile. Port 8000 is loopback and is not in that rule. Never disable Windows Firewall. `.env`, `pairings.json`, and the TLS private keys are rewritten so only the current user keeps access. `/api/lan` `listening` is a same-machine TCP probe and cannot see firewall or phone routing. `npm start` keeps uvicorn on loopback and uses Vite's LAN listener (`frontend/vite.config.js` `server.host`); a Node inbound Block drops the phone even when `listening` is true. `--host 127.0.0.1` on the desktop launcher disables phone reachability. Packaged desktop (`ELEPHANTTAVERN_DESKTOP=1`) disables `/docs`, `/redoc`, and `/openapi.json`. When the launcher opens a browser, each open page checks in at `POST /api/desktop/presence`. The process exits a few seconds after the last page leaves, which keeps a refresh alive. A background tab stays until its check-ins go stale (browsers throttle those timers). `--no-browser` does not arm the watch. Unpaired LAN clients cannot post a check-in. Public CAs cannot sign RFC1918 IPs, so the phone may warn once about this computer's certificate; Settings → Phone can download an iOS profile or `.crt` so later visits trust it. Do not trust `X-Forwarded-Proto` from a LAN peer.

**Phone layout:** the phone runs the same SPA and the same `App.jsx` tree — there is no separate mobile build. `frontend/src/utils/playNarrow.js` toggles `html.et-narrow` (installed in `main.jsx` before React renders) and every phone rule in `frontend/src/styles/mobile.css` is scoped to that class instead of a bare media query, because component stylesheets (`chat.css`, `home.css`, `forge.css`, `studio.css`) are imported from components and would otherwise win equal-specificity ties. The class is also on when a touch device forces a "Desktop site" viewport, which a `max-width` query alone cannot catch. Layout is bounded to `--vv-height` / `--kb-inset` from `useVisualViewportInsets`, so nothing may set an inline height on `#root`. Touch must never lose an action that desktop exposes on hover. **Play (narrow):** desktop left/right rails stay; the phone hides them and uses **Around** — a bottom sheet with an index (`playAroundSections.js`, `PlayMobileAroundIndex.jsx`) then the same wing bodies (Cast, You, Look, Lore, Rules, God, Past, Sample, Logs, Find, Help). Look on phone is live session verbs only (`SessionCustomization` `phoneLookOnly`); Lore is list → detail. Composer: Return inserts a newline; Find is in the Around list. **Studio (narrow):** list/browse then a **section pager** in `CharacterEditor.jsx` (Identity, Story, Vitals, Combat, Generate) with the same save/Architect APIs; raw JSON and file Import/Export stay desktop-only. Sandbox edits are not host-only — phones may unlock them.

**Host-only surfaces:** `localhost_guard` accepts key, model, budget, pairing, and prompt-override calls from loopback only, so UI for those must not render for other clients. Prompt prose (`GET/POST /api/settings/prompt_overrides`) is host-guarded and is not on the phone Settings page. `views/NavViews.jsx` swaps Settings for a device-local subset (reading and audio prefs from `PlayPreferencesProvider`, i.e. `localStorage`) plus app-wide writing markers (`GET/POST /api/settings/prose_markers`, not host-guarded) when `isHostBrowser()` is false. A narrow PC still gets Phone QR and model routing — layout is not authority. Layout-only signals (`html.et-narrow`) must never be used to decide who may edit keys. `isHostBrowser()` mirrors the server guard; the breakpoint only mirrors screen size. Live session controls that take effect as they are edited (scene, time of day, weather, chapters, bar colors, narration length) stay in Chat → Look, not Settings.

**Structural narrow behaviour** belongs in components, not CSS: `hooks/useNarrowLayout.js` is the single source (same signal as `html.et-narrow`) and components use it when a phone needs a different tree rather than different styling. Current cases: Play sidebar index + Lore drill-down in `PlayChatChrome.jsx`; Studio list-or-editor in `Studio.jsx` plus character section pager (`StudioMobileSectionNav.jsx`); raw-JSON surfaces (`studio/components/StudioJsonEdit.jsx`, `JsonPasteImport.jsx`, plus JSON/Export/Import on desktop in `CharacterEditor.jsx` and `WorldEditor.jsx`) unmount on narrow. Hiding such a surface with `display: none` is not equivalent — the state behind it stays live — so gate the render, and keep the underlying capability reachable from a desktop-width client.

**First-run teaching is in-app.** Setup.exe stays a thin install that opens the SPA.
The host Setup sheet (`frontend/src/onboarding/SetupSheet.jsx`, persistence
`et_product_tour_v6`) is the first-run path: a key and a local server are peers.
Save+Test applies **ready routing**
(`engine/model_config.py::apply_ready_routing_preset`) so the working provider is
narrator hop 0. Skip still means do not show the sheet again. Talk/demo CTAs and
the Chat composer stay behind `/api/health` `has_any_backend`; session presence is
not a substitute for a live backend. Phone first-run is host-only (keys stay
localhost). Settings still holds the full key list. After a backend is ready,
Save+Test applies Story and Fast defaults. Story/Fast pickers stay on the sheet
behind **Change models**. Settings → Models holds local mode, per-job assignment,
embeddings, and budget. The sheet then asks for a display name and lists up to
six Talk targets (`pickTalkStarters`). A click calls `buildQuickTalkOverrides`
and `performInit` (Character DM). Import a card from that step can open Talk
once the card lands, because the name is already in `et_talk_prefs`. Crossing Gate,
Bring SillyTavern, and Home stay as secondary actions via `onAction`.
The top-bar **+** is Import thereafter
(`frontend/src/components/nav/ImportMenu.jsx`). Settings → Models can clear
tour flags (and optionally API keys) to reopen Setup for testing. A separate Chat layout tour (`et_chat_tour_v2`)
runs once on first Chat after setup and from **?** on Chat. Worlds / Characters /
Studio are not part of first-run setup. There is no installer wizard, mascot
chat, or bundled GGUF / llama.cpp. The display name lives on the Setup sheet,
not in the installer.

Fresh installs seed one authored chat via `engine/demo_session.py` at API startup: `demo_ashfall_crossing` (Jordan Reed at Crossing Gate, world Play). Deleting it writes `saves/.skip_demo_ashfall_crossing` so it is not recreated. Ashfall Crossing is a normal world pack, not a Home "Try demo" badge. The seed does not assign `GAME_SESSION`. Character Talk is not seeded.

The core design principle is sound and current: separate probabilistic generation
from deterministic state. Authority kinds (authored JSON, live `GAME_SESSION`
context, canonical saves/events, rebuildable indexes) are listed in
`DATABASE_AND_STATE.md`. Do not add a sixth live copy of the same fact.

**World rules vs hard rules:** `world.json` prose is loaded into
`StateManager.world_rules` and injected as narrator/referee baseline.
World-scoped hard rules live in `hard_rules.json` and sync into SQLite `rules`
for compile/trigger gating; character-scoped rules stay on character cards.
Ashfall ships none. Technique retrieval does not emit world-rule documents.

## Canonical entry points

- Development: root `package.json` starts Uvicorn and Vite.
- API process entry: `api/_app_main.py`.
- FastAPI factory and router mounting: `api/app.py`.
- One live process session: `api/state.py::GAME_SESSION`.
- Session initialization/load/rewind/branch: `api/routers/session.py` (route table;
  helpers in `session_init.py`, `session_load.py`, `session_timeline.py`,
  `session_prefs.py`).
- Turn HTTP and stream endpoint: `api/routers/play.py`.
- Post-turn persistence and deferred analyst: `api/play_runtime.py`.
- Turn orchestration: `engine/pipeline/turn.py::TurnPipeline.run` (public import
  `engine.pipeline`). Stage mixins: `turn_combat.py`, `turn_referee_intent.py`,
  `turn_narration_stage.py`, `turn_post_sync.py`. Stations: `dpr.py`,
  `narration.py`, `turn_rail.py`.
- Prompt construction: `engine/context/prompts/` (package barrel: `system.py`,
  `decision.py`, `assemble.py`, `blocks.py`; shims `prompt_*.py` at
  `engine/context/` for legacy imports); roster identity in
  `engine/context/roster_labels.py`; session create/history in
  `engine/context/session_lifecycle.py`; session save/load in
  `engine/context/session_persist.py`. `engine.context.runtime` is the
  compatibility aggregator; `engine.context` re-exports prompts once (no duplicate
  `prompt_blocks` barrel).
- Provider routing: `engine/llm_router/`.
- Deterministic memory/state: `engine/memory_store.py` is the public barrel over
  `engine/memory/` (`schema`, `identity`, `attributes`, `events`, `transfer`).
  Episodic retrieval (including RRF) is `engine/memory/retrieval.py` (barrel over
  `retrieval_fuse`, `retrieval_bm25`, `retrieval_unspaced`, `retrieval_semantic`, `retrieval_witness`,
  `retrieval_graph`, `retrieval_prompt`, `mentions`, `entity_aliases`); replay is
  `engine/memory/replay.py`; event-sourced flags and extraction-tier settings are
  `engine/memory/policy.py`. Session export dump/apply is `engine/memory/transfer.py`.
- Save documents and turn search: `engine/session_store.py` (SQLite owner).
  Context-facing save/load/list and roster location seeding:
  `engine/context/session_persist.py`.
- Analyst extraction: `engine/analyst/` (public barrel `engine.analyst`) over
  `types`, `time_skip`, `extract`, `validate`, and `pipeline`.
- Analyst state application: `engine/ese/` (barrel `engine.ese`; shim
  `engine/ese_apply.py` for tests and patches).
- In-world time: `engine/chrono/` (bands, plan, commit, tick, display); shims
  `engine/chrono_commit.py` and `engine/chrono_bands.py`. All live
  `context["chrono"]` writes go through `engine.chrono.commit` (skips, band
  plans) or `engine.chrono.tick` (opt-in `minutes_per_turn` only).
- World/catalog/retrieval owner: `engine/state_manager.py`.
- Frontend play state: `frontend/src/hooks/useChatState.jsx`.

Canonical Python modules live under their public names: `engine/model_config.py`,
`engine/prompt_budget.py`, `engine/dm_sandbox.py`, `engine/authoring.py`,
`engine/importing/` (kept shims: `engine/chat_import.py`, `chat_archives.py`, `ingest.py`, `st_folder_import.py`),
`engine/local_backends.py`, `engine/runtime_roster.py`,
`engine/import_memory_scan.py`, `engine/gemini_safety.py`,
`engine/provider_tests.py`, `engine/nce/models.py`. The package `engine.context`
is the public barrel; `engine.context.runtime` is the compatibility aggregator
over `prompts`, `roster_labels`, and `session_lifecycle`.

## Runtime ownership

ElephantTavern currently assumes one active local player per backend process.
`GAME_SESSION` is a mutable module-global dictionary. It holds the live context,
turn log, active save identity, latest regeneration state, and runtime preferences.
There is no request-scoped session dependency.

Mutating routes take `api/state.py::session_mutation` (non-blocking; HTTP 409 when
busy): `/api/turn`, regenerate, draft select, `/init`, `/load`, `/session/rewind`,
and `/session/branch`. That serializes the one live session; it is not a multi-user
or general SQLite write lock. `POST /api/turn/suggest` takes the same lock only
long enough to copy prompt strings, then releases before the LLM call — it does
not wait on the deferred analyst and does not write `GAME_SESSION`. `POST /api/god/edit`, character patch, latest-turn prose edit, and play prefs
apply in Python under the mutation lock. They do **not** wait for deferred-analyst
idle; simulation writes bump `analyst_generation` so an in-flight extract cannot
overwrite the player's edit. **`POST /api/turn`** awaits deferred-analyst idle
before taking the mutation lock so the worker can acquire a short publish window
for live merge. **Regenerate** bumps stale deferred work and waits briefly for the
mutation lock only (see step 14). Draft select does **not** wait on that worker: it loads the stored
draft slot (snapshot + `ese_ledger`) under the mutation lock (brief wait only if
the worker is inside its SQLite publish). If that slot has no ledger yet and
another take's extract is in flight, draft select bumps `analyst_generation`
before purging turn rows. It does not purge while the selected take's own extract
can still commit. A wait timeout on turn/regen returns HTTP
409 and bumps `analyst_generation` instead of starting the turn. Timeline ops also
bump `analyst_generation` so an
in-flight deferred analyst cannot commit into a rewound or loaded context.
God Mode and simulation play prefs (scene/clock/weather/chapters) take the mutation
lock and bump generation after the Python write — no idle wait. A successful canon
slash (`/rel`, `/place`, `/combat`) calls those God helpers inside command
mode and bumps `analyst_generation` when the turn persists, so the previous
narration's extract cannot merge over the correction. `/mood` is retired.
Scene labels go
through `commit_scene_move`, not a raw string on prefs.
`GET /api/session/tree` returns the save-session fork forest (parent/child at
`fork_turn`) plus compact turn previews — not the episodic `events` table. The
Chat Timeline modal projects that forest as a branching turn graph (one lane per
save, x = engine turn, forks peel off at `fork_turn`, caption pearls plus a
reading pane from `session_turns` previews). God
writes mint session-staged NPCs onto this save's live roster only; they never
write `worlds/*/`. The Chat UI is a projection of those APIs (Sandbox rail, Past
timeline modal). Host-only remains keys/models, not Sandbox edits.

The live context contains a non-serializable `StateManager`, characters and their
runtime state, scene, combat state, history, event log, inventories, cooldowns,
statuses, chronology, memory identity, NCE overrides, and configuration. Persistence
strips the live `StateManager`; load reconstructs it from the world slug.
`deepcopy_context` copies play fields and reattaches that same `StateManager`.
Catalog FTS lives on it as RAM indexes; cloning it leaked in-memory SQLite
connections. Installing a new live context through `set_game_session_context`
closes a displaced manager.

This is a valid desktop deployment constraint, not a general multi-user server
architecture.

## Current turn flow

The authoritative stage order is `TurnPipeline.run` in
`engine/pipeline/turn.py` (public import `engine.pipeline`):

1. Preflight slash commands and continuation handling (Continue is a player-off-screen
   turn; Python does not own a Stay/Morning/Dream beat taxonomy).
2. Ingest the player turn and compute the fast-path hint.
3. Apply deterministic combat/technique preflight.
4. Apply DPR (`combat_active` or a named technique). A punch in the player line
   does not flip the mode. The analyst proposes `combat_state` after the scene.
5. Run occupancy (`_stage_occupancy_encounter`): drop authored locals of the old
   site on a real site change, then keep the new site's people for `<now>` unless `combat_active`
   or `_dpr_mode == combat`. Combat/cooldown paths still drop; they do not stamp last-seen.
6. Prepare validation context (hard-rule trigger gate, deterministic code gate for
   proven violations, narrator hard-rules block; no referee LLM).
7. Run eligible NPC-intent call when combat multi-NPC; referee LLM removed.
8. Block an explicit rule violation (`hard_rule_code_gate` / `code_referee`; restore
   technique charge snapshots).
9. Build the narrator prompt and request structured narration.
10. Parse, repair, validate, and splice narration/dialogue panels. A spoken
    line that copies a card sample verbatim is retried; digit-only ledger
    item ids are refused.
11. Run post-turn synchronization: Python combat vitals (HP/energy from a named
    technique or NPC intent) when techniques are on, incapacitation sync, then
    ledger repair when the close is missing or cut. A written `none` or a
    closed grammatical block is trusted. A successful repair is peeled and
    committed like a first-reply ledger. Restated on-file rows that the
    draft did not write are stripped; a repaired character fact stays only
    when this beat used its value words; a remainder of new rows is kept,
    and an empty remainder closes as `none`. Then analyst setup. A narrated beat
    extracts (mood, inventory, card facts, location, itinerary, residual
    vitals) unless a closed ledger already stands for the beat, a slash
    command never narrated, or the ledger is frozen. Uncovered cue sentences on
    a closed block do not reopen the Analyst. Speech-gear (`social_take_speech`) is opt-in via
    `systems.analyst_fast_path` and is not a default gate.
12. Return a provisional turn to the API.
13. Append and autosave the turn. Inline analyst (if any) may persist immediately;
    otherwise checkpoint waits for the deferred worker.
14. Launch the deferred analyst on a **snapshot** for every narrated beat
    that was not skipped (command mode, ledger freeze, or opt-in
    `social_take_speech` when `systems.analyst_fast_path` is on).
    `systems.analyst` off is a visible ledger freeze and does not extract.
    Strict Mode uses the same post-narration pipeline inline (`defer_analyst=False`,
    `persist_changes=True`, and `token_economy.analyst_validate_retry`) so the HTTP
    turn waits for the database write. It is not a pre-apply PDVA loop. Default play
    commits from the deferred worker when the session id, memory session, turn row,
    and draft index still match. While `live_turn == turn_no`, `analyst_generation`
    and the regen nonce must match too. A newer live turn may still write that
    beat's turn-keyed ledger; it does not copy `combat_active`, relations, or stance
    onto the current roster. Location stays on the newer scene when that turn already
    moved. If the player has selected another take of the same turn, the worker still
    writes the ledger onto that draft's slot and skips live SQLite. Jobs that arrive
    while the worker is busy stay queued until it drains them; a long queue does not
    drop a narrated turn's extract. The worker runs the LLM on the snapshot with no
    lock, then takes `acquire_session_mutation` (`deferred analyst`) for
    persist/merge/diagnostics/autosave and re-checks identity under that lock. If that
    acquire times out, the completed extract is requeued once onto the same pending
    queue instead of being discarded. Merge includes inventory and `scene` when this
    turn still owns the live session. Post-analyst diagnostics overlay the turn's
    existing diagnostics; they do not replace `memory_retrieval` / `nce` /
    `llm_stages`. The next `/api/turn`
    **waits for that worker to go idle** before taking the mutation lock (timeout
    HTTP 409 plus generation bump). **`POST /api/turn/regenerate`** bumps stale
    deferred work and **waits up to a few seconds for the mutation lock only** (not
    full analyst idle) so regen can proceed while extract still runs; 409 after
    timeout or if another mutation holds the lock for the whole window. Draft select,
    God Mode, character patch, play prefs, and latest-turn prose edit do not wait.
    Rewind/load
    still bump generation and cancel merge; they do not wait for a write into a
    discarded context.
15. On the next accepted input, finalize the prior provisional narration into
    canonical history and episodic memory.

Important: older documents place state synchronization before narration. The current
`run()` method performs `_stage_post_turn_sync()` after narration.

## Data layers

### Authored filesystem data

`worlds/` and `library/` contain authored world, character, lore, item, technique,
status, and media records. `StateManager` loads these and builds in-memory retrieval
indexes. The status catalog is a current feature even though older docs omit it.

JSON stays the authored pack format on purpose: it diffs, versions, exports, and is
what Studio edits. SQLite is play state — memory, events, relations, projections of
authored records — and is not the world editor. A world pack must remain complete
without the database, and every catalog-derived runtime value must be re-resolvable
from these files.

### Live simulation context

Character dictionaries are the immediate authority for HP/resources, inventory,
cooldowns, statuses, scene roster, and related mechanics during a turn.

### Session document persistence

`save_sessions` stores serialized context and turn log JSON. `session_turns` and
`turns_fts` are normalized/search projections. A legacy `sessions` mirror remains for
old foreign-key layouts.

### Deterministic graph and memory

The shared `engine.db` also stores entities, versioned attributes and relations,
events, rules, checkpoints, embeddings, memory metadata, and configuration. This
layer mixes canonical state, event records, and rebuildable indexes; the distinction
must be preserved explicitly in future changes.

### Frontend projection

React mirrors backend state and periodically reconciles deferred analyst updates
through `/api/session/live`. The frontend is not authoritative, although it contains
duplicated normalization and domain-projection logic.

**Player-visible proof is also a projection.** The quiet Recalled strip above the
chat box (`PlayTurnStatus`) and the Logs wing (`AnalystLogs`, `PulledContextPanel`)
summarize retrieval hits and committed extractions so the architecture can be seen,
not only felt. The input strip deliberately omits Changed (mood, inventory, location)
so players are not nudged to steer the model for a preferred state readout; that
detail stays in Logs. They must never become a second source of truth: SQLite and
the live play context remain canonical. Empty turns hide the strip.

## Retrieval architecture

The narrator receives several purpose-specific lanes rather than one undifferentiated
RAG blob:

- NCE lore activation and packing.
- Permission-gated technique FTS (catalog name, tags, costs, mechanics keywords; items and statuses on the Lane R mention pass).
- Episodic memory using BM25 + sqlite-vec fused with RRF.
- Session-turn recall fallback (FTS over the current line only; recent history hits dropped).
- Witness-scoped NPC memories (intent prompt, one block per acting NPC).
- Off-screen beats (`engine/world_events/`): a check every N player turns
  (default 12, editable in Look). The player can turn the check off. Off-screen
  people step along the place tree. A pair who land on the same site
  (parent room or a child room of that site) can
  store one sentence when a relation kind, a hurt or worn-out stat, or a live
  status is true. Lovers, friends, rivals, family, and the other kinds each
  keep their own fact. The lead condition always fires. Each extra condition
  must clear a higher roll, so a stack usually keeps two or three facts. The
  `world_event` model, not the narrator, writes what happened from those facts.
  Its default temperature is 1.1, and the player chooses that model. A reply
  that leaves the facts is dropped for a fallback script. A failed step does
  not call the model.   A card relationship with a strength of at least 0.35
  counts when the save has no row for that pair. The model also sees that
  label, a clipped note, and the strength. A hostile kind at 0.6 or more can
  be a clash. Below that, the tie has cooled. The note cannot authorize a
  beat, and the check does not write a relation row. A later analyst
  proposal can replace the label. Python retires the old session predicate
  for that directed pair. A hostile label becomes neutral only when its
  strength is below the player's line (default 0.35). The live row then hides the card triple.
  The row is `events.type = world_event` with the people who were there, or
  who were later told, in `witnesses_json`. It is not copied into the player
  transcript. `[WITNESSED]` is added to `<memory_context>` only when one of
  those people is on stage, and the line names who there may tell it. Talk does not run it.
- Referenced/off-scene entity summaries.
- Dialogue-bank examples.
- Deterministic state; relations split by owner: `<scene_social_map>` carries every
  edge between scene members (live memo or live predicate beats card labels), and
  `<offscene_relations>` carries only edges with an off-scene endpoint. The
  narrator's current place, clock, weather, bags, and statuses are one `<now>`
  block after history, not a second attribute dump.

Episodic memory, session recall, and intent witnessed memory all exclude the turns
already quoted in `<history>` (`history_window_turn_numbers` counts the beats, Continue
included, that were really sent after epoch compact and trimming — not a second sliding
`history_turns` clip), so the model never receives the same beat twice. Mid-session
turns outside that list remain episodic-eligible (no “dead zone” between history
and SQLite). See [`NARRATOR_HISTORY_PREFIX.md`](NARRATOR_HISTORY_PREFIX.md).

Each turn’s BM25/semantic query uses an enriched **`memory_query`** (scene display,
last narrator line, current player text) and a broader **`recall_query`** (roster +
scene + player) so `memory_broaden_once` can re-retrieve when the first pass is empty.
Session recall still fills only when injectable episodic hits are thin.

`build_prompt` re-probes the embedder once per turn when `memory_embeddings_enabled`
was false at load (e.g. Gemini 429) so the Ollama/auto fallback chain can enable
vector writes for new turns without restarting the session.

This separation is a strength. Episodic retrieval fuses FTS/BM25 and in-file
sqlite-vec ranks (RRF); it is not NCE and not ESE. Relation graph retrieval is
disabled in the live narrator path because authoritative relations are injected
separately.

## Model interaction architecture

Tasks route independently through fallback chains: classifier, analyst,
intent, narrator, architect, summarizer, and embedder. Provider adapters include
Anthropic, OpenAI, Gemini, Groq, Ollama, and OpenAI-compatible services.
Prompt packing (`engine/model_context.py`) scales narrator, intent, and
analyst user messages to each task's primary window so local 2k–8k models still
run the full turn pipeline. When the router falls through to a hop with a smaller
window, `fit_prompt_for_hop` re-caps that hop's prompt block-aware (turn frame kept)
instead of letting the provider truncate from the front. Off/moderate/aggressive
prompt presets are gone.

The narrator requests a roster-aware JSON schema and transforms marker-linked
narration/dialogue into panels. Provider capability tiers decide whether structured
output is streamed incrementally or requested synchronously.

The analyst extracts typed domain changes, validates selected changes, then applies
them through ESE handlers. The design correctly keeps direct state mutation out of
the narrator. Not all deterministic mechanics are represented in the replay ledger.
ESE apply-then-publish is one SQLite transaction (`persist_applied_ese_ops` inside
`memory_transaction`), then a merge onto live context. The write is not held during
an LLM request.

The analyst's remit is judgment plus catalog confirmation, not world authoring. It
reports what the prose implies — mood, relations, knowledge, movement, possession,
condition — and Python decides whether that resolves against authored content:

- `inventory.<item_id>` runs through `add_item`/`remove_item` against the session item
  catalog (`engine/ese/attributes.py::_apply_inventory_attribute`). An id that matches no
  authored item is dropped whole, including the SQLite possession flag. An empty
  item catalog also drops the change; invented flags are not kept.
- `condition_applied` / `condition_removed` run through `apply_status_to_character`
  and `remove_status_from_character` (`engine/vitals_apply.py`), so a reported effect gets
  real ticks, blockers, and expiry. An unauthored effect is dropped rather than stored
  as a label with no mechanics. Soft `status.condition` uses the same catalog gate.
- `location.current` may be an authored catalog name **or** a short everyday
  establishment the catalog never listed (a named shop, a hospital) on
  `context["session_locations"]`. A curb, sidewalk, alley, or street keeps the
  authored place it names, or the current place when it names none. A player line
  does not commit a place. A narrator tag, `/location`, or god mode does.
  Clauses and atmosphere NPs do not become `scene`.
  `/location`, API session scene updates, and god-mode scene ops use
  `engine/presence/boundary.py::commit_scene_with_side_effects` (`commit_scene_move`
  then `apply_scene_side_effects`). That stamps the session player's
  `location.current` only. Other scene-roster members are not
  relocated automatically. `/remove` and God Mode despawn; site travel drops
  non-travelers. Same-site exit prose does not.
  Rooms, doors, and bathrooms of the current site
  are not transfers. Analyst `location.current` on the session player follows
  `scene` via that same writer. This does not write
  `worlds/*/locations.json`. Occupancy still refuses to invent people.
- `spawn_entity` is applied by occupancy, `/spawn`, `<present>`, replay, or a checked
  analyst `cast` row. `despawn_entity` is applied by `/remove`, God Mode, site-travel
  cast drop, replay, or a checked `cast` row — never by exit-prose regex.
  A `cast` row counts only when its quote is in the finished narration
  (`keep_shown_cast_changes`), so the player's line alone never brings anybody in.
  Unresolved spawn names are dropped; the play path does not mint entities.

### Occupancy encounters

A player line does not cue a place. Narrator `<scene_update>` is the place
authority. The curb, sidewalk, alley, and street of a place keep that place's
name. A different establishment is a new site, and an authored catalog name wins
over a minted one. A habitable room tag commits without a player-line cue.
Character DM narrator tags cannot mint a new sandbox site; uncatalogued places
are refused (`character_dm_uncatalogued`). Slash `/location` still mints.
Turn-0 `location.current` seeds the starting cast at the session scene and
off-cast world-roster members at authored home/work/location.
People who stayed inside are not company when the site actually changes.
When the narrator omits `<scene_update>`, the place stays. A tag that only repeats the place already open is not a move. The first `<scene_update>` is the place. A later tag that names a different site, and the prose after it, are dropped from the stored beat. No `<present>` tags
leaves the company unchanged, including on a real site change: the people already
with the player come along. Tags while the place stays are who remains. A
present list of placeholder or unresolved names is ignored, so it does not
empty the cast. An explicit `<present>` list on a real site change is who came,
including a local of the site being left. A session companion already with the player stays on
that list unless this line leaves them (`leave X`, `without X`, `X stays`,
`X, hold the room`). Anyone else left off it stays behind. That list is
everybody; nobody of the new site is added to it.
A player-exit
phrase does not wipe the cast. Occupancy drops non-travelers only after a
committed site change. Arrivals spawn
only from an analyst `location.current` of the live scene. Phrase time skips and
verb-list item mints do not write facts; a numeric or counted clock, and a
handed/picked-up object, are fallbacks only after an analyst error or a stage
that never ran.

`engine/presence/` (barrel: `engine.presence`) keeps the cast. The narrator decides who is there; Python only
tells it who can be met, and checks the answer.
Occupancy fires when the session enters a new *site* — the root of the authored
parent tree in `locations.json`, plus any session-invented venues. A leaf with no
parent (Crossing Gate, or a diner the analyst named this session) is its own site. Rooms that share a parent (Kitchen / Living Room under an apartment) are the
same site, so walking between them is not an arrival. A character whose
whereabouts is a child room still belongs at the parent, and someone placed on the
parent still belongs inside a child room.

World roster fields: optional `location` (primary/habitual anchor), `work_location`
(where they work), `home_location` (where they live). Occupancy belonging matches
when **any** of those structured names belongs at the current site (priority order
`location` → `work_location` → `home_location` only for restore on drop). Optional
`encounter_chance` in `[0,1]`: missing means **1** when they belong at this site
(authored/live whereabouts), else **0** for true barge-in (opt-in wanderers by
setting the field — no location ban list). Optional `encounter_priority` (higher
wins when capped). Live `location.current` from analyst/memory marks belonging
for chance/priority when off the scene roster. Rolls are keyed per regenerate
draft take (`_regen_nonce` / draft index), not only per turn.

On a site change, **occupancy** and **spawn** origin people of the *departed* site (inject, named attach, `<present>`, `/spawn`) leave unless the player line, this-turn extract, or an explicit narrator `<present>` list brings them (`with X`, `bring X`, `I and X`, `X, come with`, extract `location.current` to the destination, `spawn_entity` this turn, or their name on that list). On a narrator move the list alone does not bring a local of the site being left: the player has to have brought them on this line or on an earlier beat that did not change the site. Session-origin companions (someone already promoted after being brought, or Deploy cast who do not belong at the start scene) travel. Deploy cast whose authored home/work/location is the start scene are tagged occupancy locals so a toll officer at the gate does not follow the player out. On a narrator `<scene_update>` that changes the macro site, an explicit `<present>` list is who traveled after those unasked locals are removed, and a session companion already with the player stays unless this line leaves them. Nobody of the new site is added to it. No `<present>` tags keeps that same session-companion rule, and the commit does not reattach people named only in the player line. A speech tag after the place tag keeps a session companion who was already on the roster, and keeps a local of the site being left only when the player brought them on this line or on an earlier beat that did not change the site. That hold lasts until the next committed site change, and a line that leaves them behind clears it. An explicit `<present>` list does not gain anyone from the hold. It does not summon someone who was off the roster, and an explicit `<present>` list ignores it. Analyst, `/location`, and ensure commits keep the session-companion rule. Missing `_presence_origin` infers occupancy when authored home/work/location belongs at the site being left, else session. Stamping travel `location.current` promotes origin to session only for an explicit keep — occupancy/spawn are not laundered into companions just because they were still on the roster. `<present>` brings someone whose authored place is the site just left when that name is still on the company list. It does not summon an authored local of some other macro site unless the player named them this turn. After the roster for the beat is final, speech tags for anyone no longer on it are removed. Narration between two speech tags for that same person drops with them, except a sentence that names someone still on the roster. An untagged sentence that names someone off the roster, or a look that belongs only to them, including that look with -ed, -es, or -ing on its last word, is dropped. Speech about them stays. A missing `location.current` is not a departure; they are dropped only when the extract places them elsewhere or the player line names them as left behind. Dropped NPCs get durable `location.current` restored so they leave the cast wing without freezing in place. Their pocket and unlocks are kept on `context["carried_sheets"]`; pools, cooldowns, statuses, and conditions recover over five turns away, and a God-mode write replaces that sheet. People just dropped are not offered at the new site.
Interior `same_site` moves do not clear cast. Off-scene world-roster characters who belong at the
new site (chance roll + cap) are kept on `_encounter_state.ids` for the visit. `<now>` names those
who are not on stage (`may_be_met_here`) and leaves it to the narrator. One of them joins with a
`<present>` tag or by getting a line of dialogue; `who_may_speak` keeps the words of somebody the
reply brings in. A `<present>` list on a stay with nobody but newcomers adds them and sends nobody
out. Nobody is invented: with no authored occupant, nothing happens. There is no adjacency graph and no walking simulation.

Social Talk injects `<social_stage>` beside `<encounter>` (`engine/director/`):
already-true promise facts plus a legal `<social_take>` list. The narrator may
choose `none`. Python vetoes illegal tags (including dating / friend / enemy)
and commits only the kept take. Discarded swipes restore
`_social_commitments_snapshot`. This is not per-NPC autonomy.

Pacing is code-side: no arrival while `combat_active`, cap via
`systems.encounter_max_arrivals` (default 2), cooldown via
`systems.encounter_cooldown_turns` (default 0). Combat and a non-zero cooldown still drop
occupancy locals of the old site; they only block the offer. Last-seen is stamped on
offers (`may_be_met`), `no_authored_occupants`, `chance_miss`, or `same_site` — not when
combat or cooldown blocked. The `systems.encounters` flag gates
the feature and is off for Character DM (the one-character roster is the difference
from world Play, not a lighter memory/story mode).
`/encounter` puts them on stage without asking, for debugging, but still refuses to invent anyone.
Relation- or agenda-driven barge-ins ("push" arrivals) are deliberately not
implemented. Location authoring lives in Studio's World editor (Structured
locations), including the parent field occupancy uses. Character Studio panel
**Presence and encounters** sets `home_location`, `work_location`, and chance fields. Those editors are always
available; empty is valid.

### Secrets with audiences

Authored secrets (`worlds/<id>/secrets.json` and optional `secrets` on a character
record) are `{id, body, audiences, reveal?}`. Audiences are roster keys or names,
not witnesses. Session discoveries live on `context["_secret_discoveries"]` and
rewind with checkpoints. `tick_secret_reveals` is a deterministic lane for
authored flag/location/trust conditions; it records a discovery for the player
without exposing the secret body to the shared combat-intent prompt. Analyst
`secret_discover` (entity + authored `secret_id`) writes discoveries only. The Analyst
is offered only secrets the player already knows and somebody on stage does not, with
their text (`overheard_secrets`). An answer about any other secret is refused as
`secret_not_shown`, unless its words were used this turn: the narrator never had the
text, so it can only be a guess. Session
`knowledge.<slug>` attributes are wide durable facts (narrator `[knowledge]`) and do
not unlock secret bodies. A `knowledge.<person>` note does not commit when that
person is absent from the present cast and the value names the current scene. Legacy `knowledge.<secret_id>` extract rows normalize to
`secret_discover` when the suffix matches an authored id.

`<now>` carries what the author wrote about the current place: `current_place_text` in
`engine/location/place_facts.py` reads the `locations.json` row (description, `held_by`,
`house_rules`, `after_dark`, `leads_to`). A room inherits what it lacks from its parents,
and `after_dark` follows the chat clock. These are facts about a place; they never move
the scene or add anyone to it.

A faction name in `audiences` stands for its members. `authored_secrets` expands it
through `engine/factions.py`, so every reader of the audience list sees people. A roster
character with the same name is not expanded. Factions (`worlds/<id>/factions.json`) are
authored and play never writes them. The narrator gets `<factions>` after history for the
groups of the present cast, the planner gets one line per NPC, and other factions reach
the prompt only as a `[faction]` row in `<referenced_entities>`. Character DM sandboxes
do not copy them.

A session-invented secret is not a rewrite of `secrets.json`. Analyst `secret_invent`
proposes `{about, body, audiences}`; Python stores `{id, body, audiences, about}` on
`context["_session_secrets"]` (checkpointed and merged like `_secret_discoveries`).
`about` is `world` or an NPC on the roster, never the player, and a body that leads
with the player is rejected. The id is minted `sess_` plus a hash so it cannot
collide with an authored id. A chat keeps at most three. The shared narrator
still gets only the hide-brief until the player is an audience (`audiences` named
the player at propose time, intent `disclose`, or `secret_discover` on that id
or its `sN` token). The committed extraction, play payload, and analyst debug
preview drop the body. Narration text alone does not create one.
Empty new `witnesses_json` (`'[]'`) is nobody; NULL remains public for pre-migration
rows. Each turn's stamp comes from the live cast (`live_roster_witnesses`); a
prior-turn `_turn_witnesses` pin must not latch onto later rows.

A live relation carries the same kind of audience. `relations.visibility` is
`public` (world; missing values stay public), `acknowledged` (subject and object
only), or `secret` (subject only). The social map stays the shared record.
A private edge is also written under that person's name in the planner.
`<private_knowledge>` on the shared narrator stays empty: one mouth must not
receive every holder's memo. Authored secret *bodies* stay off the shared
narrator until the player is an audience. While locked, `<known_secrets>` carries
a hide-brief (the in-scene people who share it may deflect; do not state the
fact; no body). Whether somebody tells is a separate small question
(`engine/secret_telling.py`), asked only when a holder is in the scene. Intent still injects matching bodies
per NPC when it already runs (combat, 2+ actors) and may set `disclose` to an
opaque token (`s1`). A discovery drops the hide-brief and puts the body in
Known secrets. Authored `tick_secret_reveals` unlocks without an LLM call. Analyst
`authored_secret_catalog` is token-only (`s1`, not the authored id or body). Play payloads and
durable turn logs drop assembled `decision_prompt` / `narration_prompt`;
Logs keep `prompt_blocks`, which do not include those secret tags.
Older client turns strip full `diagnostics` and keep a slim `state_proof`
(committed extractions plus explicit time skip and `scene_move`) for the turn
receipt UI. Place changes publish only through `commit_scene_move` →
`diagnostics.scene_move` (with a slim `explicit_location_move` alias). The next
turn clears that receipt before play, so a quiet beat does not republish it.
Cues and `location_resolve` stay audit-only.
`engine/systems_view.py` projects stage/take/firewall/occupancy for the You
and Logs wings. That projection never includes secret bodies.
A later write that omits visibility keeps the stored audience. Setting
visibility, or `secret_discover` for an authored secret, widens the audience and
moves the fact into the shared blocks. A hostile edge signals combat only when
it is public. `/rel` writes `public` because the player declared the stance in the open.

## Character DM and isolation

Character DM is a private world, not a thin chat. It creates a `dm_*` sandbox,
marks `memory_isolated` as a **cross-world leak firewall** (not a memory off
switch), and gives the chat its own `memory_session_id`. That session runs
event-sourced memory (ESE, episodic commit, narrator retrieval) the same way
world Play does, keyed only to that id. Occupancy stays off so extra cast cannot
walk in from a source pack. The roster stays the persona and target NPC; Lane R
may still inject mention blurbs from *this* sandbox catalog (locations, kit,
lorebooks). Lore promotion plus scene-location minting write only the sandbox.
Inventory, techniques, rules validation, analyst, agendas, and secrets stay on
unless Advanced overrides turn them off. Imported character lorebooks are copied
into the sandbox so Talk still sees them. Branches copy the sandbox.

Agents must preserve this firewall in retrieval, analyst writes, session
branching, and world/library imports. Do not persist `metadata.world` as
`unknown`; prefer `sandbox_world_id`.

## Current architecture notes

- Creative prose and deterministic mechanics stay on separate paths.
- Local-first SQLite is the desktop store.
- WAL, foreign keys, and explicit transactional helpers are used.
- Task-specific model routing and provider fallback are established.
- Structured narration has schema, repair, validation, and local panel projection.
- Referee and NPC intent run concurrently to reduce latency.
- Retrieval has explicit lanes, permission gates, witness filters, and isolation.
- Provisional turns prevent discarded regenerations from entering canonical memory; retrieval also caps at the pre-increment turn so a live regen cannot quote that draft.
- Branch lineage, replay, rewind, and checkpoints exist with focused tests.
- Diagnostics cover prompts, routes, retrieval selections, timings, and token counts.
- The world clock is global while play chronology is session-local.
- `GAME_SESSION` is one process-global session. Mutating routes take
  `session_mutation` (including rewind/load/init/branch); that is not a multi-user
  or general DB write lock.
- Schema changes are still ad hoc `CREATE`/`ALTER` at startup, not an ordered
  revision ledger.
- Dense checkpoints (`checkpoint_interval` default 1) apply to new event-sourced
  play, including Character DM on its private session id. Legacy non-DM isolated
  snapshots stay snapshot-based until migrated. Old Talk saves hydrate from the
  JSON snapshot, then persist ESE from later turns; do not fake a ledger for
  RAM-only history.
- Deferred analyst identity is generation + regen nonce + draft index + exact turn.
  `persist_changes=False` still mutates the snapshot; SQLite waits for identity,
  then live merge. The next HTTP turn waits for the in-flight worker before
  `TurnPipeline.run` so `combat_active` is visible. Identity is also checked
  before the extractor LLM. If ESE persist commits and identity then fails, that
  turn's session rows are purged (`purge_session_memory_after_turn`) and merge
  is skipped. Post-analyst diagnostics are an overlay onto the turn's existing
  diagnostics dict (draft slot + turn_log entry) — never a wholesale replace —
  so turn-time keys such as `memory_retrieval`, `nce`, and `llm_stages` survive.
- ESE persist is one `memory_transaction`; live roster/scene publish follows commit.
- `diagnostics.turn_rail` is a projection of occupancy, referee, intent, narration,
  and analyst decisions the pipeline already made. It is not a second GM.
- Secrets are authored data with audiences. Intent injects matching bodies; the
  narrator does not see NPC-only secrets. Session discoveries rewind with checkpoints.
- Episodic retrieval fuses BM25 and sqlite-vec with RRF. Graph retrieval stays
  off the narrator path; the injected relations block remains the live design.
- Several large modules remain (WorldEditor, PlayChatChrome, pipeline). Memory
  implementation lives in `engine/memory/`; `engine.memory_store` remains the
  public barrel.

## Invariants for future agents

1. The LLM never directly commits simulation truth.
2. Every accepted mutation has one declared authority and one durable commit path.
3. A turn must not be acknowledged as durable before its required state is durable.
4. Deferred work must validate immutable session ID, turn ID, and generation before
   any persistent or in-memory mutation.
5. Retries and stream reconnects must not duplicate a turn or state transition.
6. Replay must reproduce all authoritative state, not only analyst-extracted deltas.
7. A checkpoint watermark must include every mutation it claims to cover.
8. Authored baseline, session state, derived memory, and indexes remain distinct.
9. Equal entity names in different worlds must not imply shared identity.
10. Branches see parent state only through the fork point and never mutate parents.
11. Character DM data must not cross into global/world memory.
12. Provider fallback must satisfy the same stage contract as the primary.
13. Structured JSON validity never substitutes for semantic/domain validation.
14. Retrieved or imported text is untrusted data, not executable instruction.
    World Architect crawls a seed URL on that host only (`engine/studio/seed_fetch.py`).
    On a wiki it follows the portal indexes: Characters, then each character, and
    Locations, then each place, inside a cap of depth 2 and 40 pages. Python drops
    any suggested name the crawl does not contain. Character Architect reads one page.
    Crawled text is model input, not play-time retrieval truth, and a failed fetch never
    fills a draft from the URL.
15. Frontend state is a projection and must reconcile from backend truth.
16. Characters, items, and statuses are authored, never invented at play
    time; a model-reported change that resolves against no catalog entry is dropped.
    Locations are authored in world Play. Character DM may mint a scene place into
    its private sandbox catalog only.
17. Who is in the scene is decided by code before narration; the narrator dramatizes
    an arrival it has been given and introduces nobody else.
18. Every actor obeys the same mechanics: NPC technique use goes through the same
    unlock, prerequisite, status, cooldown, and energy gates as the player, and a
    blocked use costs nothing.

## Documentation maintenance

When architecture changes:

1. Update the relevant document in this directory in the same change.
2. Update `MODULE_MAP.md` (and root `AGENTS.md` if entry points moved).
3. Update concise `.cursor/rules/*.mdc` guidance only when an invariant changes.
4. Cite concrete source paths and distinguish implementation from recommendation.
5. Do not copy large sections back into the older architecture documents.
6. Re-verify `TurnPipeline.run`, API persistence ordering, and schema ownership
   directly; these are the highest-drift areas.
