# ElephanTavern — Full Product Audit

## Executive Summary
This audit provides a brutally honest, read-only analysis of the ElephanTavern application. The codebase suffers from extreme coupling, severe synchronous blocking, lack of transactional safety, and scattered state management. While the conceptual "memory layer" and "analyst pipeline" are present, their current implementation introduces data corruption risks and N+1 query performance bottlenecks.

---

## Part 1 — Backend Audit

### 1.1 Architecture Reality Check

**Is there a clean separation between route handlers, business logic, and data access?**
No. The worst violation is `api.py` and `engine/chat.py`. The FastAPI route `/api/turn` (`api.py`, line 1547) directly invokes `process_turn()`, which is a synchronous, blocking function that orchestrates LLM calls, mutates state, and triggers direct SQLite writes.

**Is `chat.py` still a massive God Object that knows about database writes, LLM fetching, and HTTP parsing?**
Yes. `engine/chat.py` is over 1000 lines long and handles everything from preflight extraction to math syncing. It directly imports and invokes LLM clients (`engine_groq.ask`, line 27), calls DB write functions (`push_state_to_db`, line 408), and handles JSON parsing logic (line 31).

**Does the `TurnContextState` genuinely enforce type-safe state transitions, or is it just a mutable bucket passed through a pipeline?**
It is merely a mutable pass-through bucket. `TurnContextState` initializes `self.context` and `self.diagnostics` as dictionaries, and the pipeline stages arbitrarily mutate them. There is no type enforcement on state transitions.

### 1.2 The "Facts are never forgotten" claim

**Where exactly does state injection happen?**
State injection occurs in `engine/context.py` at line 1146 via `_build_deterministic_state_block(context)`.

**Is the injection layer pulling ALL current entity attributes or only a subset? What is the selection criteria?**
It pulls only a subset. `_build_deterministic_state_block` (`engine/context.py`, lines 869-872) explicitly filters active attributes, fetching only those with keys starting with `vitals.` and `status.`. Crucial attributes like inventory, raw stats, or custom trackers are entirely ignored.

**Is there a maximum entity or attribute count that silently truncates the injection?**
There is no truncation based on count for the DB entities. It loops through `context.get("characters")` (`engine/context.py`, line 865) and processes all of them.

**What happens if the DB write in `_stage_sync_math` fails? Does the pipeline abort, continue with stale state, or crash?**
If `push_state_to_db` fails (`engine/chat.py`, line 408), the main `process_turn` try/except block catches it (line 744) and aborts the pipeline, returning an error JSON. The turn fails entirely, but partial DB writes made before the failure are NOT rolled back.

**Is the `injected_state` in the diagnostics object actually what went into the prompt, or is it assembled separately and potentially different?**
It is exactly what went into the prompt. It is assembled and saved to `context["_last_injected_state"]` right before prompt string formatting (`engine/context.py`, line 1149), and passed to diagnostics in `engine/chat.py` (line 459).

**Are relationship memos and voice fingerprints injected on every turn or only under certain conditions?**
They are injected on every turn for all active characters, unconditionally (`engine/context.py`, lines 886-899).

### 1.3 The Analyst Pipeline

**Does a classifier stage actually exist that skips extraction for irrelevant messages, or does the full extraction run every turn?**
Yes. `run_classifier` (`engine/analyst.py`, line 47) exists. If `state_relevant` is false and confidence is >= 0.85, the extraction is skipped (`engine/analyst.py`, line 171).

**What confidence threshold logic exists? Are low-confidence extractions flagged or silently committed?**
* `< 0.60`: Flagged as "uncertain", `committed` = False (`engine/analyst.py`, line 237, 311).
* `validation_status == 'ambiguous'` and `< 0.85`: Flagged as "review_needed", `committed` = False (line 317).
* `>= 0.85`: Flagged as "auto_commit" (line 341).
* `0.60` to `0.84`: Flagged as "commit_with_warning" and **IS COMMITTED** (line 343).

**What fact types does the Analyst actually extract? List them from the prompt template.**
From `engine/analyst.py`, lines 84-89:
* Physical status (`status.condition`, `status.form`)
* Item possession (`inventory.<item_name>`)
* Location of entity (`location.current`)
* State of location/object (`status.door`, `status.locked`)
* Emotional state (`status.emotional_state`)
* Knowledge (`knowledge.<topic>`)
* Relation changes

**What fact types does the Analyst miss that it should catch?**
It completely ignores quantitative stats (HP, Energy), cooldown tracking, active agendas, and world rules. 

**Is there contradiction detection before commit? What happens when the Analyst tries to write a value that conflicts with the DB?**
Yes. `run_validator` evaluates logical contradictions (`engine/analyst.py`, line 118). If `validation_status == 'contradiction'`, it skips the commit (`committed = False`) and flags it (`engine/analyst.py`, lines 231, 305).

**Is extraction atomic — does a partial extraction failure leave the DB in an inconsistent state?**
Extraction is NOT atomic. `execute_analyst_pipeline` loops over extractions (`engine/analyst.py`, line 198) and invokes `set_relation` / `set_attribute`. Each of those functions opens and commits its own SQLite connection (`engine/memory_store.py`, lines 231, 260). A crash mid-loop leaves the DB in an inconsistent, partially updated state.

### 1.4 Database

**List every table and its row count in a typical session after 10 turns.**
* `attributes`: ~574
* `entities`: ~40
* `events`: ~40
* `events_fts`: ~40
* `relations`: ~28
* `agendas`, `voices`, `relationship_memos`, `scene_summaries`: 0

**Is there an index on attributes(entity_id, key) filtered to current values? If not, every attribute lookup is a full scan.**
Yes. An index exists: `idx_attributes_current ON attributes(entity_id, key) WHERE superseded_by IS NULL` (`engine/memory_store.py`, line 63).

**Are multi-step DB writes (the Analyst commit) wrapped in a transaction?**
No. They are executed as independent connections and commits (`engine/memory_store.py`, lines 231, 260).

**Is there any query using SELECT * where specific columns would suffice?**
Yes. `get_entity_voice` (`engine/memory_store.py`, line 322) runs `SELECT * FROM voices`.

**What is the slowest query in the pipeline by estimated row scan count?**
The N+1 queries in `_build_deterministic_state_block` (`engine/context.py`, lines 865-869). It loops over `chars`, and for each, calls `get_entity_id_by_name` and `get_active_attributes` sequentially.

### 1.5 Error Handling & Reliability

**What happens when an LLM call times out? Is there a timeout set? Is there retry logic?**
In `engine/engine_groq.py` (line 65), `requests.post` is called with NO `timeout` parameter and NO retry logic. The backend will hang indefinitely if the socket remains open but unresponsive.

**What happens when Ollama is unavailable and no API key is configured? Does the app fail gracefully or crash?**
It fails gracefully. `engine_local.py` has a 20s timeout and catches the `RequestException`, returning a placeholder `"(Local engine error.)"` string (line 64). `engine_groq.py` returns `"API Error: No GROQ_API_KEY configured."` (line 35).

**Are stack traces being returned to the frontend in production paths?**
Yes. `engine/chat.py` line 748 injects `traceback.format_exc()` into the `diagnostics.traceback` JSON payload returned to the client on failure.

**Are there any endpoints that modify state with no authentication? What is the worst unvalidated endpoint?**
All endpoints lack authentication middleware (`api.py`). The worst offender is `@app.post("/api/studio/character/save")` (`api.py`, line 2226), which accepts a raw `character: Dict[str, Any]` payload and writes it directly to the system without schema validation.

### 1.6 Performance

**Which endpoint has the longest synchronous code path?**
`/api/turn` (`api.py`, line 1547). It blocks the main FastAPI thread while it synchronously executes 4 sequential LLM network calls inside `process_turn`.

**Are any LLM calls made sequentially that could be parallelized?**
Yes. `execute_analyst_pipeline` loops over extractions and calls `run_validator` (`engine/analyst.py`, line 299) sequentially for each extracted item. These could be parallelized via `asyncio.gather`.

**Is there any caching anywhere — in-memory, file-based, or otherwise?**
`_load_prompt_library` uses `@lru_cache(maxsize=1)` (`engine/context.py`). SQLite operates in WAL mode (`engine/memory_store.py`, line 24). There is no distributed or robust memory caching.

**What is the approximate token count of the static prefix injected into every prompt?**
Depending on token economy clamps, it typically injects ~1000-2500 tokens of static overhead (World Rules, Techniques, Character Profiles) per turn (`engine/context.py`, `build_prompt`).

**Does token count grow unboundedly as a session gets longer, or is there a cap?**
It is capped. `context["history"][-context["max_his_size"]:]` ensures the turn history block is sliced, preventing unbounded growth (`engine/context.py`, line 1136).

---

## Part 2 — Frontend Audit

### 2.1 State & Rendering

**Is there a consistent state management pattern or is state scattered across components?**
State is dangerously scattered. `App.jsx` houses over 40 distinct `useState` hooks at the root level (lines 151-217). There is no Context Provider or Redux store, leading to massive prop drilling and component bloat.

**Are API calls made directly from components or through a service/client layer?**
They are made directly inside component methods. Native `fetch()` calls are interspersed with UI logic throughout `App.jsx` (e.g., lines 610, 814, 945) without a central service layer or interceptor.

**Is there error handling on API calls — what does the user see when an endpoint fails?**
Error handling exists but is flawed. If `/api/turn` fails with a caught backend error, it injects a fake turn: `{ isError: true, text: data.error }` (`App.jsx`, line 820). However, the detailed stack trace sent via `diagnostics.traceback` is silently discarded in the failure branch, blinding the user to the actual cause.

**Are there race conditions? What happens if I double-click the send button or try to send while it's generating?**
Yes. The `submitTurn` function (`App.jsx`, line 806) does not check the `loading` state flag before executing. If double-clicked, it will trigger multiple concurrent `fetch` requests and push duplicate/corrupted turns into the state.

**Where is the source of truth for the "active characters in scene"?**
There are conflicting sources of truth. `App.jsx` tracks `npcList` for startup settings (line 169) but overrides it with `characters` (line 155) dynamically populated from the API response (`App.jsx`, line 830).
