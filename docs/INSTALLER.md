# Desktop installers (Windows / macOS)

ElephantTavern ships self-contained desktop builds: a packaged Python engine that serves the production UI from the same origin (`http://127.0.0.1:8000` in the PC browser). The engine listens on all interfaces (`0.0.0.0:8000`) so a phone on the same Wi-Fi can open it after pairing. No Node.js or Vite is required at runtime.

## End users

1. Download the latest release asset for your platform from GitHub Releases:
   - **Windows:** `ElephantTavern-Setup-x64.exe` (or the portable `.zip`)
   - **macOS:** `ElephantTavern-*-arm64.dmg` (Apple Silicon) or `*-x64.dmg` (Intel)
2. Install / open the app. Your browser should open automatically.
3. Open **Settings → Models & Cost → API Keys** and add at least one provider key (or point at Ollama).
4. **Phone:** Settings → **Phone**, same Wi-Fi, scan the QR to **pair**. Setup may prompt UAC once to add Windows Firewall rule **ElephantTavern Phone Access** (inbound allow for `ElephantTavern.exe`, TCP **8000**, **Private** profile only). Do **not** turn Windows Firewall off. The portable `.zip` does not add this rule — allow the exe on Private networks if the phone cannot connect.

### Data location

Writable data (saves, `.env`, worlds, library) lives outside the install tree so updates do not wipe progress:

| OS | Path |
|----|------|
| Windows | `%APPDATA%\ElephantTavern` (app install: `%LOCALAPPDATA%\Programs\ElephantTavern`) |
| macOS | `~/Library/Application Support/ElephantTavern` |

Fresh installs seed **Ashfall Crossing** only (demo world). Your personal repo worlds are not copied into the installer.

Override with env var `ELEPHANTTAVERN_DATA_DIR` if needed.

### Phone access and Windows Firewall

Never disable Windows Firewall. The Windows **Setup.exe** adds (and uninstall removes) rule **ElephantTavern Phone Access**:

- Program: `{app}\ElephantTavern.exe`
- Inbound TCP local port **8000**
- Profile: **Private** only

Per-user installs request elevation once (`runas`) for that `netsh` call. If you cancel UAC, the phone may be blocked until you reinstall or allow ElephantTavern on Private networks in Windows Security.

**Portable zip** does not run Inno Setup, so it does not create the rule. Allow `ElephantTavern.exe` on Private yourself, or use Setup.exe.

There is **no** shipped firewall allow for `node.exe`. That matters only for `npm start` (Vite on :5173).

Packaged builds set `ELEPHANTTAVERN_DESKTOP=1`, which turns off FastAPI `/docs`, `/redoc`, and `/openapi.json`.

### SmartScreen / Gatekeeper

**Signed releases** (when the maintainer has enabled signing secrets) should open without warnings once SmartScreen reputation builds.

**Unsigned / local builds:**

- **Windows SmartScreen:** “More info” → “Run anyway”.
- **macOS Gatekeeper:** right-click the app → Open, or:  
  `xattr -dr com.apple.quarantine /Applications/ElephantTavern.app`

## Developers

Keep using the normal loop for day-to-day work:

```bash
npm run setup
npm start   # API :8000 + Vite :5173
```

### Local desktop smoke (no PyInstaller)

```bash
npm run build --prefix frontend
python desktop/run_desktop.py --no-browser
# PC browser: http://127.0.0.1:8000
# Phone: Settings → Phone (scan QR to pair), or http://<lan-ip>:8000/?pair=CODE
# Loopback only: python desktop/run_desktop.py --host 127.0.0.1
```

### Full packaged build

```bash
pip install -r requirements.txt
pip install -r requirements-packaging.txt

# Windows host → Setup.exe + portable zip
python desktop/build_desktop.py --platform win

# Re-wrap existing PyInstaller output only
python desktop/build_desktop.py --platform win --installer-only

# macOS host (or CI) → .dmg
python desktop/build_desktop.py --platform mac
```

Artifacts land under `dist/installer/`.

Windows Setup.exe needs [Inno Setup](https://jrsoftware.org/isinfo.php) (`ISCC`). If installed on `D:\`, the builder auto-detects `D:\Inno Setup 7`, or set `ELEPHANTTAVERN_ISCC`.

**macOS cannot be built on Windows.** Use a Mac or GitHub Actions (`Release desktop` workflow).

### Code signing

Signing is **opt-in** (`--sign` or CI `sign: true`). Without certs, builds succeed unsigned.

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
| `macos-13` | `ElephantTavern-*-x64.dmg` |
| `macos-14` | `ElephantTavern-*-arm64.dmg` |

Enable **sign** on the workflow form only after adding secrets:

| Secret | Purpose |
|--------|---------|
| `WIN_CERT_BASE64` | Base64-encoded `.pfx` |
| `WIN_CERT_PASSWORD` | PFX password |
| `APPLE_CERTIFICATE_BASE64` | Base64-encoded `.p12` |
| `APPLE_CERTIFICATE_PASSWORD` | P12 password |
| `APPLE_IDENTITY` | Codesign identity string |
| `APPLE_ID` / `APPLE_TEAM_ID` / `APPLE_APP_PASSWORD` | Notarytool |

Pushing a `v*` tag also builds and attaches artifacts to a GitHub Release.

### Desktop shell (browser vs Tauri)

v1 opens the system browser against `127.0.0.1:8000`. The process listens on `0.0.0.0:8000` so Settings → Phone can hand a **pairing** QR to a device on the same Wi-Fi. Unpaired LAN clients cannot use the API. Closing the tab does **not** stop the engine — end `ElephantTavern.exe` in Task Manager when you’re done.

**Tauri** (system WebView + Python sidecar) is a good next step if you want a real app window and “close window = quit.” It’s not overkill for a shipped product; it’s deferred until the first-run UX is solid. Not Electron — Tauri is much lighter.

### Product tour (fresh install)

On first launch the UI runs a skippable spotlight tour. Click the dim overlay (or → / Enter) to advance; ← goes back; Esc / Skip exits. Completion: `localStorage` `et_product_tour_v3=done`. **?** in the top-right nav opens contextual guides (Home = app tour, Studio = Studio guide, Settings = Models guide). Studio restores the last edited entry, or opens the first character/world if none. Written world walkthrough: [CREATE_WORLD_GUIDE.md](./CREATE_WORLD_GUIDE.md).
