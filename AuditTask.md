# ElephanTavern — Deep Backend Audit

Read the entire backend codebase before writing anything. Do not make any changes. This is a read-only audit pass. The output is a report and a set of actionable fix prompts.

---

## What This Audit Covers

1. Code quality — architecture, patterns, technical debt
2. Feature completeness — what is built vs what should exist
3. Performance — speed, token usage, DB query efficiency
4. Competitive positioning — how the implementation holds up against what similar tools do

Work through each section in order. Collect real data and line numbers — do not generalize or estimate. Every finding must reference the specific file and line it came from.

---

## Section 1 — Codebase Inventory

Before analyzing anything, map what exists.

Produce a structured inventory:

```
Files and line counts
  List every .py file in the backend, its line count, and one sentence describing its purpose.

Entry points
  What starts the server? What is the main FastAPI app object?
  What routers exist and what path prefixes do they own?

Database
  What ORM or query layer is used (raw SQLite, SQLAlchemy, custom)?
  How many tables exist? List them with their column counts.
  Are there migrations? If so, what tool?

External dependencies (requirements.txt or pyproject.toml)
  List every dependency, its version, and whether it is used in production code,
  test code, or both.

LLM integration
  Which providers are integrated (Anthropic, OpenAI, Ollama, other)?
  How many files make LLM calls?
  Is there a single unified LLM client or multiple scattered integrations?
```

---

## Section 2 — Code Quality Audit

### Architecture

Answer each question with evidence (file + line):

- Is there a clear separation between route handlers, business logic, and data access? Or is logic mixed into route handlers?
- Are there God objects or God modules — single files doing too many unrelated things?
- Is there a consistent pattern for error handling across routes, or is it ad-hoc per file?
- Are there circular imports or unusual import patterns?
- Is configuration (API keys, URLs, constants) centralized or scattered across files?
- Is there a consistent pattern for async vs sync code, or is it mixed inconsistently?

### Code Smells — count and locate each

For each category, list every occurrence with file and line number:

- `TODO`, `FIXME`, `HACK`, `XXX` comments
- Bare `except:` or `except Exception:` with no specific handling
- Functions longer than 50 lines
- Files longer than 300 lines
- Hardcoded strings that should be constants or config values (URLs, model names, magic numbers)
- Duplicate logic — the same operation implemented more than once in different places
- Dead code — functions or classes defined but never called
- Print statements or debug logging left in production paths

### Dependencies

- Are any dependencies outdated by more than one major version?
- Are any dependencies imported but not used?
- Are there security-relevant packages (auth, crypto, file handling) and if so are they used correctly?

---

## Section 3 — Feature Completeness Audit

Map every feature against its implementation state. For each item, report: Fully implemented / Partially implemented / Stub only / Missing entirely.

### Core Pipeline

| Feature | Status | Notes |
|---|---|---|
| Architect pipeline (seed → DB) | ? | |
| Analyst pipeline (message → extractions) | ? | |
| Classifier stage (is message state-relevant?) | ? | |
| Extractor stage (structured extraction) | ? | |
| Contradiction validator | ? | |
| Extraction commit with provenance | ? | |
| Injection layer / prompt builder | ? | |
| KV-cache-aware static prefix ordering | ? | |
| Token budget enforcement on injection | ? | |
| Narrator call | ? | |
| Post-response contradiction gate | ? | |

### State Layer

| Feature | Status | Notes |
|---|---|---|
| Entity CRUD | ? | |
| Attribute storage with supersession | ? | |
| Relations / knowledge graph | ? | |
| NPC agendas | ? | |
| NPC voice fingerprints | ? | |
| Relationship memos | ? | |
| Scene summaries | ? | |
| World clock | ? | |
| Event log (append-only) | ? | |
| Snapshots / save system | ? | |
| Session chronicle generation | ? | |

### API Surface

| Feature | Status | Notes |
|---|---|---|
| World CRUD endpoints | ? | |
| Character CRUD endpoints | ? | |
| Session management endpoints | ? | |
| Chat / message endpoint | ? | |
| Analyst trigger endpoint | ? | |
| State override endpoints (direct DB edit) | ? | |
| Snapshot endpoints | ? | |
| Benchmark / eval endpoints | ? | |

### Multi-model Routing

| Feature | Status | Notes |
|---|---|---|
| Anthropic integration | ? | |
| OpenAI integration | ? | |
| Ollama integration | ? | |
| Model routing by task (cheap for Analyst, best for Narrator) | ? | |
| Graceful fallback if model unavailable | ? | |

---

## Section 4 — Performance Audit

### Database

Run or simulate the following queries and report execution time and query plan:

1. Get all current attributes for a given entity (the most common read path)
2. Get all active relations involving a given entity
3. Get the last 10 events for a session
4. Full-text search across all events for a keyword
5. Get all active agendas ordered by priority

For each query, report:
- Is there an index covering this query?
- What is the estimated row scan count?
- Is the query using `SELECT *` when specific columns would suffice?
- Are there N+1 patterns — queries inside loops?

Flag any query that would degrade significantly at scale (10,000+ events, 100+ entities).

### LLM Call Efficiency

For each LLM integration point:

- What model is being called?
- Is the call async or blocking?
- Is there any retry logic? What is the backoff strategy?
- Is the prompt being built fresh every time or is any part cached?
- What is the approximate token count of the system prompt / static prefix?
- Are multiple LLM calls being made sequentially that could be parallelized?

### API Response Times

Identify the slowest endpoints by analyzing the code path:

- Which endpoints make synchronous LLM calls that block the response?
- Which endpoints make multiple DB queries that could be batched?
- Is there any caching layer (in-memory, Redis, etc.)?
- Are file I/O operations blocking the event loop?

---

## Section 5 — Competitive Comparison

Based on what is actually implemented (not planned), compare ElephanTavern's backend to the known architecture of these competitors.

### SillyTavern
SillyTavern is a Node.js frontend with no persistent backend state. It uses:
- Vector RAG via local chromadb or similar
- No structured state layer — all "memory" is text retrieval
- No extraction pipeline — facts are retrieved, not stored
- No contradiction detection

For each point, state whether ElephanTavern's current implementation is ahead, behind, or equivalent, with evidence.

### Mem0 / Letta (the technical standard for AI memory)
These systems use:
- Graph-augmented memory with entity extraction
- Self-editing memory (the AI can modify its own memory store)
- Persistent state across sessions via structured storage
- Benchmark accuracy: 30-45% recall under pressure (from LOCOMO/LongMemEval research)

For each point, state where ElephanTavern stands with evidence from the actual codebase.

### The key claim to verify
ElephanTavern's core claim is: "tracked facts are never forgotten because they are database rows, not retrieved text."

Verify this claim against the actual implementation:
- Are hard facts (inventory, health, location) actually stored as structured rows and injected deterministically?
- Or are they going through a retrieval step that introduces probabilistic failure?
- Is there any path where a tracked fact could fail to be injected into a prompt even though it exists in the DB?

State clearly: is the core claim currently true, partially true, or aspirational?

---

## Section 6 — Security & Reliability

Flag any of the following if present:

- API keys or secrets hardcoded in source files
- No input validation on user-facing endpoints
- SQL injection risk (string interpolation in queries)
- No rate limiting on LLM call endpoints
- File upload handling without sanitization
- No authentication on any endpoint that modifies state
- Missing error handling on DB writes (what happens if a write fails mid-pipeline?)
- No transaction wrapping on multi-step DB operations (Analyst commit should be atomic)

---

## Output Format

Produce two documents:

### Document 1 — `audit_report.md`

Structured report covering all six sections above. For every finding:
- Severity: `critical` / `high` / `medium` / `low` / `info`
- File and line number
- What the problem is
- Why it matters

End with a summary scorecard:

```
ELEPHANTAVERN BACKEND AUDIT SCORECARD
──────────────────────────────────────
Architecture clarity:        [1-10]
Error handling:              [1-10]
Feature completeness:        [1-10] (X of Y features implemented)
DB query efficiency:         [1-10]
LLM call efficiency:         [1-10]
Core claim verified:         [Yes / Partially / No]
Competitive position:        [Ahead / Equivalent / Behind] vs SillyTavern
                             [Ahead / Equivalent / Behind] vs Mem0/Letta
Critical issues found:       [N]
High issues found:           [N]
Overall backend health:      [1-10]
```

### Document 2 — `fix_prompts.md`

One focused prompt per critical or high severity issue found. Each prompt should:
- Be self-contained — an AI coding agent with codebase access can execute it immediately
- Reference the specific file(s) and line(s) to change
- Not require changes outside its stated scope
- Include a verification step ("after this change, X should be true")

Order the prompts by: critical issues first, then high, then medium. Within each severity, order by implementation effort (smallest first).

---

## Rules

- Do not make any changes to any file during this audit
- Do not infer or assume — only report what you can verify by reading the code
- If something is ambiguous, say so explicitly rather than guessing
- Every claim in the report must cite a specific file and line number
- If a section cannot be completed because the relevant code does not exist, say "not implemented" rather than skipping the section