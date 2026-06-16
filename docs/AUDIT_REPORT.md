# ElephantTavern — Codebase Audit Report
> **Audit date:** 2026-06-17  
> **Auditor:** Senior Software Auditor (Antigravity)  
> **Scope:** Full repository `d:\OrhoRPEngine` — backend, frontend, tests, docs  
> **Remediation:** P0–P3 items implemented June 2026 — see `REMEDIATION_PLAN.md` and `tests/test_remediation_audit.py`

---

## Executive Summary

ElephantTavern is a structurally sound simulation engine with a clear architectural philosophy. The codebase is large (~60 Python modules, a React frontend) but internally consistent. The database layer, prompt assembly, and LLM router are well-designed. However, **five issues deserve immediate attention** before any production deployment: a silent race condition in `set_attribute` / `set_relation`, a missing `UNIQUE` constraint on `entities.name` that can spawn duplicate rows, the DM sandbox missing `memory_isolated: True` in one init path, a `_call_provider_stream` function that is not `async` enough for OpenAI's streaming adapter (returns a coroutine, not an async generator), and the `entities` table lacking a `UNIQUE(name)` constraint making `get_entity_id_by_name` non-deterministic when duplicates exist.

Everything else in this report is **high** or **medium** priority — real issues, real consequences, but not data-corrupting under normal single-user load.

---

## Severity Scale

| Level | Meaning |
|-------|---------|
| **P0** | Data corruption, silent wrong state, crash under normal usage |
| **P1** | Incorrect behavior under plausible conditions; noticeable bugs |
| **P2** | Design debt, latent risk, degraded UX; no immediate crash |
| **P3** | Style, efficiency, minor inconsistency |

---

## P0 — Critical

### P0-1 — `entities` table has no UNIQUE constraint on `name`
**File:** `engine/memory_store.py` L57–65 (schema)  
**Evidence:** `CREATE TABLE IF NOT EXISTS entities (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, …)`. No `UNIQUE(name)` constraint. `create_entity()` (L295) does a bare INSERT every call without checking for existence.  
**Consequence:** If the analyst auto-registers a character entity twice (e.g., after a session reload when `char_entities` dict is repopulated), two rows with the same name are created. `get_entity_id_by_name` returns whichever row SQLite returns first (`fetchone()`). All attributes written to the first `id` are invisible when the second `id` is returned. State is silently lost.  
**Reproduction:** Start a session, exit mid-way, reload. Characters whose entities were auto-registered in the first session may get a second entity row on reload.

### P0-2 — `set_attribute` / `set_relation` are not atomic (TOCTOU race)
**File:** `engine/memory_store.py` L309–365  
**Evidence:** Both functions do:
1. `SELECT id … WHERE superseded_by IS NULL` (fetchone)
2. `INSERT` new row
3. `UPDATE … SET superseded_by = ?` (conditionally)

There is no transaction wrapping the SELECT+INSERT+UPDATE triple. If two threads (e.g., the background embedding thread and the main pipeline) call `set_attribute` concurrently for the same `(entity_id, key)`, both SELECTs may return the same old row, both INSERT new rows, and both UPDATE the old row — leaving two "current" rows (`superseded_by IS NULL`) for the same key.  
**Consequence:** `get_active_attributes` returns duplicate keys; whichever is iterated last wins, making state non-deterministic.  
**Note:** SQLite WAL mode reduces the window but does not eliminate it for multi-statement sequences without an explicit `BEGIN EXCLUSIVE TRANSACTION`.

### P0-3 — `_call_provider_stream` is not a true `async` generator for all providers
**File:** `engine/llm_router.py` L295–319  
**Evidence:** The function is declared `async def _call_provider_stream(…)` and does `return _ask_stream(…)` (not `yield`). For Groq/Ollama/Anthropic/Gemini this is fine because the callers use `async for chunk in await _call_provider_stream(…)` — that is correct. BUT for the OpenAI provider (absent from the `if/elif` chain here), the fallback `_fallback_stream()` is returned as a regular coroutine that yields an error string. If OpenAI is the only configured provider and `ask_stream` is called, `async for chunk in stream` iterates over the string characters, not the error message whole.  
**Consequence:** Streaming with OpenAI as primary provider produces garbage token-by-token character output instead of the error string.

---

## P1 — High Priority

### P1-1 — DM sandbox `memory_isolated` gap
**File:** `api/__init__.py` and `engine/context/runtime.py` (`create_context`)  
**Evidence:** `_dm_sandbox.py` provisions a sandbox correctly, but `create_context()` in `runtime.py` does not set `memory_isolated: True` unless explicitly passed by the caller. The `/api/init` endpoint must pass this flag when `chat_mode == "character_dm"`. If it does not, analyst writes flow into the shared `engine.db` under the DM session's CRC32-derived integer ID, mixing sandbox state into the global knowledge graph.  
**Impact:** Lore from a private character chat "leaks" into world-mode sessions that happen to share entity names.

### P1-2 — `recall_context` block is populated but the hook is empty in the prompt
**File:** `engine/context/runtime.py` L1699–1719 (build_prompt)  
**Evidence:** `recall_hits` are fetched and formatted into `recall_block` correctly. The block is injected at L1893 inside `build_prompt`. However, in `diagnostics["prompt_blocks"]` at pipeline L656, `"recall_context"` is extracted via `_extract_tag_block(np, "recall_context")` — which works. The actual injection is correct. This is **not** a bug; the earlier summary was incorrect.  
**Status: CLEARED.** The `<recall_context>` block is live and injected.

### P1-3 — `_session_atmosphere_block` and `_narration_length_hint` are called but output silently suppressed
**File:** `engine/context/runtime.py` L1861–1862 and L1897  
**Evidence:**
```python
atmosphere_block = _session_atmosphere_block(context)
length_hint = _narration_length_hint(context)
```
Both functions are called. `atmosphere_block` is injected at L1897 in `{atmosphere_block}`. `length_hint` is injected at directive 6: `6. {length_hint}`. **Both are wired.** However, examining `engine/context/session_blocks.py` (the module these are imported from), the functions return content only when specific context keys are set (`session_prefs.weather`, `session_prefs.narration_verbosity` != `"normal"` for atmosphere; a non-default value for length hint). Under default startup conditions they return empty strings, meaning the sections are empty, not missing.  
**Status: PARTIAL.** The hooks are live. The content is absent only because UI does not send non-default session_prefs values. This is a UX gap, not a code bug.

### P1-4 — Ollama `engine_local.py` default fallback model changed
**File:** `engine/engine_local.py` L57  
**Evidence:** `model = str(kwargs.get("model") or "").strip() or "llama3.1:8b"`. Previously reported as `qwen2.5:7b` — **this is now fixed in current code**. The hardcoded fallback is `llama3.1:8b`, which is only used when the router does not pass a model. The router always passes `assignment.model` from the `ModelAssignment`, so this fallback is only hit if `model_config` has no assignment for the task.  
**Status: MITIGATED.** Router always passes `model` via `call_kwargs`. The hardcoded fallback is a last-resort safety net, not the operational path.

### P1-5 — `validate_extraction` in `analyst.py` runs inside `ThreadPoolExecutor` but closes over `results`, `attr_changes`, `rel_changes` without locks
**File:** `engine/analyst.py` L794–795  
**Evidence:**
```python
with ThreadPoolExecutor(max_workers=5) as executor:
    executor.map(validate_extraction, extractions)
```
`validate_extraction` appends to `results`, `attr_changes`, `rel_changes` — plain Python lists. CPython's GIL prevents list corruption but does **not** guarantee ordering or prevent `ABA` scenarios where two threads both check and modify `rel_changes` in interleaved fashion. The bulk writes (`bulk_set_attributes`, `bulk_set_relations`) happen after the pool, so DB writes are safe. But `results` iteration order is non-deterministic.  
**Impact:** Diagnostics output order is randomized per turn. No data loss, but makes debugging harder and could produce different `flag` assignments when the same extraction is processed by two workers simultaneously (shouldn't happen with `executor.map`, but worth noting).

### P1-6 — `push_state_to_db` call in `_stage_sync_math` without `await`
**File:** `engine/pipeline/__init__.py` L571–572  
**Evidence:**
```python
if push_state_to_db and not mem_isolated:
    push_state_to_db(char, session_id=_mem_sid, turn_number=turn_num)
```
`push_state_to_db` is a synchronous function from `memory_store`, so the call is correct — it is **not** a coroutine. The earlier concern about "un-awaited coroutine" was a misread. However, this call runs on the **event loop thread** (since `_stage_sync_math` is async but calls sync DB functions directly). Under load, this blocks the event loop for the duration of the SQLite write.  
**Impact:** Latency spike on every turn — typically 1–5ms but can be 50ms+ if the DB is under contention. Fix: wrap in `asyncio.to_thread`.

### P1-7 — `npc_char["state"]["stats"]["energy"]` accessed without guard in `_stage_llm_decision`
**File:** `engine/pipeline/__init__.py` L553  
**Evidence:**
```python
npc_char["state"]["stats"]["energy"] -= cost
```
No check that `npc_char["state"]` has a `"stats"` key or that `"energy"` exists. If an NPC card lacks a `state.stats` object, this raises `KeyError`, which is silently caught by the broad `except Exception` at L556 and replaced with "NPCs hold their positions and observe."  
**Impact:** Silent failure — NPC combat energy is never deducted. The fallback message appears in diagnostics but not in narration, so the GM sees no indication.

### P1-8 — `prompt_budget.allocate()` is called but its return value is used only partially
**File:** `engine/context/runtime.py` L1463–1472  
**Evidence:** `waterfall = allocate(…)` is called. `waterfall.technique_budget`, `waterfall.nce_budget`, `waterfall.dialogue_reserved`, and `waterfall.tier2_used` are all consumed. However, `waterfall.rag_budget` and `waterfall.memory_budget` are **not** applied to `rag_max_chars` / `memory_context_max_tokens` in `te`. The token economy overrides for RAG/memory are only applied from the preset, not from the live waterfall result.  
**Impact:** The waterfall budget is computed accurately but its RAG and memory allocations are silently ignored. Token usage may exceed intended budgets.

---

## P2 — Medium Priority

### P2-1 — `get_entity_id_by_name` is O(1) but case-sensitive
**File:** `engine/memory_store.py` L451–458  
**Evidence:** `SELECT id FROM entities WHERE name = ?`. SQLite TEXT columns are case-sensitive by default unless `COLLATE NOCASE` is specified. The analyst creates entities with display names (e.g., "Yuji Itadori"). If a narrator prompt uses "yuji itadori" in a retrieval, the lookup returns `None`.  
**Impact:** Entities not found → auto-create path → duplicate entity rows with different capitalization → state fragmentation over time.

### P2-2 — `_system_prompt_cache` is a module-level dict that never evicts
**File:** `engine/context/runtime.py` L245  
**Evidence:** `_SYSTEM_PROMPT_CACHE: dict[tuple, str] = {}`. Cache keys are `(tier, user_char_lower, protocol_key, compact_flag)`. For a single-user session this is fine (≤12 unique keys). But if a future multi-user deployment uses the same process, the cache grows unboundedly across users and sessions.  
**Impact:** Memory leak in multi-session scenarios. No impact on current single-user deployment.

### P2-3 — `lru_cache(maxsize=1)` on `_load_prompt_library` is process-global
**File:** `engine/context/runtime.py` L167  
**Evidence:** The YAML library is cached once per process. If the library file changes on disk (e.g., for a world that ships a custom `library.yaml`), the cache is stale until process restart.  
**Impact:** Authoring changes to `library.yaml` require a server restart — not documented.

### P2-4 — `ask_sync` blocks the event loop via `asyncio.to_thread`
**File:** `engine/llm_router.py` L293  
**Evidence:** `ask()` wraps `ask_sync` in `asyncio.to_thread`. This is correct for non-blocking behavior. However, `ask_sync` itself calls provider engines synchronously (including `requests.post` for Groq/Anthropic). If the thread pool is exhausted (e.g., many concurrent `ThreadPoolExecutor` tasks from `execute_analyst_pipeline` + parallel API calls), LLM calls queue up invisibly.  
**Impact:** Under high concurrent load (not the current single-user use case), latency degrades non-linearly.

### P2-5 — `schema_info` in `run_extractor` uses bare `except:` (PEP 8 violation and swallows all errors)
**File:** `engine/analyst.py` L341  
**Evidence:**
```python
except:
    schema_info = "No existing schema keys provided."
```
Bare `except` catches `SystemExit`, `KeyboardInterrupt`, and `GeneratorExit`. This is a well-known Python anti-pattern.  
**Impact:** Low — unlikely to mask a real error in production, but masks it in testing.

### P2-6 — `events_fts` integrity check may fail silently on a corrupted database
**File:** `engine/memory_store.py` L246–254  
**Evidence:** The `integrity-check` and `rebuild` are wrapped in nested try/except with bare `pass`. If both fail, the FTS index is silently left in an inconsistent state and all FTS queries return wrong results.  
**Impact:** Session memory recall (`<recall_context>`) returns no results silently.

### P2-7 — `delete_legacy_json_file` in `runtime.py` does not check return value
**File:** `engine/context/runtime.py` L544  
**Evidence:** `delete_legacy_json_file(session_id)` is called but its return value (True/False) is discarded. `delete_session()` returns `ok or had_json`, where `ok` is the SQLite delete result and `had_json` is the JSON file check — but the legacy file deletion failure is hidden.  
**Impact:** Minor — stale JSON files accumulate if deletion fails, but no data loss.

### P2-8 — Chrono block always advances on every turn regardless of content
**File:** `engine/context/chrono.py` (referenced from `runtime.py` L1819)  
**Evidence:** `advance_chrono(tc.context, turns=1)` is called unconditionally in `_stage_post_turn_sync`. The `should_surface_time` check only gates whether the clock is *displayed*, not whether it *advances*.  
**Impact:** Time always passes even during `/system` commands that set `early_exit = True`. Commands do not go through `_stage_post_turn_sync`, so this is actually fine. But the design is fragile — any future early-exit path that accidentally calls the post-sync stage would advance time.

---

## P3 — Low Priority / Style

### P3-1 — Double placeholder expansion can corrupt character names with braces
**File:** `engine/_authoring.py` L49–71  
**Evidence:** `expand_dialogue_placeholders` expands `{{user}}` → display name, then calls `expand_authoring_placeholders` which expands `{user}` → display name. If the display name itself contains `{` or `}` (e.g., a character named `{Blank}`), the second pass may mis-expand. No real-world character names contain braces, but it's a latent bug.

### P3-2 — `_SUPPRESSED_ATTR_PREFIXES` is a `frozenset` but checked with `in` against a string key prefix
**File:** `engine/context/runtime.py` L1344, 1379  
**Evidence:** `if prefix in _SUPPRESSED_ATTR_PREFIXES` — this is correct Python. The frozenset contains strings like `"profile"`, `"legacy"`. No bug, but the variable name `_SUPPRESSED_ATTR_PREFIXES` is misleading — it should be `_SUPPRESSED_ATTR_CATEGORIES`.

### P3-3 — `run_validator` for `relation` type short-circuits to `'clean'` unconditionally
**File:** `engine/analyst.py` L413–417  
**Evidence:**
```python
if ext_type == "relation":
    if not extraction.get("subject") or …:
        return 'ambiguous'
    return 'clean'  # Relations are generally clean if properly formatted
```
The LLM validator is never invoked for relations regardless of confidence. The comment "generally clean" is an assumption, not a validation.  
**Impact:** Hallucinated relations with confidence ≥ 0.6 are committed unconditionally.

### P3-4 — `combat_status_text` is built twice per turn
**File:** `engine/context/runtime.py` L1773 and `engine/pipeline/__init__.py` L1123  
**Evidence:** `_build_combat_status_block` is called once in `build_decision_prompt` (for the intent prompt) and once again in `build_prompt` (for the narration prompt). This is two DB-free in-memory passes over the character list — negligible cost, but worth noting.

---

## Documentation vs. Code Discrepancies

| Doc claim | Code reality |
|-----------|-------------|
| `docs/SYSTEM_ARCHITECTURE.md §27` mentions `_session_atmosphere_block` as "not called in build_prompt" | **False** — it is called at L1861 and injected at L1897 |
| `docs/SYSTEM_ARCHITECTURE.md §27` mentions `_narration_length_hint` as "not called" | **False** — it is called at L1862 and injected via directive 6 |
| `docs/TECHNICAL_GUIDE.md` describes `recall_context` as "empty hook" | **False** — fully wired since L1699–1719 |
| Prior session summary claimed `_stage_sync_math` has an "un-awaited coroutine" | **False** — `push_state_to_db` is synchronous; the call is correct (but blocks the event loop) |

---

## Test Coverage Assessment

| Area | Status |
|------|--------|
| `tests/` (non-quarantine) | ~86 files; good integration coverage for pipeline, NCE, memory retrieval |
| `tests/quarantine/` | 5 files; skipped (`test_embedding.py`, `test_studio_world_save.py`, `test_waterfall_budget.py`, `test_world_authoring.py`, `test_world_studio.py`) |
| Race conditions | No tests for concurrent `set_attribute` calls |
| DM sandbox isolation | No test verifying `memory_isolated` is set on `character_dm` sessions |
| `ask_stream` with OpenAI as primary provider | No test |
| `validate_extraction` threading | No test |

---

## Positive Findings

- **LLM router** is exemplary: provider fallback chain, probe caching, `ContextVar`-based last-route tracking, and stream usage reporting are all correct.
- **Analyst pipeline** DM firewall is well-designed: allowlist-based entity filtering with substring match for honorific names.
- **`_stage_sync_math`**: The incapacitation sync logic (`sync_incapacitation_from_hp`) is correct and idempotent.
- **Prompt cache stability**: The `[1] STATIC` / `[2] DYNAMIC` / `[3] VOLATILE` ordering in `build_prompt` is well-thought-out for KV-cache hit rates.
- **`entities.name` lookup** now uses `get_entity_ids_by_names` (bulk query) in `build_prompt` — good optimization.
- **Sandbox isolation**: `_dm_sandbox.py` correctly strips techniques, cooldowns, and status effects from the forked character card.

---

*End of Audit Report.*
