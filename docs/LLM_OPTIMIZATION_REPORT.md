# ElephantTavern — LLM Optimization Analysis
> **Date:** 2026-06-17  
> **Topic:** LLM Call Reduction & Consolidation  
> **Status:** Items **1**, **2**, and **5** implemented June 2026. Items **3** and **4** deferred (model-routing tradeoffs).

ElephantTavern uses a heavily pipelined approach to LLM generation. While this separates concerns beautifully and allows routing specific tasks to specific models (e.g., cheap local models for planning, expensive models for prose), it results in **a high number of LLM calls per turn**. 

**Before optimization**, a typical turn with NPCs and analyst extraction of 3 facts could trigger **6+ LLM calls** (referee, intent, narrator, classifier, extractor, 3× validator).

**After optimization**, the analyst thread uses **1–2 calls** (extractor + optional single bulk validator). Solo downtime banter can skip analyst entirely.

Here is a breakdown of where these calls can be cut down or combined.

---

## 1. The Analyst: Eliminate the Pre-Classifier (Easy Win) — **DONE**
**Was:** Analyst ran `run_classifier()` then `run_extractor()`.

**Now:** `execute_analyst_pipeline()` calls `run_extractor()` only. Empty `{"changes": []}` → skip commit.  
**Savings:** 1 LLM call per turn when analyst runs.

## 2. The Analyst: Bulk Validation (High Impact) — **DONE**
**Was:** `ThreadPoolExecutor` mapped `run_validator()` per extraction (N concurrent calls).

**Now:** `run_bulk_validator()` validates all pending items in one prompt/response.  
**Savings:** N validator calls → 1.

## 3. Pipeline: Combine Referee and Intent (Medium Impact) — **DEFERRED**
**Current State:**  
`_stage_llm_referee` checks player actions against physical/hard rules. If valid, `_stage_llm_decision` plans NPC actions.

**Optimization:**  
The intent prompt (`build_decision_prompt`) evaluates the scene state to plan what NPCs do. You could inject the Hard Rules into the intent prompt and instruct the LLM: 
*"First, evaluate if the player's action violates the Hard Rules. If it does, return `{"player_violation": "Reason"}`. Otherwise, return the NPC intents."*
If a violation is returned, the pipeline halts and returns the referee error. Otherwise, it proceeds to narration.  
**Savings:** 1 LLM call per turn (on turns where hard rules are active).
**Tradeoff:** The Intent model is typically a smaller, cheaper model (like Llama 3 8B). Evaluating hard rules might require a smarter model, forcing you to use a more expensive model for the Intent stage.

## 4. Pipeline: Combine Intent and Narration (Architectural Shift) — **DEFERRED**
**Current State:**  
Intent runs first to produce JSON `(action, beat, target)` for each NPC. The Narrator receives this JSON and turns it into prose.

**Optimization:**  
You could use a single large LLM call for the Narrator that uses a `<thinking>` block or structured generation. 
Prompt: *"First, plan the intent for all NPCs inside `<npc_intents>`. Then, write the narration prose inside `<narration>`."*
**Savings:** 1 LLM call per turn.
**Tradeoff:** ElephantTavern's core philosophy separates these so that intent can be handled by a cheap local model (to save cost/time) while prose is handled by a premium model (like Claude 3.5 Sonnet). Combining them means paying premium token prices for the planning phase. However, for users using the same model for everything, combining them halves the time-to-first-token.

## 5. Analyst: Skip Extraction on "Downtime" — **DONE (conservative)**
**Was:** Analyst ran on every turn; fast-path dialogue still forced analyst via `user_fast_path_only`.

**Now:** `_should_skip_analyst()` skips the entire analyst when: tier3 + fast-path eligible + intent skipped (solo scene) + downtime/social music mood + not combat. Extractor-only path handles empty changes when analyst does run.  
**Savings:** Zero background LLM calls on solo banter turns.

---

### Summary

| # | Optimization | Status | Savings |
|---|--------------|--------|---------|
| 1 | Remove pre-classifier | **Shipped** | −1 LLM / analyst run |
| 2 | Bulk validation | **Shipped** | −(N−1) validator calls |
| 3 | Referee + intent merge | Deferred | −1 on rules turns |
| 4 | Intent + narration merge | Deferred | −1 always |
| 5 | Skip analyst on downtime | **Shipped** | −2 on solo banter |

Tests: `tests/test_analyst_llm_optimization.py`, `tests/test_sprint2.py`.
