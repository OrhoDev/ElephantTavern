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

**Honest limitations (June 2026):** Ollama ignores routed model names; episodic event logging has a session-id bug; slash commands may 500 (preflight bug); turn streaming is API-only; ~500 lines of duplicate routes in `api/__init__.py`. See `AUDIT_REPORT.md`.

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

| Doc | Audience |
|-----|----------|
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Players and authors |
| [docs/CREATE_WORLD_GUIDE.md](docs/CREATE_WORLD_GUIDE.md) | Build a world from scratch (step-by-step) |
| [docs/AUTHORING_GUIDE.md](docs/AUTHORING_GUIDE.md) | World/character quality |
| [docs/TECHNICAL_GUIDE.md](docs/TECHNICAL_GUIDE.md) | Debugging and extension |
| [docs/DATA_GUIDE.md](docs/DATA_GUIDE.md) | On-disk formats (field reference) |
| [docs/SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md) | Architecture map (§27 partially stale) |
| [AUDIT_REPORT.md](AUDIT_REPORT.md) | June 2026 audit |
| [BUG_REPORT.md](BUG_REPORT.md) | Tracked bugs |
| [REMEDIATION_PLAN.md](REMEDIATION_PLAN.md) | Fix order |

---

## Architecture (one paragraph)

**FastAPI** exposes `/api/turn` and Studio routes against a single `GAME_SESSION`. **TurnPipeline** runs referee → intent → narrator with **llm_router** fallbacks. **build_prompt** assembles world state, NCE lore, techniques, memory, and dialogue banks. **analyst** commits extracted facts to **memory_store**; **session_store** persists transcripts. **React** (`useChatState`) drives play and Studio editors.

---

## Known limitations

- Ollama hardcodes `qwen2.5:7b` (Settings ignored)
- Memory event log skipped for non-numeric session ids
- Historical turn edit may patch wrong turn
- Analyst revert broken in Vite dev (relative URL)
- NCE activation not fully persistent across reload
- No multi-user auth (local single-player)

---

## License

ISC (see `package.json`).
