# Backend tests

Flat `tests/test_*.py` suite plus offline gauntlets. Domain is usually encoded
in the filename prefix (`test_analyst_*`, `test_memory_*`, `test_presence_*`,
`test_narration_*`, …). See [`docs/architecture/MODULE_MAP.md`](../docs/architecture/MODULE_MAP.md)
for what those domains mean in production code.

## Run

```bash
# Default: skip live provider calls
pytest tests -m "not live"

# Offline hard systems gauntlets
pytest tests/gauntlets -m gauntlet

# The whole app over HTTP, against a mock model (no key needed)
pytest tests/e2e

# Live LLM (requires keys + RUN_LIVE_LLM=1)
pytest tests -m live
```

Markers are defined in root `pytest.ini`:

| Marker | Meaning |
|--------|---------|
| `live` | Calls a live LLM provider; skipped unless `RUN_LIVE_LLM=1` |
| `slow` | Heavy embedding / long fixtures |
| `gauntlet` | Offline hard systems probes under `tests/gauntlets/` |

## Layout

| Path | Role |
|------|------|
| `tests/test_*.py` | Unit and mocked integration tests |
| `tests/gauntlets/` | Offline hard gauntlets (memory, combat, firewall, …) |
| `tests/e2e/` | The real server on a throwaway data folder, driven over HTTP: setup, Talk, Play, drafts, rewind, restart, model failures |
| `tests/helpers/` | Shared builders/stubs (import these; do not import sibling `test_*.py`) |
| `tests/conftest.py` | Shared fixtures (in-memory DB, mocks) |
| `scripts/` | Audits, `dev_api`, release drafts — see [`scripts/README.md`](../scripts/README.md) |

## Mock model

`tests/helpers/mock_model.py` is a small HTTP server that speaks the Ollama and
OpenAI-compatible protocols. It is not part of the app and does not appear in Setup.
Tests set `mock.narrate` for the next reply and `mock.fault` for a failure (`error`,
`malformed`, `drop`, `stall`). To click through the app by hand without a real model:

```bash
python -m tests.helpers.mock_model --port 1234
```

Then choose the server on port 1234 in Setup.

## File format

- One-line module docstring stating the domain/purpose
- `def test_*` + pytest fixtures (no `unittest.TestCase`)
- No `if __name__ == "__main__"`
- Correct markers only; gauntlets live under `tests/gauntlets/` with the `gauntlet` mark
- Domain filename prefix — no sprint/remediation/leftover bag names
- Shared stubs from `tests.helpers.*`, never from sibling test modules

Local soak/live probes under `scripts/` stay gitignored; pytest is what contributors run.

## Notes for agents

- Prefer targeted modules while iterating (`pytest tests/test_analyst_strict.py`).
- After structural moves, keep `pytest tests -m "not live"` green.
- Live scripts under `scripts/_*.py` and the other gitignored lab scripts are probes, not the default CI path.
