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
| `tests/conftest.py` | Shared fixtures (in-memory DB, mocks) |
| `scripts/audit_legacy_surface.py` | Hygiene: legacy aliases / test-only modules |
| `scripts/audit_integration.py` | Integration audit harness (see historical `AUDIT_REPORT.md`) |

There is no longer a four-file suite (`test_units` / `test_integration` /
`test_consistency` / `bench_memory` as the whole world). Prefer filename
prefixes and markers over inventing a parallel suite map.

## Notes for agents

- Prefer targeted modules while iterating (`pytest tests/test_analyst_strict.py`).
- After structural moves, keep `pytest tests -m "not live"` green.
- Live scripts under `scripts/live_*.py` are probes, not the default CI path.
