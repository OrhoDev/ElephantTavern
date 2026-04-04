# ElephantTavern

Narrative RP engine with a **Python state kernel** (HP, commands, scene rules), **Groq** or **local Ollama** for narration, optional **hybrid RAG** when Ollama embeddings are available, and a **dialogue bank** for multi-character scenes. The UI supports manga-style **panels**, plain text mode, and a **systems** diagnostics view.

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
