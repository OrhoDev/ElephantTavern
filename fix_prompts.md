# AI Coding Agent — Remediation Prompts

These prompts are designed to be fed directly to an AI coding agent to remediate the critical architectural and reliability flaws found in the ElephanTavern codebase.

---

## Prompt 1: Dismantle the `process_turn` God Object & Enable Async
**Target Files:** `api.py`, `engine/chat.py`
**Objective:** Break apart the synchronous blocking pipeline and introduce proper dependency injection.

**Instructions for Agent:**
1. Refactor `api.py` line 1547 (`/api/turn`). Convert the route to `async def` and ensure it does not block the FastAPI event loop. You may need to run `process_turn` via `asyncio.to_thread` as an interim step, but the goal is fully async.
2. Open `engine/chat.py`. The `process_turn` function (lines 712-750) orchestrates too much. Break out the 6 pipeline stages (`_stage_preflight`, `_stage_combat_math`, etc.) into a class-based `TurnPipeline` orchestrator located in a new file: `engine/pipeline.py`.
3. Stop using a raw dictionary for `TurnContextState`. Convert it to a strict Pydantic `BaseModel` or Python `@dataclass` with enforced types for `context`, `diagnostics`, and `turn_outputs`.
4. Ensure any unhandled exceptions during the pipeline gracefully roll back database transactions (you will need to coordinate this with the DB layer).

---

## Prompt 2: Fix N+1 Queries and Implement Transactional Analyst Commits
**Target Files:** `engine/memory_store.py`, `engine/context.py`, `engine/analyst.py`
**Objective:** Prevent database corruption during partial Analyst extraction failures and fix massive N+1 query bottlenecks on turn generation.

**Instructions for Agent:**
1. Open `engine/memory_store.py`. `set_attribute` (line 231) and `set_relation` (line 260) currently open and commit their own connections. Create new bulk-insert variants `bulk_set_attributes` and `bulk_set_relations` that accept a list of changes and commit them within a single SQLite transaction (`BEGIN TRANSACTION`).
2. Update `engine/analyst.py` (`execute_analyst_pipeline`, line 198). Instead of committing in the `for ext in extractions` loop, collect all valid extractions and commit them atomically using the new bulk functions.
3. Open `engine/context.py`. In `_build_deterministic_state_block` (line 865), it iterates over `chars`, calling `get_entity_id_by_name` and `get_active_attributes` for each. Rewrite this to use a single `SELECT` query with an `IN` clause to fetch all attributes for all active characters at once, eliminating the N+1 bottleneck.

---

## Prompt 3: Fortify LLM Clients (Timeouts & Retries)
**Target Files:** `engine/engine_groq.py`
**Objective:** Prevent the backend from hanging indefinitely when external APIs drop sockets.

**Instructions for Agent:**
1. Open `engine/engine_groq.py`. In the `ask` function (line 65), the `requests.post` call has no `timeout` argument. Add a `timeout=30` argument to the request.
2. Implement robust retry logic. Wrap the `requests.post` call in a retry block (e.g., using `tenacity` or a custom while-loop) that retries up to 3 times on `requests.exceptions.RequestException`, `requests.exceptions.Timeout`, or HTTP 502/503/504 errors, with exponential backoff.
3. If all retries fail, catch the exception and return a structured failure tuple (e.g., `("API Error: Network failure", 0, 0, "")`) rather than crashing or hanging.

---

## Prompt 4: Clean Up Frontend State & Fix Race Conditions
**Target Files:** `frontend/src/App.jsx`
**Objective:** Stop massive prop-drilling, fix the double-submit race condition, and surface backend stack traces to the user.

**Instructions for Agent:**
1. Open `frontend/src/App.jsx`. In `submitTurn` (line 806), add a strict guard: `if (loading) return;` at the very top to prevent double-submit race conditions if the user mashes the Enter key or Send button.
2. In the same function (line 820), when `data.error` is true, the frontend currently pushes an error turn but ignores the `data.diagnostics` object. Modify this block to `setLastDiagnostics(data.diagnostics)` so the backend stack trace is actually visible in the UI when the pipeline crashes.
3. The root `App.jsx` component has over 40 `useState` hooks. Extract the chat-related state (`turns`, `characters`, `scene`, `turnCount`, `worldState`, `loading`, `input`) into a `useChatState` custom hook, or ideally a React Context Provider (`SessionContext`), to clean up the root file and prevent excessive re-renders.
