# Owner's manual

How to run, test, release, back up and repair ElephantTavern. Commands run from the repo root.

| I want to… | Go to |
|---|---|
| Run it | [Run](#run) |
| Check a change | [Test](#test) |
| Publish a version | [Release](#release) |
| Protect or move data | [Back up](#back-up-and-restore) |
| Fix something broken | [Fix](#fix-the-likeliest-failures) |

## Run

```bash
python scripts/start.py                 # play: builds .venv, opens http://127.0.0.1:8000
python scripts/start.py --rebuild-ui    # the same, after frontend changes (needs Node.js 20.19+)
npm run setup && npm start              # develop: API on 8000, live-reloading UI on 5173
```

**Your data when running from source is the repo folder itself** (`saves/`, `worlds/`, `library/`, `.env`). To try something without touching it, point the app at another folder:

```bash
ELEPHANTTAVERN_DATA_DIR=/tmp/et-scratch python scripts/start.py
```

To run without a real model, start the fake one, then choose the server on port 1234 in Setup:

```bash
python -m tests.helpers.mock_model --port 1234
```

## Test

Set up once with `python -m venv .venv`, then `.venv/bin/pip install -r requirements-dev.txt` and `cd frontend && npm ci`. No API key is needed.

```bash
.venv/bin/python -m pytest tests -m "not live"     # everything in Python, 3 to 4 minutes
.venv/bin/python -m pytest tests/e2e               # the real app against a fake model, about 1 minute
.venv/bin/ruff check .
cd frontend && npm run lint && npm test
```

- **Changed the frontend?** Run `npm run build` in `frontend/` and commit `frontend/dist`. Players run that committed copy, and CI fails if it is stale.
- **Memory search tests skip** until you run `python desktop/fetch_embed_model.py`. CI runs them for you.
- **If you play from this folder, test in a separate clone.** The tests leave a few worlds behind in `worlds/` (`test`, `camp`, `patchworld`, `dm_…`) and rewrite two `nce_index.json` files.

What CI runs on every pull request is in `.github/workflows/tests.yml`.

## Release

Pushing a tag builds everything and makes a **draft** release. Nothing is public until you press Publish.

1. Set the version in `package.json`, `package-lock.json` (twice) and `desktop/windows/elephanttavern.iss`.
2. Write `docs/release/vX.Y.Z.md`. That file becomes the release page.
3. Merge to `main` with green CI, then run `python scripts/ship_checklist.py`. It warns that the installers are not built locally, which is fine.
4. Tag and push:
   ```bash
   git tag v1.0.0 && git push origin v1.0.0
   ```
5. Wait for **Release desktop** in GitHub Actions. It builds Windows and both macOS versions, starts each one, plays two turns and opens v0.9.0 saves. A failure in any of them stops the release.
6. Download the Windows installer from the draft release and [test it by hand](#windows-hand-test).
7. Press **Publish** on the draft.

To build installers without a release, use Actions → **Release desktop** → **Run workflow** and pick a branch.

**If a build fails:** fix it on `main`, delete the draft and the tag (`git push --delete origin v1.0.0 && git tag -d v1.0.0`), and tag again. Do this only before publishing. After publishing, release a new version.

### Windows hand test

Back up `%APPDATA%\ElephantTavern` first if you play on that computer.

1. Run Setup. Choose **More info**, then **Run anyway**: the installers are not signed.
2. The browser opens and the Setup sheet appears. Add a key or choose a local model.
3. Talk to a character for a few turns. Then Play in Ashfall Crossing: hand someone an item, regenerate, switch between drafts, rewind.
4. Close the browser tab, wait ten seconds, start the app again. The story is still there.
5. If you have 0.9 saves, open one.

### Promises to keep

- Old data opens in new versions. `tests/e2e/test_upgrade_and_backup.py` checks this with a folder written by the real v0.9.0. After each release, add one for that version; `tests/e2e/make_save_fixture.py` explains how.
- Python 3.10 is the oldest supported version. CI tests it.

## Back up and restore

| Installed on | Data folder |
|---|---|
| Windows | `%APPDATA%\ElephantTavern` |
| macOS | `~/Library/Application Support/ElephantTavern` |
| From source | the repo folder, or `ELEPHANTTAVERN_DATA_DIR` |

**Automatic:** the app makes a copy every day and before an update, in `backups/` in the data folder. Bring one back in **Settings → Backups**, then restart the app. Code: `engine/backups.py`. This does not help when the disk itself fails.

**Back up:** quit the app, then copy the whole folder. From source, copy `saves/`, `worlds/`, `library/`, `.env` and the `*.json` files beside them.

**Restore:** quit the app, rename the current folder, put the copy in its place, start the app.

- Quit first. A copy made while the app runs can miss the latest turns.
- `saves/engine.db` has every chat and its memory, but not worlds or characters.
- `.env` has your API keys. Take it out before sharing a backup.

To move one chat or one world, see the [User Guide](docs/USER_GUIDE.md#8-sessions-and-saves).

## Fix the likeliest failures

Logs: `logs/desktop.log` in the data folder for an installed app, or the terminal when running from source.

| What you see | Why | What to do |
|---|---|---|
| "No AI service yet" | No key, and no local model accepted | Settings → Models → **Show Setup again** |
| "All providers failed" with "invalid key" or "billing" | The provider refused the key or account. The app stops trying it until the key changes | Replace the key in Settings, or top up the account |
| "rate limited (…s)" | The provider asked the app to wait | Wait that long, or add a second provider as a fallback |
| "context window (… tokens) is too small" | The local model was loaded with too little context | Reload it with 8,192 tokens or more, then run local setup again |
| A local model forgets everything | An old setup measured it wrongly | Run local setup again |
| Replies stall | The model server hung. The app gives up after about 2 minutes | Press Stop, restart the model server, send again |
| Port 8000 already in use | Another copy is running, or another program has the port | Close it. `ElephantTavern.exe` can linger in Task Manager |
| The app starts but the saves list is an error | `saves/engine.db` is damaged | **Settings → Backups → Bring back stories**, then restart. The damaged file is kept |
| The phone cannot connect | Different Wi-Fi, or the firewall blocks port 8443 | Same Wi-Fi, network set to Private, run `add-firewall-rule.bat`. Do not turn the firewall off |
| CI says `frontend/dist is stale` | The built UI was not committed | `cd frontend && npm run build`, then commit `dist` |
| A macOS build never starts in Actions | GitHub had no machine free | `python scripts/rerun_unacquired_jobs.py` |

## Known limits and leftovers

- Installers are unsigned. The macOS builds have never been tried by hand.
- One person and one story at a time. Do not run two copies on one data folder.
- `engine/analyst/durable_gate.py` cannot be imported and nothing uses it. It can probably be deleted.
- ESLint shows 35 `exhaustive-deps` warnings. They do not fail CI.

Code map: [`AGENTS.md`](AGENTS.md).
