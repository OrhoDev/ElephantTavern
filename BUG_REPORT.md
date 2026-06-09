# ElephantTavern — Bug Report

Actionable bugs only (no wiring gaps or polish). Generated June 2026 from full codebase audit.

---

## P0 — Crash / Data Loss

**BUG-001**  
**Tag:** [BUG-CRASH]  
**File:** `engine/pipeline/__init__.py:352`  
**Title:** Slash commands call undefined `_stage_sync_math(tc)`  
**Steps to reproduce:**
1. Start any session via Home → Deploy → Launch.
2. Send `/inv` or `/damage 5 Maki`.
**Expected:** Command panels return without LLM narration.  
**Actual:** `NameError: name '_stage_sync_math' is not defined` (500 on `/api/turn`).  
**Fix:** Call `await self._stage_sync_math()` or remove the erroneous call from preflight.

---

**BUG-002**  
**Tag:** [BUG-DATA]  
**File:** `engine/pipeline/__init__.py:883-902`, `api/__init__.py:1112`  
**Title:** Episodic `log_event` never runs — `memory_session_id` fails `isdigit()` check  
**Steps to reproduce:**
1. Enable memory in Deploy toggles.
2. Play 3 turns.
3. Query `events` table in `engine.db` or check embedding backfill.
**Expected:** Turn events logged with embeddings when embedder available.  
**Actual:** `_mem_sid_int` is always `None` (UUID or slug session id); block skipped silently.  
**Fix:** Use integer memory session FK consistently; stop gating on `isdigit()`.

---

**BUG-003**  
**Tag:** [BUG-LOGIC]  
**File:** `engine/engine_local.py:59,112`  
**Title:** Ollama ignores routed model — hardcoded `qwen2.5:7b`  
**Steps to reproduce:**
1. Configure Ollama task to `llama3.2:3b` in Settings.
2. Run turn with only Ollama available.
**Expected:** Ollama `/api/generate` receives `llama3.2:3b`.  
**Actual:** Payload always uses `qwen2.5:7b`.  
**Fix:** `payload["model"] = kwargs.get("model") or default_from_config`.

---

**BUG-004**  
**Tag:** [BUG-LOGIC]  
**File:** `api/__init__.py:3048-3112`  
**Title:** Historical turn patch edits latest turn only  
**Steps to reproduce:**
1. Load session with multiple turns.
2. Open turn 2 in timeline → edit narration → save.
**Expected:** Turn 2 updates.  
**Actual:** Latest turn is modified; `body.turn` ignored.  
**Fix:** Use per-turn logic from dead duplicate at line 3115+; delete duplicate routes.

---

## P1 — Incorrect Behavior

**BUG-005**  
**Tag:** [BUG-LOGIC]  
**File:** `frontend/src/home/DeploymentPanel.jsx:88-97`  
**Title:** Lane R deploy toggles reset to off on world/mode change  
**Steps to reproduce:**
1. Enable Referenced Entities in Deploy.
2. Switch world or persona.
**Expected:** Toggles preserved or reset to defaults (on).  
**Actual:** `referenced_entities*` keys missing → checkboxes off.  
**Fix:** Reset with full default `systems` object.

---

**BUG-006**  
**Tag:** [BUG-LOGIC]  
**File:** `frontend/src/components/MangaPage.jsx:32-33`  
**Title:** Manga chapter breaks ignore `sessionPrefs.chapter_turns`  
**Steps to reproduce:**
1. Set chapter size to 10 in session prefs.
2. Open Manga view.
**Expected:** Chapter splash every 10 turns.  
**Actual:** Hardcoded every 20 turns.  
**Fix:** Read `chapter_turns` from props/context.

---

**BUG-007**  
**Tag:** [BUG-LOGIC]  
**File:** `frontend/src/hooks/useChatState.jsx:712-713`  
**Title:** `selectDraftAtTurn` uses stale `turns.length` from closure  
**Steps to reproduce:**
1. Regenerate latest turn.
2. Immediately switch draft while turns array updating.
**Expected:** Draft syncs to server for latest turn.  
**Actual:** May skip server call if `turnIdx !== latestIdx` with stale length.  
**Fix:** Read latest index inside functional updater or add `turns` to deps.

---

## P2 — Silent Failure

**BUG-008**  
**Tag:** [BUG-SILENT]  
**File:** `frontend/src/components/play/AnalystLogs.jsx:111`  
**Title:** Analyst revert 404 in Vite dev (relative URL)  
**Steps to reproduce:**
1. Run `npm start` (UI :5173, API :8000).
2. Open Diagnostics → revert an extraction.
**Expected:** Revert succeeds.  
**Actual:** Request goes to :5173 → 404.  
**Fix:** Prefix with `API_BASE`.

---

**BUG-009**  
**Tag:** [BUG-SILENT]  
**File:** `frontend/src/hooks/useChatState.jsx:329-369`  
**Title:** Failed session load shows no error  
**Steps to reproduce:**
1. Call load on invalid/deleted session id.
**Expected:** Toast or error message.  
**Actual:** Empty catch; loading clears with no feedback.  
**Fix:** Surface `setInitError` or notification.

---

**BUG-010**  
**Tag:** [BUG-SILENT]  
**File:** `frontend/src/hooks/useChatState.jsx:756-763`  
**Title:** `fetchSessionsOnMount` ignores HTTP errors  
**Steps to reproduce:**
1. Start UI with API down.
**Expected:** Error state or retry hint.  
**Actual:** `sessionsLoaded=true`, empty session list.  
**Fix:** Check `res.ok` like `refetchSessions`.

---

**BUG-011**  
**Tag:** [BUG-SILENT]  
**File:** `engine/context/__init__.py:1378-1379`  
**Title:** Waterfall budget errors swallowed  
**Steps to reproduce:**
1. Corrupt budget row in `model_config` table.
2. Play turn.
**Expected:** Diagnostic or fallback with warning.  
**Actual:** `waterfall = None`; no user-visible signal.  
**Fix:** Log to diagnostics; default budget with flag.

---

**BUG-012**  
**Tag:** [BUG-SILENT]  
**File:** `frontend/src/hooks/useChatState.jsx:801-813`  
**Title:** Export session doesn't check `res.ok`  
**Steps to reproduce:**
1. Export nonexistent session id.
**Expected:** Error message.  
**Actual:** Downloads error JSON as file.  
**Fix:** Guard on `res.ok`.

---

**BUG-013**  
**Tag:** [BUG-SILENT]  
**File:** `engine/pipeline/__init__.py:901-902`  
**Title:** `log_event` exception swallowed in post-turn  
**Steps to reproduce:**
1. Trigger DB error during event insert.
**Expected:** Diagnostic entry.  
**Actual:** Bare `except: pass`.  
**Fix:** Record in `diagnostics.memory_log_error`.

---

## P3 — Edge Cases

**BUG-014**  
**Tag:** [BUG-SILENT]  
**File:** `frontend/src/components/play/AnalystLogs.jsx:157`  
**Title:** Missing confidence displays `NaN% Conf`  
**Fix:** `(ext.confidence ?? 0) * 100`.

---

**BUG-015**  
**Tag:** [UX-BUG]  
**File:** `frontend/src/hooks/useChatState.jsx:398-537`  
**Title:** Double init abort can leave spinner stuck  
**Fix:** Always clear `loading` in `finally` regardless of `stillActive`.

---

**BUG-016**  
**Tag:** [BUG-RACE]  
**File:** `api/__init__.py:1123`  
**Title:** `POST /api/reset` during streaming turn may KeyError generator  
**Fix:** Cancel in-flight turn or guard streaming handler.

---

**BUG-017**  
**Tag:** [COMPAT]  
**File:** `engine/engine_local.py:4`  
**Title:** Missing `tenacity` in requirements.txt  
**Fix:** Add dependency.

---

**BUG-018**  
**Tag:** [BUG-LOGIC]  
**File:** `frontend/src/App.jsx:497`  
**Title:** Slash autocomplete breaks on multi-word character names  
**Fix:** Tokenize quoted segments before filtering.

---

**BUG-019**  
**Tag:** [BUG-DATA]  
**File:** `engine/session_store.py` + `engine/context/__init__.py:1546`  
**Title:** `nce_active` not restored after session load if context merge drops it  
**Steps to reproduce:**
1. Play until NCE activates chunks.
2. Save, reload session.
**Expected:** Prior activation salience preserved.  
**Actual:** May reset depending on save payload.  
**Fix:** Verify `nce_active` in persisted `context_json`; add test.

---

*Total: 19 tracked bugs. P0 count: 4.*
