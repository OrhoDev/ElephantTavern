# Scripts

Small tools for contributors and maintainers. The product does not need these at runtime.

## Day to day

| Script | Use |
|--------|-----|
| `start.py` | Source play: venv, packages, shipped UI, embedder, desktop launch |
| `dev_api.py` | API process for `npm start` / local desktop |
| `rebuild_app_icons.py` | Rebuild `favicon.ico` / `icon.ico` from `frontend/public/icon.png` |

```bash
python scripts/rebuild_app_icons.py
```

## Release

| Script | Use |
|--------|-----|
| `ship_checklist.py` | Pre-publish sanity (version, remote name, icons, installer, junk) |
| `draft_release_notes.py` | Draft launch-post paste material. The release page itself comes from `docs/release/vX.Y.Z.md` |
| `rerun_unacquired_jobs.py` | Retry a Release desktop run whose job GitHub cancelled before assigning a runner |

```bash
python scripts/ship_checklist.py
python scripts/draft_release_notes.py
```

## Audits and hygiene

| Script | Use |
|--------|-----|
| `audit_legacy_surface.py` | Legacy aliases / test-only modules |
| `audit_integration.py` | Integration audit harness |
| `audit_config_surface.py` | Config surface probe |
| `audit_import_names.py` | Every first-party import resolves (runs in CI) |
| `audit_unused_imports.py` / `audit_unused_functions.py` | Dead code probes |
| `clean_corrupt_memory.py` | Repair corrupt memory DB rows |
| `repair_world_catalog_links.py` | World catalog link repair |
| `dump_role_prompts.py` | Dump role prompts for inspection |
| `db_stress_probe.py` | Memory/DB stress probe |
| `probe_groq_limits.py` | Provider limit probe |

## Local-only lab (not in git)

Soak sims, live gauntlets, and one-off playtests stay on disk via `.gitignore`
(see the “Local QA, sims, and gauntlets” block). Run them from your machine; do
not commit outputs under `logs/`, `docs/qa/*.json` dumps you regenerate, or
`prompt_dump/`.

Pytest is the default lab entry point — see [`tests/README.md`](../tests/README.md).
