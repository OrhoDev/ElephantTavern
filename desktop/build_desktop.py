#!/usr/bin/env python3
"""
Build desktop artifacts locally or in CI.

Usage (from repo root):
  python desktop/build_desktop.py --platform win
  python desktop/build_desktop.py --platform mac
  python desktop/build_desktop.py --platform win --skip-frontend --sign
  python desktop/build_desktop.py --platform win --installer-only

Windows signing env: ELEPHANTTAVERN_WIN_CERT (+ optional _PASSWORD) or _THUMBPRINT
macOS signing env:   ELEPHANTTAVERN_SIGN_MAC=1 + ELEPHANTTAVERN_APPLE_IDENTITY (+ notary vars)
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from desktop.version import app_version  # noqa: E402


def _run(cmd: list[str], **kwargs) -> None:
    kwargs.setdefault("cwd", str(ROOT))
    print("+", " ".join(cmd))
    subprocess.check_call(cmd, **kwargs)


def build_frontend() -> None:
    # Prefer npm ci when lockfile exists; fall back to npm install.
    lock = ROOT / "frontend" / "package-lock.json"
    if lock.is_file():
        _run(["npm", "ci"], cwd=str(ROOT / "frontend"))
    else:
        _run(["npm", "install"], cwd=str(ROOT / "frontend"))
    _run(["npm", "run", "build"], cwd=str(ROOT / "frontend"))


def run_pyinstaller(platform: str) -> None:
    dist_index = ROOT / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        raise SystemExit(
            f"Missing {dist_index} — run with frontend build or omit --skip-frontend"
        )
    spec = (
        ROOT / "desktop" / "elephanttavern.win.spec"
        if platform == "win"
        else ROOT / "desktop" / "elephanttavern.mac.spec"
    )
    _run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            str(spec),
        ]
    )


def _find_iscc() -> str | None:
    override = (os.environ.get("ELEPHANTTAVERN_ISCC") or "").strip()
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path)
        print(f"WARNING: ELEPHANTTAVERN_ISCC points to missing file: {path}")

    iscc = shutil.which("iscc") or shutil.which("ISCC")
    if iscc:
        return iscc

    candidates: list[Path] = []
    for base in (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
        "D:\\",
        "E:\\",
    ):
        if not base:
            continue
        for version in ("7", "6"):
            candidates.append(Path(base) / f"Inno Setup {version}" / "ISCC.exe")

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _zip_portable_windows() -> Path | None:
    app_dir = ROOT / "dist" / "ElephantTavern"
    if not app_dir.is_dir():
        return None
    out_dir = ROOT / "dist" / "installer"
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / "ElephantTavern-portable-x64.zip"
    if zip_path.exists():
        zip_path.unlink()
    print(f"+ zip {zip_path}")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in app_dir.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(app_dir))
    return zip_path


def build_windows_installer(*, sign: bool, version: str) -> None:
    from desktop.windows.sign_windows import (
        find_signtool,
        iscc_signtool_arg,
        sign_windows_app_tree,
        signing_configured,
    )

    app_dir = ROOT / "dist" / "ElephantTavern"
    if not (app_dir / "ElephantTavern.exe").is_file():
        raise SystemExit(f"Missing {app_dir / 'ElephantTavern.exe'} — run PyInstaller first")

    # Sign only when explicitly requested (--sign or ELEPHANTTAVERN_SIGN_WIN=1).
    auto = (os.environ.get("ELEPHANTTAVERN_SIGN_WIN") or "").strip() in ("1", "true", "yes")
    want_sign = sign or auto
    if want_sign:
        if not signing_configured():
            raise SystemExit(
                "Signing requested but ELEPHANTTAVERN_WIN_CERT "
                "(or ELEPHANTTAVERN_WIN_CERT_THUMBPRINT) is not set"
            )
        sign_windows_app_tree(app_dir, required=True)

    iss = ROOT / "desktop" / "windows" / "elephanttavern.iss"
    iscc = _find_iscc()
    if not iscc:
        print("WARNING: Inno Setup (ISCC) not found — skipping Setup.exe.")
        print("  Install Inno Setup or set ELEPHANTTAVERN_ISCC to your ISCC.exe path.")
        print("  Example: $env:ELEPHANTTAVERN_ISCC = 'D:\\Inno Setup 7\\ISCC.exe'")
        _zip_portable_windows()
        return

    cmd = [iscc, f"/DMyAppVersion={version}", str(iss)]
    if want_sign:
        signtool = find_signtool()
        if not signtool:
            if sign:
                raise SystemExit("signtool.exe required for --sign (install Windows SDK)")
            print("WARNING: signtool.exe not found — Setup.exe will be unsigned")
        else:
            cmd = [
                iscc,
                "/DENABLE_SIGNING",
                "/S" + iscc_signtool_arg(signtool),
                f"/DMyAppVersion={version}",
                str(iss),
            ]

    _run(cmd)
    setup = ROOT / "dist" / "installer" / "ElephantTavern-Setup-x64.exe"
    if setup.is_file():
        print(f"Setup: {setup}")
    _zip_portable_windows()


def build_mac_dmg(*, sign: bool, version: str) -> None:
    if sys.platform != "darwin":
        raise SystemExit(
            "macOS DMG must be built on macOS (or GitHub Actions macos runners).\n"
            "  Trigger: Actions → Release desktop → Run workflow\n"
            "  Or push a v* tag."
        )
    os.environ["ET_VERSION"] = version
    if sign:
        os.environ["ELEPHANTTAVERN_SIGN_MAC"] = "1"
        if not (os.environ.get("ELEPHANTTAVERN_APPLE_IDENTITY") or "").strip():
            raise SystemExit(
                "--sign requires ELEPHANTTAVERN_APPLE_IDENTITY "
                '(e.g. "Developer ID Application: Your Name (TEAMID)")'
            )
    script = ROOT / "desktop" / "macos" / "make_dmg.sh"
    _run(["bash", str(script)])


def main() -> int:
    parser = argparse.ArgumentParser(description="ElephantTavern desktop builder")
    parser.add_argument("--platform", choices=("win", "mac"), required=True)
    parser.add_argument("--skip-frontend", action="store_true")
    parser.add_argument(
        "--skip-pyinstaller",
        action="store_true",
        help="Reuse existing dist/ElephantTavern (or .app)",
    )
    parser.add_argument(
        "--installer-only",
        action="store_true",
        help="Skip frontend + PyInstaller; only wrap existing dist (Inno / DMG)",
    )
    parser.add_argument(
        "--sign",
        action="store_true",
        help="Code-sign artifacts (requires cert env vars)",
    )
    parser.add_argument(
        "--no-sign",
        action="store_true",
        help="Never sign even if cert env vars are set",
    )
    parser.add_argument(
        "--version",
        default="",
        help="Override app version (default: ET_VERSION or package.json)",
    )
    args = parser.parse_args()

    if args.installer_only:
        args.skip_frontend = True
        args.skip_pyinstaller = True

    version = (args.version or app_version()).strip()
    os.environ["ET_VERSION"] = version
    sign = bool(args.sign) and not args.no_sign
    if args.no_sign:
        # Prevent soft-sign from cert detection
        for key in (
            "ELEPHANTTAVERN_WIN_CERT",
            "ELEPHANTTAVERN_WIN_CERT_THUMBPRINT",
            "ELEPHANTTAVERN_APPLE_IDENTITY",
            "ELEPHANTTAVERN_SIGN_MAC",
        ):
            os.environ.pop(key, None)

    print(f"[desktop] version={version} platform={args.platform} sign={sign}")

    if not args.skip_frontend:
        build_frontend()
    if not args.skip_pyinstaller:
        run_pyinstaller(args.platform)

    if args.platform == "win":
        build_windows_installer(sign=sign, version=version)
    else:
        build_mac_dmg(sign=sign, version=version)

    print("Done. Artifacts under dist/installer/ (and dist/ElephantTavern*)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
