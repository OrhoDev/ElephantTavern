"""
Windows Authenticode helpers (signtool).

Env:
  ELEPHANTTAVERN_WIN_CERT       Path to .pfx / .p12 (or certificate thumbprint mode)
  ELEPHANTTAVERN_WIN_CERT_PASSWORD  PFX password (optional if cert is unlocked)
  ELEPHANTTAVERN_WIN_CERT_THUMBPRINT  Optional: use /sha1 instead of /f PFX
  ELEPHANTTAVERN_WIN_TIMESTAMP  Timestamp URL (default DigiCert)
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


DEFAULT_TIMESTAMP = "http://timestamp.digicert.com"


def signing_configured() -> bool:
    return bool(
        (os.environ.get("ELEPHANTTAVERN_WIN_CERT") or "").strip()
        or (os.environ.get("ELEPHANTTAVERN_WIN_CERT_THUMBPRINT") or "").strip()
    )


def find_signtool() -> str | None:
    override = (os.environ.get("ELEPHANTTAVERN_SIGNTOOL") or "").strip()
    if override and Path(override).is_file():
        return override
    found = shutil.which("signtool") or shutil.which("signtool.exe")
    if found:
        return found
    roots = [
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
    ]
    for root in roots:
        if not root:
            continue
        kit = Path(root) / "Windows Kits" / "10" / "bin"
        if not kit.is_dir():
            continue
        # Prefer newest kit version, x64
        versions = sorted((p for p in kit.iterdir() if p.is_dir()), reverse=True)
        for ver in versions:
            candidate = ver / "x64" / "signtool.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def _sign_cmd(signtool: str, target: Path) -> list[str]:
    ts = (os.environ.get("ELEPHANTTAVERN_WIN_TIMESTAMP") or DEFAULT_TIMESTAMP).strip()
    cmd = [
        signtool,
        "sign",
        "/fd",
        "sha256",
        "/td",
        "sha256",
        "/tr",
        ts,
    ]
    thumb = (os.environ.get("ELEPHANTTAVERN_WIN_CERT_THUMBPRINT") or "").strip()
    cert = (os.environ.get("ELEPHANTTAVERN_WIN_CERT") or "").strip()
    password = os.environ.get("ELEPHANTTAVERN_WIN_CERT_PASSWORD") or ""
    if thumb:
        cmd += ["/sha1", thumb]
    elif cert:
        cmd += ["/f", cert]
        if password:
            cmd += ["/p", password]
    else:
        raise RuntimeError("No Windows cert configured (ELEPHANTTAVERN_WIN_CERT or _THUMBPRINT)")
    cmd.append(str(target))
    return cmd


def sign_file(path: Path, *, required: bool = False) -> bool:
    """Sign a single file. Returns True if signed."""
    if not path.is_file():
        raise FileNotFoundError(path)
    if not signing_configured():
        if required:
            raise RuntimeError("Windows signing requested but no cert env vars set")
        return False
    signtool = find_signtool()
    if not signtool:
        msg = "signtool.exe not found (install Windows SDK or set ELEPHANTTAVERN_SIGNTOOL)"
        if required:
            raise RuntimeError(msg)
        print(f"WARNING: {msg} — leaving {path.name} unsigned")
        return False
    cmd = _sign_cmd(signtool, path)
    # Redact password in log
    log_cmd = []
    skip_next = False
    for i, part in enumerate(cmd):
        if skip_next:
            log_cmd.append("***")
            skip_next = False
            continue
        if part == "/p":
            log_cmd.append(part)
            skip_next = True
            continue
        log_cmd.append(part)
    print("+", " ".join(log_cmd))
    subprocess.check_call(cmd)
    return True


def sign_windows_app_tree(app_dir: Path, *, required: bool = False) -> None:
    """Sign the main EXE (and Setup later)."""
    exe = app_dir / "ElephantTavern.exe"
    if exe.is_file():
        sign_file(exe, required=required)


def iscc_signtool_arg(signtool: str) -> str:
    """
    Build Inno /Ssigntool=... argument so Setup.exe is signed at compile time.
    $f is replaced by Inno with the file to sign.
    """
    ts = (os.environ.get("ELEPHANTTAVERN_WIN_TIMESTAMP") or DEFAULT_TIMESTAMP).strip()
    thumb = (os.environ.get("ELEPHANTTAVERN_WIN_CERT_THUMBPRINT") or "").strip()
    cert = (os.environ.get("ELEPHANTTAVERN_WIN_CERT") or "").strip()
    password = os.environ.get("ELEPHANTTAVERN_WIN_CERT_PASSWORD") or ""

    parts = [
        f'"{signtool}"',
        "sign",
        "/fd",
        "sha256",
        "/td",
        "sha256",
        "/tr",
        f'"{ts}"',
    ]
    if thumb:
        parts += ["/sha1", f'"{thumb}"']
    elif cert:
        parts += ["/f", f'"{cert}"']
        if password:
            parts += ["/p", f'"{password}"']
    parts.append("$f")
    return "signtool=" + " ".join(parts)
