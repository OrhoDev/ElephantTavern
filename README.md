# ElephantTavern

## Purpose

General-purpose chat UIs optimize for maximum flexibility. ElephantTavern focuses on authoritative simulation state and inspectable context.

### Authoritative simulation state

**Rules live in Python, not in model output.** HP, resources, technique permissions, cooldowns, status effects, inventory, and slash commands are resolved against structured data.

### Inspectable context

The **Systems** view and turn diagnostics expose injected content.

### Permission-aware retrieval

When Ollama embeddings are available, **hybrid RAG** ranks techniques and world rules, then **gates** technique snippets.

### SQLite sessions + searchable turns

Autosaves use **SQLite** with a single DB transaction per save. Each turn is stored for **FTS5 full-text search**.

### Cache-friendlier prompt layout

The narration orders slow-moving context first and high-churn content last.

### `/good` and `/bad` — preference loop

**`/good`** stores output to lean toward for this world; **`/bad`** stores text to steer away from.

---

**Scope:** This is a **narrow engine**: world JSON + kernel + narrator, best for mechanics-heavy scenes.

**Stack:** FastAPI + Python state kernel, Groq or local Ollama for language, optional Ollama embeddings for RAG, React UI.

## Prerequisites

- **Python 3.10+**
- **Node.js 18+**
- A **Groq API key** ([console.groq.com](https://console.groq.com))

## Setup

From the repository root:

1. **Virtual environment**

   ```bash
   python -m venv .venv
   ```

   Activate it:

   - **Windows (PowerShell):** `\.venv\Scripts\Activate.ps1`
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

4. **Environment**

   Copy `.env.example` to `.env` and set `GROQ_API_KEY`.

## Run

```bash
npm start
```

### Token saving

Under **New run → Advanced → Token budget**, choose **Moderate** or **Aggressive**.

You can also set defaults in a world's `config.json` under `system_runtime.token_economy`:

```json
"system_runtime": {
  "enable_compactor": true,
  "token_economy": {
    "preset": "moderate",
    "skip_validation_llm": false
  }
}
```

## Optional

- **RAG / embeddings:** install [Ollama](https://ollama.com), then `ollama pull nomic-embed-text`.
- **Local narration:** e.g. `ollama pull qwen2.5:7b` and select local inference in the UI.
- **Background music:** The HUD can load tracks from `http://127.0.0.1:8080/worlds/<world>/tracks/`.

## Project layout

| Path | Role |
|------|------|
| `api.py` | FastAPI routes and session lifecycle |
| `engine/` | Turns, prompts, RAG, dialogue bank, state |
| `worlds/<world>/` | World JSON, characters, techniques, rules, tracks |
| `frontend/` | React + Vite UI |

## Git hygiene

Do not commit `node_modules/`, `frontend/dist/`, or personal **`saves/`**. `.env` is ignored; use `.env.example` as template.
