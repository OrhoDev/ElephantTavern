# ElephantTavern — Bug Report
> **Generated from:** AUDIT_REPORT.md  
> **Date:** 2026-06-17

Each bug includes: severity, file + line, root cause, reproduction path, and recommended fix.

---

## BUG-001 — Duplicate entity rows on name re-registration
**Severity:** P0  
**File:** `engine/memory_store.py` L295–307  

**Root cause:** `create_entity()` does an unconditional `INSERT`. No `INSERT OR IGNORE` or prior existence check. No `UNIQUE(name)` constraint on the `entities` table.

**Reproduction:**
1. Start a session with a character "Gojo Satoru".
2. Run a turn. Analyst auto-registers the entity (confidence ≥ 0.90).
3. Exit and reload the session.
4. Run another turn. `char_entities` dict is rebuilt from scratch. If `get_entity_id_by_name("Gojo Satoru")` returns `None` (e.g., because the DB returns the wrong row due to a stale connection), `create_entity` is called again.
5. Two rows `(1, "Gojo Satoru")` and `(2, "Gojo Satoru")` now exist.
6. All subsequent attribute reads for "Gojo Satoru" are non-deterministic.

**Fix:**
```python
# Add to schema:
CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_name ON entities(name);

# Change create_entity() to upsert:
cur = conn.execute(
    "INSERT OR IGNORE INTO entities (name, type, is_player, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
    (name, entity_type, is_player, ticks, ticks)
)
conn.commit()
row = conn.execute("SELECT id FROM entities WHERE name = ?", (name,)).fetchone()
return row['id']
```

---

## BUG-002 — TOCTOU race in `set_attribute` / `set_relation`
**Severity:** P0  
**File:** `engine/memory_store.py` L309–365  

**Root cause:** SELECT + INSERT + UPDATE is not wrapped in a transaction, allowing concurrent threads to read the same "current" row and both supersede it.

**Reproduction:**
1. Two threads call `set_attribute(entity_id=1, key="status.mood", ...)` simultaneously.
2. Both SELECTs find `old_attr.id = 42` (superseded_by IS NULL).
3. Thread A INSERTs row 43 and UPDATEs row 42 → superseded_by=43.
4. Thread B INSERTs row 44 and UPDATEs row 42 → superseded_by=44 (overwrites A's update).
5. Now rows 43 and 44 both have `superseded_by IS NULL` for the same key.
6. `get_active_attributes` returns whichever row iterates first.

**Fix:**
```python
def set_attribute(entity_id, key, value, value_type, …):
    ensure_schema()
    conn = _connect()
    try:
        with conn:  # BEGIN IMMEDIATE TRANSACTION
            conn.execute("BEGIN IMMEDIATE")
            old_attr = conn.execute(
                "SELECT id FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
                (entity_id, key)
            ).fetchone()
            cur = conn.execute("INSERT INTO attributes … VALUES …", (…))
            new_id = cur.lastrowid
            if old_attr:
                conn.execute(
                    "UPDATE attributes SET superseded_by = ? WHERE id = ?",
                    (new_id, old_attr['id'])
                )
    finally:
        conn.close()
```
Apply the same pattern to `set_relation`.

---

## BUG-003 — OpenAI streaming provider not in `_call_provider_stream`
**Severity:** P0  
**File:** `engine/llm_router.py` L295–319  

**Root cause:** `_call_provider_stream` handles `groq`, `ollama`, `anthropic`, `gemini` but has no `elif provider == "openai"` branch. If `openai` is the only configured provider and `ask_stream` is called (e.g., streaming turn endpoint), the fallback generator yields the error string character-by-character.

**Reproduction:**
1. Set only `OPENAI_API_KEY` in your `.env`.
2. Route `narrator` task to `openai` in model config.
3. Use the streaming turn endpoint (`/api/turn` with `stream=True` or SSE path).
4. Frontend receives garbage character-level chunks instead of the error message.

**Fix:**
```python
async def _call_provider_stream(assignment, prompt, system, **kwargs):
    provider = assignment.provider
    call_kwargs = {…}
    if provider == "groq":
        from engine.engine_groq import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "ollama":
        from engine.engine_local import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "anthropic":
        from engine.engine_anthropic import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "openai":                          # ← ADD THIS BRANCH
        from engine.engine_openai import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    if provider == "gemini":
        from engine.engine_gemini import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    async def _fallback_stream():
        yield f"API Error: stream not supported for provider '{provider}'"
    return _fallback_stream()
```
Note: confirm `engine/engine_openai.py` exports `ask_stream`; if not, add a sync-wrapping fallback similar to other providers.

---

## BUG-004 — `memory_isolated` not guaranteed to be set for Character DM sessions
**Severity:** P1  
**File:** `api/__init__.py` (caller of `create_context`)  

**Root cause:** `create_context()` accepts `memory_isolated` as an indirect caller-set key, not a first-class parameter. If the `/api/init` endpoint does not explicitly set `context["memory_isolated"] = True` when `chat_mode == "character_dm"`, analyst writes flow into the global DB.

**Recommended fix:**
```python
# In api/__init__.py, after create_context():
if context.get("chat_mode") == "character_dm":
    context["memory_isolated"] = True
    context["memory_session_id"] = f"sandbox_{context.get('sandbox_world_id', 'unknown')}"
```
Then add an assertion test:
```python
def test_character_dm_sets_memory_isolated():
    ctx = create_character_dm_context(…)
    assert ctx.get("memory_isolated") is True
```

---

## BUG-005 — NPC energy deduction crashes silently if `state.stats` missing
**Severity:** P1  
**File:** `engine/pipeline/__init__.py` L553  

**Root cause:**
```python
npc_char["state"]["stats"]["energy"] -= cost
```
No guard on the existence of `npc_char["state"]["stats"]` or `["energy"]`. The outer `except Exception` at L556 swallows the `KeyError`.

**Fix:**
```python
npc_stats = npc_char.get("state", {}).get("stats")
if npc_stats is not None and "energy" in npc_stats:
    npc_stats["energy"] -= cost
    if cd > 0:
        npc_char["state"].setdefault("cooldowns", {})[npc_tech] = cd
```

---

## BUG-006 — `set_attribute` / `push_state_to_db` block the event loop
**Severity:** P1 (latency)  
**File:** `engine/pipeline/__init__.py` L571–572 and `_stage_post_turn_sync` L952–953  

**Root cause:** Both calls to `push_state_to_db` run synchronously in async pipeline stages, blocking the asyncio event loop for the duration of a SQLite write.

**Fix:**
```python
# In _stage_sync_math:
if push_state_to_db and not mem_isolated:
    await asyncio.to_thread(push_state_to_db, char, session_id=_mem_sid, turn_number=turn_num)
```
Apply the same pattern in `_stage_post_turn_sync`.

---

## BUG-007 — `validate_extraction` for relations always returns `'clean'`
**Severity:** P3 (data quality)  
**File:** `engine/analyst.py` L413–417  

**Root cause:** The validator LLM is never called for `relation` type extractions. All relations with confidence ≥ 0.6 are committed unconditionally.

**Fix:** Either invoke `run_validator` for relations when `not _skip_validator_llm(ext, dm_firewall)`, or add a docstring explicitly documenting the bypass decision.

---

## BUG-008 — `_load_prompt_library` cache is stale after YAML edit
**Severity:** P2  
**File:** `engine/context/runtime.py` L167  

**Root cause:** `@lru_cache(maxsize=1)` caches the library for the process lifetime. Authoring changes to `engine/prompts/library.yaml` require a server restart.

**Fix:** Either document this prominently, or replace `lru_cache` with a file-mtime-aware cache:
```python
_LIBRARY_CACHE: tuple = (None, 0.0)  # (data, mtime)

def _load_prompt_library():
    global _LIBRARY_CACHE
    lib_path = Path(__file__).parent.parent / "prompts" / "library.yaml"
    mtime = lib_path.stat().st_mtime
    if _LIBRARY_CACHE[0] is not None and _LIBRARY_CACHE[1] == mtime:
        return _LIBRARY_CACHE[0]
    with open(lib_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    _LIBRARY_CACHE = (data, mtime)
    return data
```

---

## BUG-009 — `get_entity_id_by_name` is case-sensitive
**Severity:** P2  
**File:** `engine/memory_store.py` L451–458  

**Root cause:** SQLite TEXT comparison is case-sensitive. Entity `"Yuji Itadori"` will not be found by query `"yuji itadori"`.

**Fix:**
```sql
SELECT id FROM entities WHERE name = ? COLLATE NOCASE
```
Or add a lowercase-name shadow column and index at schema creation time.

---

## BUG-010 — `schema_info` in `run_extractor` uses bare `except:`
**Severity:** P3  
**File:** `engine/analyst.py` L341  

**Fix:**
```python
except (json.JSONDecodeError, KeyError, TypeError):
    schema_info = "No existing schema keys provided."
```

---
*Status: **Remediated** (June 2026) — see `docs/REMEDIATION_PLAN.md` Phase 1.*

