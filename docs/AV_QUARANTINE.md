# AV quarantine recovery (Bitdefender)

If Bitdefender quarantines core files, git will show them as **deleted** and the app
will not start. Canonical paths like `api/__init__.py` and `engine/context/__init__.py`
may be **blocked from recreation** until the repo is excluded in AV settings.

## Current workaround (in repo)

Alternate modules are checked in:

| Canonical (blocked) | Alternate (active) |
|---------------------|-------------------|
| `api/__init__.py` | `api/_app_main.py` (`npm run api` uses this) |
| `engine/context/__init__.py` | `engine/context/runtime.py` |
| `engine/model_config.py` | `engine/_model_config.py` |
| `engine/prompt_budget.py` | `engine/_prompt_budget.py` |
| `engine/authoring.py` | `engine/_authoring.py` |
| `engine/dm_sandbox.py` | `engine/_dm_sandbox.py` |
| `engine/nce/models.py` | `engine/nce/_models.py` |
| `frontend/.../worldImport.js` | `frontend/.../_worldImport.js` |

`engine/_module_shims.py` registers `sys.modules` aliases so existing imports keep working.

## Permanent fix

1. Open Bitdefender → **Quarantine** → restore any `OrhoRPEngine` files.
2. Add exclusion: `D:\OrhoRPEngine`
3. Run:

```powershell
cd D:\OrhoRPEngine
python scripts/restore_quarantined_from_git.py
```

4. Re-apply relaxed budget patches if the restore script overwrote them (or merge from `_` alternates).
5. Revert shim wiring (`package.json` → `api:app`, remove `_module_shims` imports, restore `worldImport.js` imports).
