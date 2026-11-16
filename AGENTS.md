# ElephantTavern — agent read-first

Short map for humans and coding agents. **Do not treat this file as the architecture essay.**

## Read order

1. This file (`AGENTS.md`) — where things live.
2. [`docs/architecture/MODULE_MAP.md`](docs/architecture/MODULE_MAP.md) — domain → path tables.
3. [`docs/architecture/AGENT_ARCHITECTURE.md`](docs/architecture/AGENT_ARCHITECTURE.md) — invariants, turn order, authority kinds.
4. Then only as needed:
   - [`DATABASE_AND_STATE.md`](docs/architecture/DATABASE_AND_STATE.md)
   - [`AI_INTERACTIONS.md`](docs/architecture/AI_INTERACTIONS.md)
   - [`KNOWN_DEFECTS.md`](docs/architecture/KNOWN_DEFECTS.md)

Cursor always-on pointers: [`.cursor/rules/project-architecture.mdc`](.cursor/rules/project-architecture.mdc).

## Canonical entry points

| Concern | Path |
|--------|------|
| API process | `api/_app_main.py` |
| FastAPI app / routers | `api/app.py` |
| Live session (process-global) | `api/state.py` → `GAME_SESSION` |
| Turn HTTP / stream | `api/routers/play.py` |
| Post-turn persist + deferred Analyst | `api/play_runtime.py` |
| Turn order (authoritative) | `engine/pipeline/turn.py` → `TurnPipeline.run` (import `engine.pipeline`) |
| Prompt assembly | `engine/context/prompts/` (`assemble.py`, `system.py`, `decision.py`, `blocks.py`) |
| Provider routing | `engine/llm_router/` |
| Memory / durable state barrel | `engine/memory_store.py` → `engine/memory/` |
| Analyst | `engine/analyst/` |
| ESE apply | `engine/ese/` (shim `engine/ese_apply.py`) |
| Frontend play state | `frontend/src/hooks/useChatState.jsx` |

## Hard invariants (do not violate)

- LLMs propose and narrate; **Python validates and applies** mechanics.
- Authored JSON = baseline; live context + SQLite = simulation truth; **UI is a projection**.
- Narration, retrieval, embeddings, summaries, and frontend state are **never** authoritative.
- One live process session (`GAME_SESSION`); not multi-user / concurrent-turn safe.
- Character DM sandbox isolation must be preserved.
- Imported / retrieved / model text is untrusted data.

## Product verbs → code

| Verb | Meaning | Start here |
|------|---------|------------|
| **Talk** | Character action (Character DM sandbox) | `engine/dm_sandbox.py`, Home → Talk |
| **Play** | World action | `api/routers/play.py` → `TurnPipeline` |
| **Deploy** | Content setup before Play | `frontend/src/home/DeploymentPanel.jsx`, `engine/play_profile.py` |
| **Studio** | Author worlds/characters | `api/routers/studio.py`, `frontend/src/studio/` |

## Do not treat as live design authority

- [`docs/whitepaper/`](docs/whitepaper/) — non-runtime notes (see its README).
- Root [`AUDIT_REPORT.md`](AUDIT_REPORT.md) — historical snapshot (2026-09-18).
- Stale path strings that say `engine/context/prompts.py` as a **file** — the live code is the **package** `engine/context/prompts/`.

## Quick “where is…?”

| Need | Go to |
|------|--------|
| Occupancy / cast arrive | `engine/presence/` |
| Places / travel / scene text | `engine/location/` |
| Combat turn math | `engine/pipeline/dpr.py`, `engine/combat/` |
| Incapacitation / combat flags | `engine/combat_state/` |
| Narration parse / panels | `engine/narration_panels/` |
| Narrator wire-format A/B | `scripts/narration_format_ab.py`, `docs/architecture/NARRATION_FORMAT_SCORECARD.md` |
| Narration pacing / lint | `engine/narration_panels/pacing.py` (shim: `engine/narration_pacing.py`) |
| History prefix / epoch compact | `engine/turn_history.py`, `docs/architecture/NARRATOR_HISTORY_PREFIX.md` |
| Providers | `engine/providers/` (shim: `engine/engine_*.py`) |
| Library CRUD | `engine/library/` (shim: `engine/library_*.py`) |
| Import / cards / chats | `engine/importing/` (shim: `engine/chat_import.py`, etc.) |
| Prompt YAML library | `engine/prompts/library.yaml` |
| Session HTTP split | `api/routers/session*.py` |
| Visual turn / state maps | `docs/media/*.svg` |

## Org hygiene

- Prefer maps and naming before moving files.
- Module docstring markers: `SHIM → <canonical>` (alias — do not add behavior), `PUBLIC BARREL → <package>` (stable import over a package), `COMPAT AGGREGATOR → <parts>` (multi-module compat surface). Edit the canonical module, not only the shim.
- Phase 2 clusters (providers, library, narration helpers, importing) are moved; root paths are **SHIMs** — see [`MODULE_MAP.md` § Phase 2 status](docs/architecture/MODULE_MAP.md#phase-2-status-2026-10-09).
- After structural changes: update `docs/architecture/` in the same change; run `pytest tests -m "not live"`.
- Legacy surface probe: `python scripts/audit_legacy_surface.py`.
