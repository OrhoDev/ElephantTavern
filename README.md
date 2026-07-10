# ElephantTavern

ElephantTavern is a self-hosted AI roleplay simulation engine. It is **not** a chat frontend. Its core design principle is:
> **Narration quality from the LLM. Simulation truth from the database.**

Where conventional chat frontends dump everything into one large context window and hope the LLM remembers, ElephantTavern parses the text, extracts the truth, saves it in a local SQLite database, and strictly enforces physical rules, combat math, and inventory before the LLM ever sees the prompt.

## Features

* **Authoritative Database:** HP, Energy, Inventory, and Relationships are tracked in a deterministic SQLite graph.
* **Multi-LLM Pipeline:** Separate LLM tasks for Refereeing (validating actions), Intent (NPC planning), Narration (writing the prose), and Analyst (extracting facts post-turn).
* **Technique Enforcement:** Players cannot invent spells or attacks. Moves are validated against known world `techniques.json` and cooldown timers.
* **Character DM Sandbox:** A distinct, lore-only mode for 1-on-1 chats where facts accumulate locally without affecting the shared global state.
* **RAG & Memory Lanes:** Context is dynamically retrieved from NCE (Narrative Context Engine), episodic session memory, and world libraries.
* **Flexible Routing:** Connect to OpenAI, Anthropic, Groq, Gemini, or local Ollama instances. Assign different tasks to different models (e.g., fast groq-llama for Referee, heavy Claude 3.5 Sonnet for Narration).

## Installation

### Prerequisites
* Python 3.10+
* Node.js (for the React frontend)
* An API Key for your LLM of choice (OpenAI, Anthropic, Groq, or Gemini), OR a local Ollama instance.

### Backend Setup
1. Clone the repository.
2. Create a virtual environment: `python -m venv venv`
3. Activate the virtual environment.
4. Install requirements (assuming a `requirements.txt` exists): `pip install -r requirements.txt`
5. Create a `.env` file in the root directory with your API keys:
   ```env
   OPENAI_API_KEY=sk-...
   ANTHROPIC_API_KEY=sk-...
   ```
6. Run the FastAPI server: `uvicorn api:app --reload` (Runs on `localhost:8000`)

### Frontend Setup
1. Navigate to the `frontend` directory.
2. Install dependencies: `npm install`
3. Start the dev server: `npm run dev` (Runs on `localhost:5173`)

## Documentation

For full guides on playing, configuring, and extending ElephantTavern:
* **[User Guide](docs/USER_GUIDE.md)**: How to play, use commands, and understand the interface.
* **[Authoring Guide](docs/AUTHORING_GUIDE.md)**: How to write character cards, worlds, and techniques.
* **[Backend Architecture](docs/BACKEND_ARCHITECTURE.md)**: Full engine reference — turn pipeline, LLM routing, SQLite memory graph, retrieval lanes, combat math, API (no UI).
* **[System Architecture](docs/SYSTEM_ARCHITECTURE.md)**: Extended reference including prompt injection detail and wiring status.
* **[Technical Guide](docs/TECHNICAL_GUIDE.md)**: Shorter debugging map for the pipeline and analyst.
* **[Audit Report](AUDIT_REPORT.md)**: Recent security and architecture audit details.

## Recent Audits

A comprehensive audit was performed identifying several architectural gaps (like concurrent database writes and missing SQLite constraints). See the [Bug Report](BUG_REPORT.md) and [Remediation Plan](REMEDIATION_PLAN.md) for details on immediate codebase priorities.

## License

*(Insert License Here)*
