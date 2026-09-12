# ElephantTavern Devlog & Architecture Notes

This log documents major architectural shifts, design decisions, and system constraints to assist in writing the project whitepaper and maintaining the codebase.

## [2026-09-12] The "Echo Chamber" Resolution & LLM Prompting Mechanics

**The Problem:** 
Smaller instruction-tuned models (e.g., Gemini 3.1 Flash Lite) were duplicating spoken dialogue inside the UI panels. 
The system was using a strict JSON output contract requiring the model to output a flowing `narration` string (with `[[Dn:SpeakerName]]` markers) alongside a separate `dialogue` array containing the quoted text.

Because the model was strictly forbidden from mixing dialogue and prose, its self-attention mechanism fell into an "Echo Chamber." It planned the meaning of a line, output it in the `dialogue` array to satisfy the markup rules, and then repeated the exact same concept as unquoted text inside the `narration` string to satisfy the "write descriptive prose" rule.

**The Solution:**
We fundamentally altered the formatting constraints to favor **natural prose generation over rigid data structuring**.

1. **Gutting the JSON Output Contract:** We removed the strict `{"narration": "...", "dialogue": [...]}` JSON requirement from `engine/context/runtime.py` and `engine/prompts/library.yaml`.
2. **Embracing Legacy Prose Parsing:** We restored the Python backend's reliance on `engine/narration_panels/legacy_prose.py`, a robust regex parser that intelligently splits unstructured novelistic text into dialogue and action panels using proximity attribution (e.g., extracting the speaker from `"No," she said.`).

**Why this matters for the whitepaper:**
This demonstrates a core LLM constraint: hyper-strict formatting laws actively degrade creative generation in smaller models. They lack the parameter density to balance strict syntax with natural story flow. By shifting the formatting burden onto a smarter Python backend parser (letting the LLM write like a normal book), we instantly cured the duplication glitch, eliminated robotic pacing, and restored the high-end literary quality of the simulation.

## [2026-09-12] Time-Skip & Elastic Clock Mechanics

**The Problem:**
The system needed a way to advance time deterministically without locking the LLM into a rigid, atmospheric-breaking minute-by-minute clock.

**The Solution:**
1. **Fuzzy Time:** We inject semantic time bands ("Morning", "Late Night") alongside the raw clock time into the context prompt. This allows the LLM to write atmospheric scenes while keeping a grounded timeline.
2. **Slash Command & Analyst Pipeline:** We implemented a `/pass [1h30m]` slash command that intercepts user input and immediately advances the SQLite world clock. We also updated the background Analyst pipeline (`analyst.py`) with a `TimeSkipChange` schema, enabling the system to naturally deduce when significant time has passed and update the state automatically.
