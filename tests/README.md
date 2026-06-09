# ElephantTavern Backend Testing Suite

This directory contains the comprehensive test suite for the deterministic state layer and Analyst pipeline of the ElephantTavern backend.

## Structure

1. **`test_units.py`**: Pure logic tests. Tests core utilities like confidence routing, valence calculation, and key validation. Fast and requires no DB or LLM.
   - Run: `pytest tests/test_units.py`

2. **`test_integration.py`**: Integration tests using a fresh in-memory SQLite database (`:memory:` via `conftest.py`) and mocked LLM responses. Tests the Analyst pipeline (extraction, validation, contradictions) and the Injection Layer.
   - Run: `pytest tests/test_integration.py`

3. **`test_consistency.py`**: Story consistency judge. Simulates full narrative sessions and uses an LLM-as-judge to verify that the Narrator's output logically matches the deterministic DB state.
   - Run: `pytest tests/test_consistency.py`

4. **`bench_memory.py`**: The Analyst accuracy benchmark. Measures the system's core claim: tracked facts are never forgotten regardless of conversational pressure. Uses the REAL LLM pipeline.
   - Run short: `python tests/bench_memory.py --short`
   - Run full: `python tests/bench_memory.py --full`
   - Outputs to terminal and `memory_perf_report.md`.

## Important Refactor Notes

Some components in the main codebase are currently missing or tightly coupled. Refer to the `## Refactor Notes` section at the bottom of `test_integration.py` for a list of missing APIs (like the Architect string-seed setup and the Snapshot system) that need to be built.
