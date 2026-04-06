# ElephantTavern

## What this project is actually for

General-purpose chat UIs (including SillyTavern) optimize for **maximum flexibility**: any template, any card format, huge lore injection, regex surgery on model output. That flexibility is a strength — and it makes **mechanics** and **ground truth** easy to lose in prose.

**ElephantTavern picks one wedge and tries to be excellent at it:**

### Authoritative simulation state (the “hard” part)

**Rules live in Python, not in whatever the model last wrote.** HP, resources, technique permissions, cooldowns, status effects, per-character **inventory** (see `engine/inventory.py`; player commands `/give`, `/take`, `/inv`), and other slash commands (`/damage`, `/spawn`, …) are resolved against structured data in `engine/` and `worlds/<world>/`. The LLM **narrates inside those boundaries** — it does not silently become the save file.

That is technically distinctive: you get **rejections that are real** (`ACCESS DENIED` for wrong technique / cost / cooldown), **deterministic math**, and **no dependency on regex to recover HP from a paragraph**.

### Inspectable context (portfolio-grade)

The **Systems** view and turn diagnostics expose **what was injected** (retrieval hits, dialogue-bank picks, NPC JSON plan, prompt slices). You can show a reviewer *exactly* how context was assembled — harder to claim with a purely string-append lorebook.

### Permission-aware retrieval (optional but sharp)

When Ollama embeddings are available, **hybrid RAG** ranks techniques and world rules, then **gates** technique snippets so only abilities the active character may use enter the prompt. That mixes modern retrieval with **game-law enforcement** — not “dump every lore entry that matched a keyword.”

### SQLite sessions + searchable turns

Autosaves use **SQLite** (`saves/sessions.db`, WAL mode): a **single DB transaction** per save instead of rewriting a large JSON document on every message (fewer “rapid save” corruption windows). Each turn’s user line + narration is also stored for **FTS5 full-text search** — try **`GET /api/sessions/search?q=your+query`** (handy for long campaigns). Legacy `saves/*.json` files are **imported once** on API startup if they are not already in the DB.

### Cache-friendlier prompt layout

The narration **user** message is ordered so **slow-moving context comes first** (world rules, cast, mechanics), and **high-churn content is last** (`<history>`, then `<turn_frame>` with the current input and directives). That reduces the “inject lore in the **middle** of the transcript every turn” pattern that blows **prefix / KV cache** reuse on local stacks.

### `/good` and `/bad` — preference loop (**not** training)

After a normal narration turn, **`/good`** stores that output as something to **lean toward** for this world; **`/bad`** stores text to **steer away from** (optional note after the command). Entries are injected as a short **`<player_feedback>`** block in later prompts. This is **runtime prompt steering** — **not** model fine-tuning — cheap, reversible, and visible in diagnostics.

---

**Honest scope:** This is **not** trying to beat SillyTavern on extensions, provider count, PNG cards, or multimedia. It is a **narrow engine**: world JSON + kernel + narrator, best for **mechanics-heavy scenes** where you want the machine to enforce the game.

**Stack in one line:** FastAPI + Python state kernel, Groq or local Ollama for language, optional Ollama embeddings for RAG, React UI (panels / plain text / diagnostics).

## Prerequisites

- **Python 3.10+**
- **Node.js 18+** (for the Vite UI)
- A **Groq API key** ([console.groq.com](https://console.groq.com)) — used by default for chat

## One-time setup

From the repository root:

1. **Virtual environment (recommended)**

   ```bash
   python -m venv .venv
   ```

   Activate it:

   - **Windows (PowerShell):** `.\.venv\Scripts\Activate.ps1`
   - **Windows (cmd):** `.venv\Scripts\activate.bat`
   - **macOS / Linux:** `source .venv/bin/activate`

2. **Python dependencies**

   ```bash
   pip install -r requirements.txt
   ```

3. **JavaScript dependencies**

   ```bash
   npm run setup
   ```

   (Same as `npm install` at the root and inside `frontend/`.)

4. **Environment**

   Copy `.env.example` to `.env` and set `GROQ_API_KEY`. The API loads this via `python-dotenv`.

## Run

```bash
npm start
```

This runs the FastAPI server on **http://127.0.0.1:8000** and the Vite dev UI (URL printed in the terminal, usually **http://127.0.0.1:5173**).

In the app, use the **setup hub**: **New run** to start a session, **Worlds & cast** to edit bundled worlds, **Saved sessions** to load or import saves.

### Saving tokens (free-tier APIs)

Under **New run → Advanced → Token budget**, choose **Moderate** or **Aggressive** to shrink prompts and cap completion length. **Aggressive** also skips the separate pre-turn **validation** LLM call (one fewer request per turn); combat/technique checks in Python still apply.

You can also set defaults in a world’s `config.json` under `system_runtime.token_economy`, for example:

```json
"system_runtime": {
  "enable_compactor": true,
  "token_economy": {
    "preset": "moderate",
    "skip_validation_llm": false
  }
}
```

Optional keys override the preset (same names as in `engine/context.py` → `TOKEN_ECONOMY_PRESETS`). The UI preset passed at session start overrides `preset` from the file for that run only.

## Optional

- **RAG / embeddings:** install [Ollama](https://ollama.com), then `ollama pull nomic-embed-text`. Retrieval is used when the stack can reach Ollama; the app stays usable if it cannot.
- **Local narration (no Groq):** e.g. `ollama pull qwen2.5:7b` and select the local inference path in the UI where offered; model name is configurable in `engine/engine_local.py`.
- **Background music:** the HUD can load tracks from `http://127.0.0.1:8080/worlds/<world>/tracks/...`. From the repo root, in a second terminal:

  ```bash
  npx --yes serve -l 8080 .
  ```

  If you skip this, audio may fail silently or stay muted — gameplay does not depend on it.

## Project layout

| Path | Role |
|------|------|
| `api.py` | FastAPI routes and session lifecycle |
| `engine/` | Turns, prompts, RAG, dialogue bank, state |
| `worlds/<world>/` | World JSON, characters, techniques, rules, tracks |
| `frontend/` | React + Vite UI |

## Git hygiene

Do not commit `node_modules/`, `frontend/dist/`, or personal **`saves/`**. `.env` is ignored; use `.env.example` as the template only.
