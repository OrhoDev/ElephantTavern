# Desktop installers (Windows / macOS)

ElephantTavern runs as a self-contained app: a packaged Python engine that serves the production UI from the same origin (`http://127.0.0.1:8000` in the PC browser). HTTP stays on loopback. HTTPS listens on all interfaces (`0.0.0.0:8443`) so a phone on the same Wi-Fi can pair without sending the claim in the clear. No Node.js or Vite is required at runtime. Desktop builds are on [GitHub Releases](https://github.com/OrhoDev/ElephantTavern/releases). You can also run from source as described in the README, or use the developer desktop smoke below.

## End users

1. Download a packaged build from GitHub Releases:
   - **Windows:** `ElephantTavern-Setup-x64.exe` (or the portable `.zip`)
   - **macOS:** `ElephantTavern-*-arm64.dmg` (Apple Silicon) or `*-x64.dmg` (Intel)
   You can also run from source as described in the README.
2. Install / open the app. Your browser should open automatically.
3. A Setup sheet offers three ways to get a model: **Connect OpenRouter** (sign in on their page, no key to copy), **I have a key** (paste it, the service is recognized), or **On this computer** (**Set it up for me** downloads and tests a model that fits). Then Talk or Play from Home. Play controls are in the [User Guide](./USER_GUIDE.md).
4. **Phone:** Settings → **Phone**, same Wi-Fi, scan the QR to **pair**. Setup may prompt UAC once to add Windows Firewall rule **ElephantTavern Phone Access** (inbound allow for `ElephantTavern.exe`, TCP **8443**, **Private** profile only). Port 8000 stays on this computer and is not in that rule. Do **not** turn Windows Firewall off. The portable `.zip` does not add this rule automatically; run `add-firewall-rule.bat` from the unzipped folder (UAC once) or allow the exe on Private networks if the phone cannot connect.

### Data location

Writable data (saves, `.env`, worlds, library) lives outside the install tree so updates do not wipe progress:

| OS | Path |
|----|------|
| Windows | `%APPDATA%\ElephantTavern` (app install: `%LOCALAPPDATA%\Programs\ElephantTavern`) |
| macOS | `~/Library/Application Support/ElephantTavern` |

Fresh installs seed **Ashfall Crossing** only (demo world). Worlds added in a source checkout are not copied into the installer.

Override with env var `ELEPHANTTAVERN_DATA_DIR` if needed.

### Phone access and Windows Firewall

Never disable Windows Firewall. The Windows **Setup.exe** adds (and uninstall removes) rule **ElephantTavern Phone Access**:

- Program: `{app}\ElephantTavern.exe`
- Inbound TCP local port **8443** (HTTPS)
- Profile: **Private** only

Per-user installs request elevation once (`runas`) for that `netsh` call. If you cancel UAC, the phone may be blocked until you reinstall or allow ElephantTavern on Private networks in Windows Security.

**Portable zip** does not run Inno Setup, so it does not create the rule. Prefer Setup.exe for phone use. The zip includes `README-PORTABLE.txt` and `add-firewall-rule.bat`, which adds the same **ElephantTavern Phone Access** rule (inbound TCP **8443**, Private only) for `ElephantTavern.exe` next to the script. Closing the last browser page quits the engine after a few seconds, so a refresh does not. A phone that still has the page open keeps it running. Data still lives in `%APPDATA%\ElephantTavern`, not next to the unzipped files.

There is **no** shipped firewall allow for `node.exe`. That matters only for `npm start` (Vite on :5173).

Packaged builds set `ELEPHANTTAVERN_DESKTOP=1`, which turns off FastAPI `/docs`, `/redoc`, and `/openapi.json`.

### SmartScreen / Gatekeeper

**Signed releases** (when the maintainer has enabled signing secrets) should open without warnings once SmartScreen reputation builds.

**Unsigned / local builds:**

- **Windows SmartScreen:** “More info” → “Run anyway”.
- **macOS Gatekeeper:** right-click the app → Open, or:  
  `xattr -dr com.apple.quarantine /Applications/ElephantTavern.app`

## Developers

Source play:

```bash
python scripts/start.py   # serves the shipped UI at http://127.0.0.1:8000
```

Keep using the Vite loop for day-to-day UI work:

```bash
npm run setup
npm start   # API :8000 + Vite :5173
```

### Local desktop smoke (no PyInstaller)

```bash
python scripts/start.py --prepare-only
python desktop/run_desktop.py --no-browser
# PC browser: http://127.0.0.1:8000
# Phone: Settings → Phone (scan QR to pair), or https://<lan-ip>:8443/?pair=CODE
# Loopback only: python desktop/run_desktop.py --host 127.0.0.1
```

### Full packaged build

```bash
pip install -r requirements.txt
pip install -r requirements-packaging.txt

# Windows host → Setup.exe + portable zip
python desktop/build_desktop.py --platform win
# The builder resolves npm.cmd on Windows (CreateProcess does not).

# Re-wrap existing PyInstaller output only
python desktop/build_desktop.py --platform win --installer-only

# macOS host (or CI) → .dmg
python desktop/build_desktop.py --platform mac
```

Artifacts land under `dist/installer/`.

Windows Setup.exe needs [Inno Setup](https://jrsoftware.org/isinfo.php) (`ISCC`). If installed on `D:\`, the builder auto-detects `D:\Inno Setup 7`, or set `ELEPHANTTAVERN_ISCC`. Locally, a missing ISCC prints a warning and still writes the portable zip. On CI (`CI=true`) or with `ELEPHANTTAVERN_REQUIRE_SETUP=1`, missing ISCC **fails the build** so Setup.exe cannot be skipped silently.

**macOS cannot be built on Windows.** Use a Mac or GitHub Actions (`Release desktop` workflow).

### Packaged Windows smoke

After `python desktop/build_desktop.py --platform win`, confirm `dist/installer/ElephantTavern-Setup-x64.exe` and `ElephantTavern-portable-x64.zip`. The zip must contain `README-PORTABLE.txt` and `add-firewall-rule.bat` at the same level as `ElephantTavern.exe`.

Walk a real Setup install (fresh or clean `%APPDATA%\ElephantTavern` if you need to re-see seed worlds and the tour):

1. Run Setup.exe (per-user). Optional UAC once for the firewall rule.
2. Finish with **Launch** checked (default). The exe starts and the browser opens to `http://127.0.0.1:8000`.
3. First-run Setup sheet (`et_product_tour_v6`): OpenRouter, another key, or Ollama. Skip is allowed; chat waits for a backend. To re-test Setup without wiping AppData: Settings → Models → **Show Setup again** (or **Clear keys & Setup**). Full seed/world wipe: quit the app and delete `%APPDATA%\ElephantTavern` (macOS: `~/Library/Application Support/ElephantTavern`).
4. Home **Recent** shows Crossing Gate; **Ashfall Crossing** is on the Worlds shelf.
5. If you skipped Setup, Talk reopens it. Settings still has the full key list.
6. Uninstall: Start Menu shortcut is gone, and Windows Firewall no longer has **ElephantTavern Phone Access**.

Starting ElephantTavern while it runs opens the running one in the browser. If another program uses port 8000, the next free port is used (the look and other choices kept in the browser belong to one address, so they start fresh there). A `/VERYSILENT` install skips the firewall UAC prompt, so the phone rule is not added until you run the GUI Setup or `add-firewall-rule.bat`. Unsigned local builds may hit SmartScreen (**More info** → **Run anyway**). If ISCC is missing, the local builder will not produce Setup.exe (CI would fail instead).

Gaps that do not block this checklist (SmartScreen reputation, no signing cert on the machine) can stay as log notes. Fix only if they stop the walk.

### Code signing

Local signing is **opt-in** (`--sign`). Without certs, local builds succeed unsigned.

**Tag releases** (`git push` of a `v*` tag) build, smoke-test, and create a **draft** GitHub Release for a maintainer to publish; see [`OWNERS_MANUAL.md`](../OWNERS_MANUAL.md#release). The `Release desktop` workflow **signs automatically when the secrets below are configured**. If a secret is missing, that platform still succeeds **unsigned** and the job log says so.

**Actions → Release desktop → Run workflow:** leave **sign** at `false` for an explicit unsigned rebuild even when secrets exist. Set **sign** to `true` only when you want to force-import certs (that path **fails** if the secrets are missing).

#### Windows (Authenticode)

1. Obtain a code-signing certificate (`.pfx`).
2. Install [Windows SDK](https://developer.microsoft.com/windows/downloads/windows-sdk/) (`signtool.exe`).
3. Build:

```powershell
$env:ELEPHANTTAVERN_WIN_CERT = "C:\path\to\cert.pfx"
$env:ELEPHANTTAVERN_WIN_CERT_PASSWORD = "..."
python desktop/build_desktop.py --platform win --skip-frontend --sign
```

Or thumbprint from the Windows cert store:

```powershell
$env:ELEPHANTTAVERN_WIN_CERT_THUMBPRINT = "AABBCC..."
python desktop/build_desktop.py --platform win --installer-only --sign
```

#### macOS (Developer ID + notarization)

1. Apple Developer Program + “Developer ID Application” certificate.
2. Build on macOS:

```bash
export ELEPHANTTAVERN_APPLE_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export ELEPHANTTAVERN_APPLE_ID="you@example.com"
export ELEPHANTTAVERN_APPLE_TEAM_ID="TEAMID"
export ELEPHANTTAVERN_APPLE_APP_PASSWORD="app-specific-password"
python desktop/build_desktop.py --platform mac --sign
```

### CI

**Actions → Release desktop → Run workflow** builds:

| Runner | Artifact |
|--------|----------|
| `windows-latest` | `ElephantTavern-Setup-x64.exe` + portable zip |
| `macos-15-intel` | `ElephantTavern-*-x64.dmg` |
| `macos-15` | `ElephantTavern-*-arm64.dmg` |

Repo secrets used for signing:

| Secret | Purpose |
|--------|---------|
| `WIN_CERT_BASE64` | Base64-encoded `.pfx` |
| `WIN_CERT_PASSWORD` | PFX password |
| `APPLE_CERTIFICATE_BASE64` | Base64-encoded `.p12` |
| `APPLE_CERTIFICATE_PASSWORD` | P12 password |
| `APPLE_IDENTITY` | Codesign identity string |
| `APPLE_ID` / `APPLE_TEAM_ID` / `APPLE_APP_PASSWORD` | Notarytool |

Pushing a `v*` tag builds, signs when those secrets are present, and attaches artifacts to a GitHub Release. Windows CI installs Inno Setup; if `ISCC` is still missing the job fails instead of publishing portable-only.

If GitHub cancels a release job before assigning a hosted runner, **Retry unacquired release jobs** re-runs that job and the skipped publish job. It retries only a `cancelled` job with no steps and the annotation `The job was not acquired by Runner of type hosted even after multiple attempts`, and it stops after four attempts. A build that actually failed stays failed. **Actions → Retry unacquired release jobs → Run workflow** can retry one run id after that workflow is on `main`.

### Desktop shell (browser vs Tauri)

v1 opens the system browser against `127.0.0.1:8000`. HTTP is loopback-only. HTTPS listens on `0.0.0.0:8443` so Settings → Phone can hand an encrypted **pairing** QR to a device on the same Wi-Fi. Unpaired LAN clients cannot use the API. LAN HTTP claim/play is refused when the local CA exists. Closing the last browser page quits the engine after a short grace, so a refresh or a second tab does not. A paired phone that still has the page open keeps it running. `--no-browser` leaves the process up until Ctrl+C or Task Manager.

**Tauri** (system WebView + Python sidecar) is a good next step if you want a real app window and “close window = quit.” It’s not overkill for a shipped product; it’s deferred until the first-run UX is solid. Not Electron — Tauri is much lighter.

### First-run setup (fresh install)

On first launch the host UI opens a **Setup** sheet (not a dump onto Settings). Choose **Use a key** or **On this computer**. They are peers. A key is Save+Test. Local setup lists every loopback server that answers with a model list, and starts the app's own Ollama on a private port only when you ask and nothing usable is already running. The desktop build does not contain Ollama or KoboldCpp, and it does not contain chat weights. **Set this up** downloads the portable Ollama zip into the data directory (`runtimes/ollama/`). **Get KoboldCpp** does the same for a KoboldCpp executable (`runtimes/koboldcpp/`), with the smaller build as the default and CUDA as a second choice. LM Studio stays attach-only. The app's own Ollama closes with the app, and starts again with it when the chosen model lives there. A 16 GB computer reports a little less, so 85% of a tier's memory is enough for it to be offered. Skip marks the sheet done (`localStorage` `et_product_tour_v6=done`) but the composer stays closed until a key tests clean or a local model passes smoke. After a backend is ready, Save+Test applies Story and Fast defaults. **Change models** still opens those two pickers. The next step asks for a display name and a person, which starts Talk. **Import a card** from that step opens Talk when the card lands and the name is saved. **The Gate Gift**, **Import a library**, and **Home** stay available. A SillyTavern folder import keeps a result on screen: what came in, and what stayed behind (presets, regex, World Info scripts, swipes, extensions). The **+** in the top bar is Import thereafter (card / chat / SillyTavern folder). Settings → Models has **Show Setup again** / **Clear keys & Setup** for re-testing. The first time you open Chat after that, a separate layout tour covers the side strips, Look panel, story area, and input box (`et_chat_tour_v2`). **?** opens contextual guides (Home = Getting started, Chat = Around Chat, Studio = Studio guide, Settings = Models and Writing). Worlds / Characters / Studio teaching stays on shelf copy and those guides, not the first-run path. Phone clients do not set keys. Written world walkthrough: [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md).
