# ElephantTavern

**ElephantTavern** is a memory-forward narrative engine: Groq or local Ollama for narration, a deterministic Python kernel for HP/CE/commands, optional **hybrid RAG** (Ollama embeddings), and an ensemble **dialogue bank** for multi-character scenes. The UI supports manga-style **panels**, **regular** text mode, and a **systems** diagnostics view.

## Quick start

1. **Python 3.10+** — install deps (from repo root):

   ```bash
   pip install fastapi uvicorn requests pyyaml
   ```

   Add any other imports your `api.py` / `engine` need if the server errors on startup.

2. **Node** — root scripts use `concurrently`; frontend uses Vite:

   ```bash
   npm install
   cd frontend && npm install && cd ..
   ```

3. **Run** (API + UI):

   ```bash
   npm run start
   ```

   Open the URL Vite prints (typically `http://127.0.0.1:5173`). The API expects `http://127.0.0.1:8000`.

4. **Optional — RAG / embeddings:** run [Ollama](https://ollama.com) and `ollama pull nomic-embed-text`. **Local narration:** `ollama pull qwen2.5:7b` (or change the model in `engine/engine_local.py`).

5. **Groq:** set your API key in environment (e.g. `.env` — see `engine` / Groq client usage in-repo).

## Project layout (short)

- `api.py` — FastAPI session and routes  
- `engine/` — turns, prompts, RAG, dialogue bank, state  
- `worlds/<world>/` — config, characters, techniques, rules, tracks, saves (local)  
- `frontend/` — React UI  

## Git hygiene

Do **not** commit `node_modules/`, build `dist/`, or personal **`saves/*.json`**. The repo `.gitignore` should exclude them; if history already tracked these, remove them from the index with `git rm -r --cached …` (files stay on disk) and commit.

If you rename GitHub repository to **ElephantTavern**, update `package.json` `repository` / `homepage` to match.
