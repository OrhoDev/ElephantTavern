"""Owner-only permissions for key files, pairing secrets, and TLS private keys.

``os.chmod(0o600)`` does not set an ACL on Windows, so a file created in a
shared directory stays readable by other accounts. This replaces inherited
access with the current user's SID.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


def restrict_secret_file(path: Path) -> None:
    """Best-effort. A failure to tighten permissions must not block the write."""
    try:
        target = Path(path)
        if not target.is_file():
            return
        if os.name != "nt":
            os.chmod(target, 0o600)
            return
        sid = _windows_user_sid()
        if not sid:
            return
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["icacls", str(target), "/inheritance:r", "/grant:r", f"*{sid}:(F)"],
            check=False,
            capture_output=True,
            creationflags=flags,
        )
    except Exception:
        return


def _windows_user_sid() -> str:
    import ctypes
    from ctypes import wintypes

    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    adv.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    adv.ConvertSidToStringSidW.argtypes = [
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    adv.ConvertSidToStringSidW.restype = wintypes.BOOL
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p

    token = wintypes.HANDLE()
    if not adv.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        return ""
    try:
        needed = wintypes.DWORD(0)
        adv.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        if needed.value <= 0:
            return ""
        buf = ctypes.create_string_buffer(needed.value)
        if not adv.GetTokenInformation(token, 1, buf, needed, ctypes.byref(needed)):
            return ""

        class _SidAndAttrs(ctypes.Structure):
            _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

        class _TokenUser(ctypes.Structure):
            _fields_ = [("User", _SidAndAttrs)]

        user = ctypes.cast(buf, ctypes.POINTER(_TokenUser)).contents
        sid_text = wintypes.LPWSTR()
        if not adv.ConvertSidToStringSidW(user.User.Sid, ctypes.byref(sid_text)):
            return ""
        try:
            return str(sid_text.value or "")
        finally:
            kernel.LocalFree(ctypes.cast(sid_text, ctypes.c_void_p))
    finally:
        kernel.CloseHandle(token)
