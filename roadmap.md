# Unified Optimization and Simulation Roadmap

## Pre-launch scope (explicitly deferred)

**Extensions / plugin API** — not shipping before public launch. Ship a stable core loop first:

1. Card import or describe → character DM chat
2. World deploy → mechanics-heavy sessions
3. Studio authoring + searchable session history

Extensibility until then: **world packs**, **library card import**, and **in-app Studio** — not third-party plugins.

---

## Phase 1 — High-ROI Offline Wins (The Foundation)
*These changes require no external provider APIs. They improve execution speed, reduce token bloat, and lower costs across all supported models (including local Ollama and free-tier Groq).*

### 1. Hash-Based Session-Stable Prompt Assembly
Reconstructing the static system prompt, world rules, and character cards from scratch on every turn wastes CPU cycles and makes prompt construction brittle [DATA_GUIDE.md, USER_GUIDE.md].
* **Implementation:** Cache the compiled system prompt string in-memory per `session_id` [DATA_GUIDE.md, USER_GUIDE.md].
* **Fail-Safe (Preventing Stale State):** To avoid bugs where updates in the Studio do not apply, do not rely on manual dirty-flags [DATA_GUIDE.md, USER_GUIDE.md]. Instead, key the cache with a cryptographic hash of:
  * The world configuration file modification timestamp (`mtime`) [DATA_GUIDE.md, USER_GUIDE.md].
  * The active character roster ID list [DATA_GUIDE.md].
  * The database session state modification timestamp [DATA_GUIDE.md, USER_GUIDE.md].
* **Execution:** On each turn, generate this hash. If it matches the cache key, reuse the cached static string. If it mismatches, rebuild the static block, update the cache key, and write the new state to memory [USER_GUIDE.md].

### 2. Conversational Sliding Window with On-Demand Recall and Milestone Logging
Keeping the entire raw chat history causes token bloat, but summarizing dialogues destroys character voice, chemistry, and conversational subtext [USER_GUIDE.md]. 
* **Conversational Sliding Window:** Limit the raw messages in the active prompt to a strict sliding window of the most recent 8 to 10 turns [USER_GUIDE.md]. This window is capped in size but provides sufficient continuity, immediate memory, and flow for ongoing conversation [USER_GUIDE.md].
* **On-Demand Historical Recall:** Older turns are kept raw in the SQLite database rather than being summarized [USER_GUIDE.md, README.md]. When the user types a message, the engine queries the entire session history database via BM25/FTS5 [USER_GUIDE.md, Glossary]. If an older turn is highly relevant, that exact, raw message is retrieved and injected under a dedicated recall header [USER_GUIDE.md].
* **Discrete Milestone Logging:** Instead of writing lossy summaries of entire dialogues, use the Analyst to extract and log only objective, discrete milestones (e.g., plot achievements, physical injuries, key discoveries) to a bulleted list in the database [USER_GUIDE.md, Glossary]. This factual list uses minimal token space and preserves raw conversational data [DATA_GUIDE.md].

### 3. Tighter Defaults and Stage Gating
Run multiple LLM calls per turn only when mechanically necessary [USER_GUIDE.md].
* **Stage Gating:** 
  * **Referee:** Skip the Referee LLM call entirely if there are no active world, character, or session hard rules on disk [USER_GUIDE.md, Glossary]. Use lightweight code-level checks instead [USER_GUIDE.md].
  * **Intent:** Skip the NPC decision pass if only one NPC is present in the scene, or if the active RP style is non-tactical (e.g., slice-of-life) [USER_GUIDE.md]. Use batched or lightweight single-call templates when multiple NPCs are present [USER_GUIDE.md].
* **Defaults:** Default new sessions to the Moderate token economy preset [USER_GUIDE.md, README.md]. Document the Aggressive preset specifically for users utilizing free API keys [USER_GUIDE.md, README.md].

### 4. Voice Anchor Budgeting
Character card dialogue examples provide essential stylistic guidance but occupy significant context space [DATA_GUIDE.md, USER_GUIDE.md].
* **Implementation:** Only inject a character's full example dialogue blocks on Turn 0 of a session, or if the character has not spoken in the last 4 turns [DATA_GUIDE.md, USER_GUIDE.md]. On normal turns, compress their speaking style instructions to a single-line voice anchor [DATA_GUIDE.md].

### 5. Accurate Token Counting with Soft Fallback
Using character counts (`len(text) // 4`) causes inaccurate budgeting when payloads contain complex JSON structures, syntax brackets, or non-English text [USER_GUIDE.md].
* **Implementation:** Integrate `tiktoken` using the standard `cl100k_base` encoding to accurately measure context budgets before dispatching prompts to the API.
* **Fail-Safe (Dependency Protection):** To ensure the application remains portable and functional even on platforms where binary packages fail to compile:
  ```python
  try:
      import tiktoken
      _has_tiktoken = True
  except ImportError:
      _has_tiktoken = False

  def estimate_tokens(text: str) -> int:
      if _has_tiktoken:
          # Use precise tiktoken counting
          ...
      else:
          # Graceful fallback to character-count estimation
          return len(text) // 4
  ```

---

## Phase 2 — Provider-Specific Prompt Caching
*Once the prompt is structurally separated into a clean static prefix and a dynamic suffix, integrate native caching APIs to reduce latency and token billing on supported cloud providers.*

### 1. Unified Router Payload Split
Modify the internal LLM routers to accept structured, split prompt payloads instead of single unified strings.
* **Payload Structure:** Accept the prompt in distinct structural segments:
  * `system_stable`: The system directives, static world lore, and unmutated character sheets [DATA_GUIDE.md, USER_GUIDE.md].
  * `messages`: The dynamic history tail, current vitals (HP, Guts, dynamic inventory), and active user message [DATA_GUIDE.md, USER_GUIDE.md].

### 2. Anthropic (Claude) Integration
Enable explicit, manual caching instructions [USER_GUIDE.md].
* **Execution:** Structure the system payload as an array of content blocks [USER_GUIDE.md]. Insert the `"cache_control": {"type": "ephemeral"}` parameter on the final block of the `system_stable` array [USER_GUIDE.md].
* **User Warning:** Document the ~5-minute TTL (Time-To-Live) window in the UI [USER_GUIDE.md]. Players who wait longer than 5 minutes to reply will experience a cache miss and pay full write costs to rebuild the prefix cache.

### 3. OpenAI Cache Alignment
Enable implicit caching on compatible models [USER_GUIDE.md].
* **Execution:** Ensure that absolutely no dynamic data points (such as current world clock, shifting weather, or fluctuating HP values) are placed inside the system prompt block [USER_GUIDE.md]. Keep the system prefix 100% identical down to characters and newlines across subsequent turns to trigger automatic prefix caching.

### 4. Cache Telemetry
Expose caching performance to users [USER_GUIDE.md].
* **Execution:** Parse `cache_read_tokens` and `cache_creation_tokens` from provider metadata responses [USER_GUIDE.md]. Write these values to the turn diagnostics file on disk and render them in the diagnostics drawer so users can monitor their real-world cache efficiency [DATA_GUIDE.md, USER_GUIDE.md].

---

## Phase 3 — Deterministic "Memory-Heavy" Simulation
*Leverage the underlying database to manage absolute state, keeping the language model's prompt footprint lightweight and reliable.*

### 1. Database-Authoritative Vitals
Do not rely on the narrator to remember stats, statuses, or items [USER_GUIDE.md].
* **Execution:** The current state of a character (HP, active status effects, and inventory quantities) is read directly from SQLite on each turn [DATA_GUIDE.md, USER_GUIDE.md]. 
* **Rule Enforcement:** The narrator is explicitly instructed never to invent or assume a character is carrying an item unless it is explicitly present in the injected inventory list [DATA_GUIDE.md]. When an item is discarded or lost via slash command, it is deleted from the database, instantly removing it from the narrator's sight [USER_GUIDE.md].

### 2. Analyst Feedback Safety Net
The Analyst stage processes narrative output and translates it into database state changes [USER_GUIDE.md, Glossary].
* **Downside:** If the Analyst misinterprets creative writing or figurative language, it may write incorrect state changes to the SQLite database (e.g., treating a stylistic description of exhaustion as a permanent stun condition).
* **Mitigation (User Override Interface):** Ensure the UI features a clear correction interface (integrated directly into the vitals drawer under God mode) [USER_GUIDE.md, Glossary]. This interface must:
  * Display a log of the Analyst's state changes from the most recent turn.
  * Provide simple buttons to revert, delete, or manually edit any state change before the player submits their next message [USER_GUIDE.md].

### 3. SQLite FTS5 Memory Slices
Avoid stuffing historical summaries into the prompt [USER_GUIDE.md].
* **Execution:** Leverage SQLite's built-in FTS5 (Full-Text Search) engine to index the complete history of the session [README.md, Glossary].
* **Usage:** When a turn occurs, query the database for historical turns that semantically or lexically match the current turn's keywords [USER_GUIDE.md]. Retrieve and inject only the specific matching historical sentences as brief, highly relevant context snippets, keeping the overall prompt lean [USER_GUIDE.md].