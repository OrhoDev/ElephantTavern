# ElephantTavern

**Narration quality from the LLM. Simulation truth from the database.**

ElephantTavern is a self-hosted AI roleplay **simulation engine** - not a SillyTavern-style chat shell. A FastAPI backend owns HP, inventory, techniques, lore retrieval, and session state in SQLite; a React UI provides Home, Play, Studio, and Settings.

---

## What makes it different

| | ElephantTavern | Typical chat UI |
|---|----------------|-----------------|
| State | SQLite + JSON authority | Mostly prompt-only |
| Combat math | Engine + slash commands | Hand-waved in prose |
| Lore | NCE compile + FTS activation | Long system prompt |
| Techniques | BM25 retrieval + permissions | Mention in bio |
| Studio | Worlds, links, rules | Card-focused |

**Known limitations (June 2026):** rewind/branch require per-turn `_runtime` checkpoints in saved turn logs (now persisted); very old saves without runtime blobs cannot rewind lore activation state. See `docs/TECHNICAL_GUIDE.md` for architecture detail.

---

## Requirements

- Python 3.11+
- Node.js 18+
- At least one of: Anthropic, OpenAI, Groq, Gemini, or Ollama

---

## Installation

```bash
git clone https://github.com/OrhoDev/OrhoRPEngine.git
cd OrhoRPEngine
npm run setup
cp .env.example .env
# Edit .env with your keys
npm start
```

- API: http://127.0.0.1:8000  
- UI: http://localhost:5173  

---

## Quick start

1. **Settings** → paste API keys → Test → set **Embeddings** provider.
2. **Studio** → open or create a character.
3. **Home** → Deploy → Launch → play.

---

## Documentation

**New here?** Read in this order:

1. [docs/USER_GUIDE.md](docs/USER_GUIDE.md) — install, play, Studio, slash commands  
2. [docs/CREATE_WORLD_GUIDE.md](docs/CREATE_WORLD_GUIDE.md) — build a world step-by-step (if authoring)  
3. [docs/AUTHORING_GUIDE.md](docs/AUTHORING_GUIDE.md) — quality tips for lore and characters  
4. [docs/PERFECT_WORLD_GUIDE.md](docs/PERFECT_WORLD_GUIDE.md) — full exemplar world (all data filled, NCE-optimized)

| Doc | Audience |
|-----|----------|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Players and authors |
| [docs/CREATE_WORLD_GUIDE.md](docs/CREATE_WORLD_GUIDE.md) | First world from scratch |
| [docs/AUTHORING_GUIDE.md](docs/AUTHORING_GUIDE.md) | World/character quality |
| [docs/DATA_GUIDE.md](docs/DATA_GUIDE.md) | On-disk formats (field reference) |
| [docs/TECHNICAL_GUIDE.md](docs/TECHNICAL_GUIDE.md) | Debugging and extension |
| [docs/PERFECT_WORLD_GUIDE.md](docs/PERFECT_WORLD_GUIDE.md) | Full exemplar world — all data filled, NCE-optimized |
| [docs/WORLD_BUNDLE_REFERENCE.md](docs/WORLD_BUNDLE_REFERENCE.md) | Quick `config.json` / `world.json` shapes |
| [docs/SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md) | Full architecture map |

---

## Architecture (one paragraph)

**FastAPI** exposes `/api/turn` and Studio routes against a single `GAME_SESSION`. **TurnPipeline** runs referee → intent → narrator with **llm_router** fallbacks. **build_prompt** assembles world state, NCE lore, techniques, memory, and dialogue banks. **analyst** commits extracted facts to **memory_store**; **session_store** persists transcripts. **React** (`useChatState`) drives play and Studio editors.

---

## Known limitations

- Very old saves may lack per-turn `_runtime` checkpoints → rewind/branch cannot restore lore activation state on those sessions
- No multi-user auth (local single-player tool)

---

## License

ISC (see `package.json`).
