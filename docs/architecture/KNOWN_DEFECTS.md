# Verified Defect Register

D1–D12 were inspected in source on 2026-08-15. The **remediation table** is the
status. The old narrative bodies are gone; do not reconstruct them as live bugs.

The 2026-08-16 audit covered layers D1–D12 never reached.
That audit's remediation shipped the same day: world-scoped entity identity,
session-scoped `vitals.*`, coerce-at-write, a block-aware user-message hard cap, and
related persistence/hygiene work. The 248 TEXT `session_id` rows were **not** migrated;
local play data was wiped except authored `worlds/ashfall_crossing/`.

## Remediation status — 2026-08-15 (D1–D12) / 2026-08-16 (A1–A16)

| Defect | State | Where the fix lives |
| --- | --- | --- |
| D1 checkpoint before analyst commit | Fixed | `api/play_runtime.py` — `write_turn_checkpoint`, deferred worker |
| D2 mechanics absent from ledger | Fixed by dense checkpoints | `engine/memory/replay.py` — retention bands |
| D3 string session IDs in scoped tables | Fixed (coerce-at-write; TEXT rows wiped, not migrated) | `engine/memory/identity.py` — `coerce_scoped_session_id` |
| D4 hard rules skipped on social turns | Accepted. Pre-narration referee stays off (`narrator_enforced`) | `engine/pipeline/dpr.py` `_should_skip_referee` |
| D5 referee fails open | Accepted. That referee call does not run | `engine/pipeline/dpr.py` `_should_skip_referee` |
| D6 streaming drops the JSON schema | Fixed (Anthropic/Ollama/OpenAI `ask_stream` forward schema) | `engine/engine_local.py`, `engine/engine_openai_compat.py`, `engine/engine_anthropic.py`, `engine/engine_openai.py` |
| D7 tier resolved from the primary | Fixed | `engine/llm_router/{capabilities,structured_output}.py` |
| D8 no concurrency guard | Accepted. One `GAME_SESSION`; mutating routes take `session_mutation` | `api/state.py`, `api/routers/play.py`, `api/routers/session.py` |
| D9 turn submission not idempotent | Fixed | `api/state.py` request recall, `frontend/src/hooks/useChatState.jsx` |
| D10 deletion reads a missing column | Fixed | `engine/session_store.py` |
| D11 prompt budget is not a cap | Fixed (block-aware user-message ceiling) | `engine/prompt_budget.py`, `engine/context/prompts/` |
| D12 analyst fast path does not gate | Fixed, opt-in | `engine/pipeline/dpr.py`, play-profile system toggle |

Regressions for the closed defects are in `tests/test_defect_regressions.py`,
`tests/test_prompt_hard_cap.py`, and the stage/profile test modules.

## Commit boundary (2026-08-17)

The propose/validate/apply thesis still holds.

**Closed this pass (simulation-truth commit boundary).**

- Deferred analyst identity is no longer session-id only. `launch_deferred_analyst`
  captures `analyst_generation`, `_regen_nonce`, `active_draft_index`, and
  `live_turn == turn_no`. The snapshot runs with `persist_changes=False`. SQLite
  (`persist_applied_ese_ops`, `push_state_to_db`, `create_entity` on the play
  path) waits until those tokens still match. Rewind-in-place, overlapping later
  turns, and discarded regen drafts must not merge.
- Roster merge copies inventory and `scene` in the same identity-checked commit.
- Narrator `[SYS_COMMAND]` / rogue slash may only fall back to `/damage` and
  `/heal`, and only when the analyst did not already apply that vitals class.
  `<scene_update>` must resolve through the location index when one exists.
- Occupancy `_encounter_last_location` is stamped on applied arrivals,
  `no_authored_occupants`, and `same_site` — not when combat DPR or
  cooldown blocked.
- Player technique energy/cooldown is snapshotted before charge and restored on a
  later hard-rule block. A refused NPC technique drops `beat`.
- Analyst `create_entity` minting at high confidence is gone. `spawn_entity`
  confirms occupancy-scheduled or player `/spawn` of an authored roster key.
  `status.condition` uses the same catalog gate as `condition_applied`. An empty
  item catalog drops invented `inventory.*` flags rather than keeping them.
- Garbage referee prose (`"Looks fine"`) is `UNVERIFIED_VERDICT`. A non-empty
  hard-rules block outranks `token_economy.skip_validation_llm`.
- `/init`, `/load`, `/session/rewind`, and `/session/branch` take
  `session_mutation` (HTTP 409 when a turn is in flight) and bump
  `analyst_generation`.

If a deferred analyst persists and the identity check then fails, `purge_session_memory_after_turn` deletes that turn's rows. Live context is not merged.

The narrator user-message cap in `hard_cap_prompt` cuts on block boundaries. The system prompt is a separate field and is not part of that ceiling.
