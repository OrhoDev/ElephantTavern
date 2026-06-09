# ElephantTavern

**Simulation-first RP engine** — HP, inventory, techniques, and world rules live in structured state, not in whatever the model remembers. Import a SillyTavern card and chat one-on-one in minutes, or deploy a world pack when you want full mechanics.

📖 **[User guide](docs/USER_GUIDE.md)** · 🧪 **[Beta invite templates](docs/BETA_INVITE.md)** · 📁 **[Data layout](docs/DATA_GUIDE.md)**

<!-- Screenshot: add docs/assets/home-import.png then uncomment -->
<!-- ![Home — import a character card](docs/assets/home-import.png) -->

---

## Quick start

1. **Prerequisites:** Python 3.10+, Node.js 18+, a [Groq API key](https://console.groq.com) (or local Ollama only).
2. **Install** (from repo root):

   ```bash
   python -m venv .venv
   # Windows: .\.venv\Scripts\Activate.ps1  |  macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   npm run setup
   cp .env.example .env   # set GROQ_API_KEY
   ```

3. **Run:** `npm start` → open the app in your browser.
4. **First chat:** import a SillyTavern PNG/JSON or describe a character on the home screen. World deploy is under **Worlds** (advanced).

---

## What it does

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

**Scope:** A **narrow engine** — world JSON + kernel + narrator, best for mechanics-heavy scenes. For casual character chat, use **character DM** (card import path).

**Stack:** FastAPI + Python state kernel, Groq or local Ollama for language, optional Ollama embeddings for RAG, React UI.

## Extensions (post-launch)

There is **no plugin or extension API** before public launch. Customization today:

- **World packs** — `worlds/<id>/` JSON (characters, techniques, rules, lore)
- **Card import** — SillyTavern PNG/JSON into the global library
- **Studio** — in-app authoring for worlds and characters

A formal extension surface (hooks, third-party modules) is planned **after** the core import → chat → world-deploy loop is stable. See [roadmap.md](roadmap.md).

## Token saving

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
| `docs/` | User guide, beta kit, data reference |

## Git hygiene

Do not commit `node_modules/`, `frontend/dist/`, or personal **`saves/`**. `.env` is ignored; use `.env.example` as template.
