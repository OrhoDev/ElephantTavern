# ElephantTavern — Remediation Plan
> **Based on:** AUDIT_REPORT.md and BUG_REPORT.md  
> **Date:** 2026-06-17

---

## Phase 1 — P0 Fixes (Do Before Any Deployment)
*Estimated effort: 2–4 hours*

### 1.1 Add `UNIQUE` index on `entities.name`

**File:** `engine/memory_store.py` — `ensure_schema()`

Add immediately after the `entities` table creation block (within the same `executescript`):
```sql
CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_name ON entities(name COLLATE NOCASE);
```

Update `create_entity()` to use `INSERT OR IGNORE` + lookup:
```python
def create_entity(name: str, entity_type: str, is_player: bool = False) -> int:
    ensure_schema()
    conn = _connect()
    try:
        ticks, _ = get_world_time()
        conn.execute(
            "INSERT OR IGNORE INTO entities (name, type, is_player, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (name, entity_type, is_player, ticks, ticks)
        )
        conn.commit()
        row = conn.execute("SELECT id FROM entities WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        return row['id'] if row else 0
    finally:
        conn.close()
```

**Test to add:**
```python
def test_create_entity_idempotent():
    id1 = create_entity("Test Entity", "character")
    id2 = create_entity("Test Entity", "character")
    assert id1 == id2
```

---

### 1.2 Wrap `set_attribute` and `set_relation` in exclusive transactions

**File:** `engine/memory_store.py`

Replace both functions to use `BEGIN EXCLUSIVE` via Python context manager:
```python
def set_attribute(entity_id, key, value, value_type, confidence=1.0, source='manual', session_id=None, turn_number=None):
    ensure_schema()
    conn = _connect()
    try:
        conn.execute("BEGIN EXCLUSIVE")
        old_attr = conn.execute(
            "SELECT id FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
            (entity_id, key)
        ).fetchone()
        cur = conn.execute(
            "INSERT INTO attributes (entity_id, key, value, value_type, confidence, source, session_id, turn_number, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (entity_id, key, str(value), value_type, confidence, source, session_id, turn_number, int(datetime.now().timestamp()))
        )
        new_id = cur.lastrowid
        if old_attr:
            conn.execute("UPDATE attributes SET superseded_by = ? WHERE id = ?", (new_id, old_attr['id']))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
```

Apply same pattern to `set_relation`.

**Test to add:**
```python
def test_set_attribute_no_duplicate_active_rows():
    eid = create_entity("Dup Test", "character")
    set_attribute(eid, "status.mood", "calm", "str")
    set_attribute(eid, "status.mood", "hostile", "str")
    attrs = get_active_attributes(eid)
    assert attrs["status.mood"] == "hostile"
    conn = _connect()
    rows = conn.execute(
        "SELECT COUNT(*) as n FROM attributes WHERE entity_id = ? AND key = ? AND superseded_by IS NULL",
        (eid, "status.mood")
    ).fetchone()
    conn.close()
    assert rows['n'] == 1
```

---

### 1.3 Add OpenAI streaming branch to `_call_provider_stream`

**File:** `engine/llm_router.py`

Add before the fallback block:
```python
if provider == "openai":
    try:
        from engine.engine_openai import ask_stream as _ask_stream
        return _ask_stream(prompt, system, **call_kwargs)
    except (ImportError, AttributeError):
        # engine_openai has no ask_stream yet — wrap sync call
        async def _openai_fallback_stream():
            from engine.engine_openai import ask as _ask_sync
            content, _, _, _ = _ask_sync(prompt, system, **call_kwargs)
            yield content
        return _openai_fallback_stream()
```

If `engine_openai.py` does not yet export `ask_stream`, add the sync-wrapped fallback permanently until a native streaming implementation is added.

---

## Phase 2 — P1 Hardening
*Estimated effort: 4–6 hours*

### 2.1 Guarantee `memory_isolated = True` for Character DM sessions

**File:** `api/__init__.py` — `/api/init` handler

Find the section where `create_context()` is called for `character_dm` mode. After context creation:
```python
if body.get("chat_mode") == "character_dm" or body.get("sandbox_world_id"):
    GAME_SESSION["context"]["memory_isolated"] = True
```

Also update `create_context()` in `engine/context/runtime.py` to accept `memory_isolated: bool = False` as a parameter and set it on the returned context dict.

**Test to add:**
```python
def test_character_dm_init_sets_memory_isolated(client):
    resp = client.post("/api/init", json={"chat_mode": "character_dm", "sandbox_world_id": "dm_test", …})
    assert resp.json()["context"]["memory_isolated"] is True
```

---

### 2.2 Move synchronous DB calls off the event loop

**File:** `engine/pipeline/__init__.py`

In `_stage_sync_math` (L571–572):
```python
if push_state_to_db and not mem_isolated:
    await asyncio.to_thread(push_state_to_db, char, session_id=_mem_sid, turn_number=turn_num)
```

In `_stage_post_turn_sync` (L952–953):
```python
if push_state_to_db and not mem_isolated:
    await asyncio.to_thread(push_state_to_db, char, session_id=_mem_sid, turn_number=tc.context.get("turn_count"))
```

Also wrap the `advance_world_time(1)` call (L955) similarly.

---

### 2.3 Guard NPC energy deduction in `_stage_llm_decision`

**File:** `engine/pipeline/__init__.py` L550–555

```python
if npc_is_combat and npc_tech:
    cost, cd = calculate_tech_cost(npc_tech, npc_char, tc.state.config)
    npc_stats = npc_char.get("state", {}).get("stats")
    if npc_stats is not None and "energy" in npc_stats:
        npc_stats["energy"] = max(0, npc_stats["energy"] - cost)
        if cd > 0:
            npc_char["state"].setdefault("cooldowns", {})[npc_tech] = cd
    else:
        logger.warning("[pipeline] NPC '%s' has no stats — energy not deducted for '%s'", npc_name, npc_tech)
```

---

### 2.4 Apply waterfall RAG and memory budgets

**File:** `engine/context/runtime.py` — `build_prompt()` (around L1463–1472)

After computing `waterfall`:
```python
if waterfall is not None:
    if waterfall.rag_budget > 0 and not te.get("rag_max_chars"):
        te["rag_max_chars"] = int(waterfall.rag_budget)
        context["token_economy"] = te
    if waterfall.memory_budget > 0 and not te.get("memory_context_max_tokens"):
        te["memory_context_max_tokens"] = int(waterfall.memory_budget // 4)  # chars→tokens
        context["token_economy"] = te
```

---

### 2.5 Add COLLATE NOCASE to `get_entity_id_by_name`

**File:** `engine/memory_store.py` L451–458

```python
def get_entity_id_by_name(name: str) -> Optional[int]:
    ensure_schema()
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT id FROM entities WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        return row['id'] if row else None
    finally:
        conn.close()
```

---

## Phase 3 — P2/P3 Polish
*Estimated effort: 2–3 hours*

### 3.1 Replace bare `except:` with specific exceptions in `run_extractor`

**File:** `engine/analyst.py` L340–342

```python
except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
    schema_info = "No existing schema keys provided."
```

### 3.2 Invoke validator LLM for relations when not skipped

**File:** `engine/analyst.py` L413–417

```python
if ext_type == "relation":
    if not subject_name or not predicate or not object_name:
        return None
    if not _skip_validator_llm(ext, dm_firewall):
        validation_status = run_validator(ext, db_state, ask_fn)
        ext["validation_status"] = validation_status
        if validation_status == 'contradiction':
            ext["committed"] = False
            ext["flag"] = "contradiction"
            results.append(ext)
            return None
    # … rest of relation path
```

### 3.3 Add mtime-aware cache for `_load_prompt_library`

**File:** `engine/context/runtime.py` L167–171

Replace `@lru_cache(maxsize=1)` with the mtime-aware pattern from BUG-008.

### 3.4 Document `library.yaml` cache behavior and restart requirement

**File:** `docs/TECHNICAL_GUIDE.md` — "Hot-reloading" section

Add a note: "Changes to `engine/prompts/library.yaml` require a server restart (or will auto-detect after Phase 3.3 is applied)."

### 3.5 Fix `_SUPPRESSED_ATTR_PREFIXES` naming

**File:** `engine/context/runtime.py` L1344

```python
_SUPPRESSED_ATTR_CATEGORIES = frozenset({"profile", "legacy", "world", "procedural_rule"})
```

Update all references.

---

## Phase 4 — Documentation Corrections
*Estimated effort: 1 hour*

Update the following stale claims in `docs/SYSTEM_ARCHITECTURE.md`:

| Section | Stale claim | Correct statement |
|---------|------------|-------------------|
| §27 Known gaps | "`_session_atmosphere_block` not called in build_prompt" | Called at L1861, injected at L1897; returns empty string when `session_prefs` are default |
| §27 Known gaps | "`_narration_length_hint` not called" | Called at L1862, injected at directive 6 |
| §27 Known gaps | "`recall_context` hook is empty" | Fully wired since 2026; `search_session_turns` is called and block is injected |

Update `docs/TECHNICAL_GUIDE.md` accordingly.

---

## Success Criteria

| Phase | Acceptance |
|-------|-----------|
| Phase 1 | No duplicate entity rows after 100-turn session + reload cycle. `test_set_attribute_no_duplicate_active_rows` passes. OpenAI streaming produces whole chunks. |
| Phase 2 | `test_character_dm_init_sets_memory_isolated` passes. No event loop blocking warnings in dev server logs during a 10-turn session. |
| Phase 3 | All `except:` bare clauses replaced. `_load_prompt_library` reloads after file edit without restart. |
| Phase 4 | Docs match code. |

---
*Status: **Implemented** in codebase (June 2026).*

