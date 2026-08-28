# ElephantTavern

ElephantTavern is a self-hosted AI roleplay **simulation** engine. It is **not** a chat frontend. Core design:

> **Narration quality from the LLM. Simulation truth from the database.**

Where conventional chat frontends dump everything into one context window and hope the model remembers, ElephantTavern extracts facts, stores them in local SQLite, and enforces HP, inventory, techniques, and rules before the next prompt is built.

## Quick start (recommended)

**Prerequisites:** Python 3.10+, Node.js 18+, and at least one of: a Groq/OpenAI/Anthropic/Gemini key, or a local [Ollama](https://ollama.com) instance.

**Prefer an installer?** Windows and macOS self-contained builds are documented in [docs/INSTALLER.md](docs/INSTALLER.md). Local Windows: `dist/installer/ElephantTavern-Setup-x64.exe`. macOS DMGs are produced by GitHub Actions (`Release desktop`). Dev workflow below remains the primary path for contributors.

```bash
# 1. Clone
git clone https://github.com/OrhoDev/OrhoRPEngine.git
cd OrhoRPEngine

# 2. Python deps (use a venv)
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 3. Node deps (root + frontend)
npm run setup

# 4. Keys
copy .env.example .env   # Windows
# cp .env.example .env   # macOS/Linux
# Edit .env — at minimum set GROQ_API_KEY (or another provider)

# 5. Run API + UI together
npm start
```

Open **http://localhost:5173**. API listens on **http://127.0.0.1:8000**. On a phone: Settings → **Phone**, same Wi-Fi, scan the QR to **pair**. Keys stay on the PC. Pairing tokens live in a local `pairings.json` (gitignored) on the host — they are not part of the repository. A phone is fine for chatting and sending turns; the full play experience is on the computer running the server. Do not turn Windows Firewall off.

**Fastest first play:** Home → **Crossing Gate** (seeded demo chat), or import a SillyTavern PNG/JSON card for a one-on-one Character DM chat.

**Settings tip:** Settings → Models → **Apply free-tier stack** if you are on Groq / free OpenAI-compat providers.

## Features

* **Authoritative database** — HP, energy, inventory, relationships in a deterministic SQLite graph
* **Multi-stage turn pipeline** — referee → NPC intent → narration → analyst extraction
* **Continuation** — advance the scene without typing filler (“I wait…”)
* **Technique enforcement** — moves validated against world catalogs and cooldowns
* **Character DM sandbox** — 1-on-1 lore chats isolated from shared world state
* **RAG & memory lanes** — NCE lore, episodic memory, technique retrieval
* **Flexible routing** — OpenAI, Anthropic, Groq, Gemini, OpenAI-compatible hosts, Ollama

## Documentation

**Players and authors**

* [User Guide](docs/USER_GUIDE.md) — play, deploy, slash commands, continuation, timeline
* [Installer (Windows / macOS)](docs/INSTALLER.md) — self-contained desktop builds
* [Authoring Guide](docs/AUTHORING_GUIDE.md) — quality rules for worlds, characters, techniques (wiki→content AIs too)
* [Create World Guide](docs/CREATE_WORLD_GUIDE.md) — first world walkthrough
* [World Bundle Reference](docs/WORLD_BUNDLE_REFERENCE.md) — on-disk shapes

**Developers**

* [Architecture](docs/architecture/AGENT_ARCHITECTURE.md) — engine entry point
* [Database and state](docs/architecture/DATABASE_AND_STATE.md)
* [AI interactions](docs/architecture/AI_INTERACTIONS.md)

## License

[MIT](LICENSE)

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
