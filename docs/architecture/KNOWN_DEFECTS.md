# Verified Defect Register

D1–D12 were inspected in source on 2026-08-15. The **remediation table** below is the
current status. The twelve narrative bodies after the table are **historical**: they
describe the defects as they existed at inspection time, with pre-fix line citations.
Do not treat those bodies as live bugs.

The 2026-08-16 audit covered layers D1–D12 never reached.
That audit's accepted remediation shipped the same day: world-scoped entity identity,
session-scoped `vitals.*`, coerce-at-write, a block-aware user-message hard cap, and
related persistence/hygiene work. The 248 TEXT `session_id` rows were **not** migrated;
local play data was wiped except authored `worlds/ashfall_crossing/`. See the status
note on the audit register.

Severity reflects impact on simulation truth (the product's core promise), not
crash frequency. A defect that silently corrupts state ranks above one that throws.

Status legend (historical, for the 2026-08-15 inspection): **CONFIRMED** /
**PARTIAL**.

## Remediation status — 2026-08-15 (D1–D12) / 2026-08-16 (A1–A16)

| Defect | State | Where the fix lives |
| --- | --- | --- |
| D1 checkpoint before analyst commit | Fixed | `api/play_runtime.py` — `write_turn_checkpoint`, deferred worker |
| D2 mechanics absent from ledger | Fixed by dense checkpoints | `engine/memory/replay.py` — retention bands |
| D3 string session IDs in scoped tables | Fixed (coerce-at-write; TEXT rows wiped, not migrated) | `engine/memory/identity.py` — `coerce_scoped_session_id` |
| D4 hard rules skipped on social turns | Fixed; residual below | `engine/rule_compiler.py`, `engine/code_referee.py`, `engine/pipeline/dpr.py` |
| D5 referee fails open | Fixed; residual below | `engine/hard_rules.py`, `engine/pipeline/dpr.py` |
| D6 streaming drops the JSON schema | Fixed (Anthropic/Ollama/OpenAI `ask_stream` forward schema) | `engine/engine_local.py`, `engine/engine_openai_compat.py`, `engine/engine_anthropic.py`, `engine/engine_openai.py` |
| D7 tier resolved from the primary | Fixed | `engine/llm_router/{capabilities,structured_output}.py` |
| D8 no concurrency guard | Fixed; timeline routes take the same lock | `api/state.py` — `session_mutation`, `api/routers/play.py`, `api/routers/session.py` |
| D9 turn submission not idempotent | Fixed | `api/state.py` request recall, `frontend/src/hooks/useChatState.jsx` |
| D10 deletion reads a missing column | Fixed | `engine/session_store.py` |
| D11 prompt budget is not a cap | Fixed (block-aware user-message ceiling) | `engine/prompt_budget.py`, `engine/context/prompts.py` |
| D12 analyst fast path does not gate | Fixed, opt-in | `engine/pipeline/dpr.py`, play-profile system toggle |

Regressions for the closed defects are in `tests/test_defect_regressions.py`,
`tests/test_prompt_hard_cap.py`, and the stage/profile test modules.

## Residuals after the 2026-08-17 commit-boundary pass

The propose/validate/apply thesis still holds. These items were treated as closed
after the 2026-08-15/16 work and needed a second pass; some remain residual.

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
  `no_authored_occupants`, and `same_site` — not when combat, kinetic DPR, or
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

**Still residual.**

- **D4.** A compiled trigger miss (no vocabulary hit → empty block → social skip)
  remains. Uncatalogued named abilities still need the LLM referee when it runs.
- **D5.** Unknown parses are now unverified. Policy when unverified *and* no
  hard-rules block is still continue-and-record (`referee_unverified`), not a
  hard block.
- **D8.** The product is still one process-global `GAME_SESSION`. The lock is
  not a multi-user or general SQLite write lock.
- **A3.** The user-message hard cap is block-aware. The system prompt is still
  uncounted. `turn_frame_split` and a final `[:cap]` can still cut mid-tag.
- **A16.** `pull_state_from_db` stays deleted. The remaining deferred-identity
  hole (session-id only, rewind-in-place merge, regen draft races) is the
  generation/nonce/draft/turn check above, not a revival of pulling DB state
  over live context. Default play waits for the in-flight deferred analyst
  **before** taking the mutation lock; timeout is HTTP 409 plus a generation
  bump so the worker cannot merge into a turn that already proceeded.
  Drop-on-identity-fail remains the safety net for rewind and load. The worker
  publishes under a short mutation lock after the unlocked LLM call.
- **ESE.** Closed this pass: RAM apply on a copy, one `memory_transaction` for
  events/attrs/relations/vitals/combat-location mint/ledger, then publish.
  Residual: if SQLite commits and deferred identity then fails, live is not
  merged; rewind/purge cleans the orphaned rows (no auto-delete). Dense
  checkpoints still cover a crash after ESE and before autosave.
- **Routing (P2, not this pass).** Groq Llama-class hops stay `json_object`.
  HTTP 400 retries can still drop `json_schema`; the hop now records
  `schema_dropped` and `structured_output` (`json_schema` / `json_object` /
  `prompt_only`) on `diagnostics.llm_routes`, and the router tries the next hop
  when schema was dropped and a fallback remains. OpenAI-compat provider ids
  resolve as `json_object`, not silent `prompt_only`. Context packing uses the
  smallest window in the task fallback chain. OpenAI `ask_stream` is a real
  incremental stream that forwards `json_schema`.
  Play Analyst extractor/validator now send JSON Schema on the existing provider
  path (`engine/analyst_schema.py`). Schema-valid JSON is still a proposal;
  Python `parse_analyst_extraction` / `validate_extraction` / `apply_ese_ops`
  remain domain authority. Invalid extractor JSON is `status=error` /
  `reason=invalid_json` instead of a silent empty skip.
- **Provider sampling.** Anthropic never sends `top_p`. Some Gemini 3.x IDs
  (`gemini-3.6`, `gemini-3.5-flash-lite`) strip temperature and `top_p` to avoid
  `INVALID_ARGUMENT`. The Sampling wing notes this for the live narrator; the
  knobs are not faked at the API.
- **One live session.** `GAME_SESSION` remains a single process-global play
  context. Pairing and the session lock do not make the product multi-user.

Do not claim that spawn “confirms occupancy,” that ESE spans multiple SQLite
commits, or that Anthropic streams drop schema.

### How D2 and D4 were resolved

**D2 — dense checkpoints instead of full ledger coverage.** The two candidates were
recording every deterministic mechanic as a replay command, or making checkpoints the
authority at a tight interval. Full ledger coverage was rejected because it imposes a
permanent discipline burden: every current *and future* mutation site must remember to
emit a command, and forgetting fails silently. That is structurally the same defect as
D1. A checkpoint, by contrast, is an exact snapshot of `CHECKPOINT_STATE_KEYS` and is
correct by construction.

Checkpoints are now written every turn and thinned by age: every turn within the last 50,
every 10th back to 250, every 50th before that, always keeping the oldest as a replay
anchor. Rewind demand is recency-biased, so this buys exact rewind where it is used and
bounds storage at roughly 90 checkpoints per thousand turns. Old turns keep today's
checkpoint-plus-replay behaviour, so nothing regressed.

Note for future work: `event_log` is carried inside each checkpoint but is already capped
at 500 entries by the pipeline, so dense checkpointing does not make storage quadratic.
Removing it was considered and rejected as unnecessary risk.

**D4 — the model cost moved from turn time to authoring time.** The referee is asked
three questions and only one needs a model. Technique permission, requirements, cooldown,
and energy were already enforced deterministically by `_stage_combat_math`. The gap was
that those gates only run once an action matches a *known* technique, so an incapacitated
character taking a non-technique action bypassed everything; `engine/code_referee.py`
closes that and runs on every turn.

For natural-language rules, each rule is compiled once at authoring time into a trigger
vocabulary (`engine/rule_compiler.py`), stored on the `rules` row. At turn time a pure
Python check selects the rules whose vocabulary appears in the action, and only those
reach the referee. Social mode is no longer a rules exemption — a triggered rule outranks
it — but a social turn with no triggered rule still skips the referee, so no new call was
added to the common path. Average referee volume goes down, because today it runs on
every non-social turn where any rule exists at all.

The gate is fail-safe in both directions: an uncompiled rule always triggers the referee,
compilation falls back to the rule's own content words when no provider is reachable, and
editing a rule's text drops its stale triggers.

What this does *not* cover: a player naming an ability that exists in no catalog at all
("I cast Meteor Storm"). Distinguishing that from ordinary prose needs interpretation, so
it remains the LLM referee's job.

### How D11 and D12 were resolved

**D11 — final assembly owns the hard cap.** The waterfall remains useful for allocating
retrieval lanes, but it cannot prove the final user message fits because profiles, state,
relations, history, voice examples, and directives are appended later. `build_prompt`
now runs the complete assembled narrator **user** message through
`engine.prompt_budget.hard_cap_prompt` immediately before returning it. The configured
`prompt_total_max_chars` is the user-message ceiling, not system+user. The system prompt
is a separate request field and is not counted here.

When truncation is required the cap cuts on block/tag boundaries. It keeps
`<turn_frame>` intact and prefers `[2] DYNAMIC ENTITY STATE`, relations,
`<active_entities>`, and `<logic_constraints>` over `<history>`. Diagnostics report
the cap, original/final lengths, omitted characters, estimated tokens, and strategy under
`prompt_budget`.

**D12 — real, explicit fast-path gating.** The analyst still runs by default on
material turns. A `systems.analyst_fast_path` toggle defaults to `false` in every
play profile and existing save. When explicitly enabled, only a turn that passes
the existing short, action-free `_is_fast_path_eligible` heuristic skips the analyst
before extractor work. Independently, stable turns without a material-state signal
skip with reason `no_material_change` (reuse last committed attrs/mood). Same-site
venue restatements (booth/diner/bathroom/door while already at the burger joint) and eating
collocations ("took a bite") are not material. Strict state commit keeps the
analyst on. The master `systems.analyst` toggle remains authoritative.

The per-turn `_fast_path` context marker is also cleared on ineligible turns; previously a
trivial prior turn could leave stale eligibility visible to later retrieval logic.

---

## Historical defect narratives (2026-08-15)

The sections D1–D12 below are the original inspection write-ups. They stay for
provenance. Current behavior is the remediation table in this file.

## D1. Same-turn analyst state is lost on replay — CONFIRMED, critical

**What happens.** `persist_turn_from_data` writes the checkpoint *before* launching the
deferred analyst:

```378:389:api/play_runtime.py
        maybe_write_checkpoint(GAME_SESSION["context"])
    ...
    if deferred_payload:
        launch_deferred_analyst(
```

The analyst then logs its `ese_ledger` event for that same turn `T`. Replay fetches
ledger events with a strict `>` against the checkpoint turn:

```299:300:engine/memory/replay.py
                  AND turn_number > ?
                  AND turn_number <= ?
```

With `lo = checkpoint_turn = T`, the turn-`T` ledger is outside the window forever.

**Symptom.** Play looks correct. After reload or rewind, every analyst-derived change
from checkpoint turns (vitals deltas, relations, attributes, spawn/despawn, combat
flags) is silently missing.

**Preconditions.** Event-sourced session, `turn_count % interval == 0` (default 50,
shrinks to 20 after repeated loads), deferred analyst path (normal HTTP play).

**Root cause.** The durable watermark is a *turn number*, but writers for that turn are
still in flight. A turn number cannot express "all writers for T have committed."

**Fix direction.** Order the checkpoint after all writers for the turn, and make the
watermark an ordered event/commit sequence rather than a turn number.

**Proving test.** Play to a checkpoint turn, let the analyst finish, reload, and assert
full materialized state equality — not just HP.

---

## D2. Deterministic mechanics are absent from the replay ledger — CONFIRMED, critical

Replay reapplies only `type = 'ese_ledger'` events. These mutate live state and emit
**no** replayable event:

| Mechanic | Mutating site |
|---|---|
| Technique energy cost | `engine/pipeline/turn_combat.py` combat preflight |
| Cooldown set / decrement | pipeline preflight and end-of-turn tick |
| Status application | pipeline preflight, `/condition` |
| Status tick damage / expiry | `engine/status_mechanics.py::tick_character_statuses` |
| Per-character inventory | `engine/inventory.py::add_item` / `remove_item` |
| `global_inventory` | `/gadd`, `/guse` in `engine/chat.py` |
| Direct stat commands | `/damage`, `/heal`, `/stat` |
| World clock | `engine/memory_store.py::advance_world_time` |

**Symptom.** Reload/rewind to a turn between checkpoints restores checkpoint-era
energy, cooldowns, statuses, and inventory plus only the analyst deltas. Divergence
grows with distance from the last checkpoint — up to 50 turns by default.

**Root cause.** The system is described as event-sourced but is a hybrid: checkpoints
are the real state carrier, and the ledger covers only the analyst.

**Fix direction.** Either ledger every authoritative mutation as an ordered command, or
stop claiming replay reconstructs state and make checkpoints the sole authority at a
much tighter interval. The current middle position is the failure mode.

---

## D3. String session IDs written into integer-scoped tables — PARTIAL, high

`push_state_to_db` stores `session_id` verbatim, but session-scoped readers filter by
the CRC-derived integer from `normalize_memory_event_id`. Four call sites pass the
UUID string:

- `api/play_runtime.py` deferred mirror
- `api/routers/play.py` character patch
- `engine/pipeline/turn_referee_intent.py` and `engine/pipeline/turn_post_sync.py` (two sync sites)

ESE and replay paths correctly pass the integer.

**Why PARTIAL.** `vitals.*` and `status.*` are not session-scoped, so
`get_active_attributes` still reads them (no `session_id` filter). The breakage is
confined to session-scoped resolution — `resolve_entity_attributes_for_context` cannot
match rows whose `session_id` coerced to `0`, and those `0` rows compete globally
during supersession.

**Symptom.** Prompt-visible deterministic state can lag behind live state; cross-session
attribute interference is possible.

**Fix direction.** One typed identity boundary. Normalize at a single choke point so a
string cannot reach a scoped write.

---

## D4. Hard rules do not run on social turns — CONFIRMED, high

`_should_skip_referee` returns before the hard-rules check:

```251:252:engine/pipeline/dpr.py
    if dpr.get("mode") == "social":
        return True, "dpr_social_mode"
```

DPR classifies a turn as combat only on `combat_active` (analyst-set, lags one turn), a
named technique, or kinetic prose. Repo tests codify the breadth of "social":
`"I could punch you if this keeps up."` and `'"I will punch you," I say, not moving.'`
are both social.

**Symptom.** The majority of play — dialogue, movement, trade, promises, non-contact
threats — is never rule-validated. No deterministic fallback substitutes; `_stage_combat_math`
only gates named techniques.

**Fix direction.** Separate rule classes. Deterministic rules should be checked in Python
on every turn; LLM-interpreted hard rules should be gated by relevance, not by combat.

---

## D5. Referee fails open — PARTIAL, high

```123:125:engine/hard_rules.py
    t = (raw or "").strip()
    if not t:
        return "VALID", None
```

Unparseable output also returns as the verdict with no `rule_violation`. The pipeline
blocks only when `rule_violation` is populated.

**Why PARTIAL.** `INVALID_MECHANIC` and generic `INVALID` *are* surfaced to the narrator
as failure instructions. The fail-open cases are: empty output, garbage output, and
total provider failure — the router's `"[All providers failed for task 'referee']"`
string contains no `INVALID` substring, so an outage silently permits the action.

**Fix direction.** Distinguish "validated as allowed" from "could not validate." The
latter must fail closed when relevant hard rules exist.

---

## D6. Streaming drops the JSON schema on two providers — CONFIRMED, high

Anthropic and Ollama forward schema in their synchronous paths but not in `ask_stream`:
Anthropic's stream omits `tools`/`tool_choice`; Ollama's stream payload omits `format`.
Groq and Gemini do forward it.

Compounding this, `capabilities.py` classifies `ollama` as incremental-JSON capable, so
the router will choose the incremental branch for a provider that is receiving no
schema at all.

**Symptom.** Streamed narration on these providers relies purely on prompt compliance
plus local repair. Malformed panels and repair fallbacks increase.

---

## D7. Structured-output tier is resolved from the primary, not the provider reached — CONFIRMED, high

`structured_output.py` resolves the capability tier from `chain.assignments[0]` before
routing, while `ask_stream` may fall through to a different provider and only records
the actual route afterward.

Concrete breakages on the default narrator chain (`anthropic → openai → gemini → groq → ollama`):

- Anthropic primary marks the turn non-incremental, so a Groq/Gemini fallback that
  *could* stream JSON is downgraded to a synchronous call.
- A Groq-primary configuration marks the turn incremental, then falls back to Anthropic,
  which streams with no schema at all (see D6).

**Fix direction.** Resolve capability against the provider actually selected, or
negotiate capability inside the router rather than above it.

---

## D8. No concurrency guard on the live session — CONFIRMED, high

`api/state.py::GAME_SESSION` is a bare module-global dict. No lock, semaphore, or
request-scoped ownership exists anywhere in the API.

Corrupting interleavings: concurrent `/api/turn`; turn + load; turn + rewind; deferred
analyst completing after a different session was loaded.

The only guard is `roster_merge.py`, which skips a merge when `live_turn > turn_no`.
That does not cover loading an *older* save, equal turn numbers, or the deferred
worker's turn-log diagnostic patch, which has no session check at all.

**Fix direction.** Serialize mutating operations per session; give every turn an
immutable ID and generation that deferred work must match before touching anything.

---

## D9. Turn submission is not idempotent — CONFIRMED, medium-high

The frontend retries `/api/turn` non-streaming after a streaming exception, except
busy (409) and user Stop/abort:

```javascript
} catch (streamErr) {
    if (streamErr?.busy || isUserAbortError(streamErr)) throw streamErr;
    await runTurnRequest(false);
}
```

`TurnRequest` carries a `request_id` the server may replay, but a dropped stream
that failed *after* persist and *before* the id was remembered can still run a
second full turn — a second set of mechanics, a second narration.

---

## D10. Session deletion reads a column that does not exist — CONFIRMED, medium

```564:568:engine/session_store.py
                "SELECT meta_json FROM save_sessions WHERE session_id = ?",
```

The schema defines `metadata_json`. The resulting `OperationalError` is swallowed by a
bare `except`, leaving `sandbox_world_id = ""`, so `delete_dm_sandbox` never runs.

**Symptom.** Deleting a Character DM session removes the save but orphans its
`worlds/dm_*` directory on disk, permanently.

This is the cheapest fix in the register and a good canary: a one-word typo survived
because the failure path was silent.

---

## D11. The prompt budget is not a cap — PARTIAL, medium

The waterfall measures only scene, user input, NPC decisions, and capped history, then
allocates retrieval-lane budgets. The assembled prompt then appends character profiles,
deterministic state, relations, referenced entities, voice references, and directives
with no final clamp.

Oversized requests are not truncated; they surface as provider errors or 429s and fall
through the chain.

---

## D12. The analyst fast path does not gate the analyst — CONFIRMED, medium

`execute_analyst_pipeline` calls `run_extractor` unconditionally. `_fast_path` is
consumed only by referenced-entity semantic retrieval and by synthetic `classifier`
diagnostics that report `"skipped": true` without an LLM call ever having been gated.

**Symptom.** Every trivial turn pays extractor latency and cost. Diagnostics overstate
the savings, which makes cost tuning misleading.

---

## Cross-cutting themes

Four themes explain most of the register and should drive fixes, rather than patching
twelve items individually:

1. **No durable turn identity.** D1, D8, D9 all follow from the absence of an immutable
   turn ID with a state revision and generation.
2. **Split, non-atomic commit.** D1, D2, D3 follow from state being applied across
   several transactions and stores with no single validated transition.
3. **Silent failure as a default.** D5 and D10 are the same habit: a bare `except` or a
   permissive default converts a fault into wrong behavior instead of a visible error.
4. **Capability assumed rather than negotiated.** D6 and D7 follow from deciding what a
   provider can do before knowing which provider will answer.
