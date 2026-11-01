"""Conservative RAM / VRAM guess.

Vendors report memory differently. The band only pre-selects a catalog tier.
The smoke test is what decides whether that tier stays.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any


def _ram_gb() -> float:
    try:
        import psutil  # type: ignore

        return float(psutil.virtual_memory().total) / (1024 ** 3)
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return float(stat.ullTotalPhys) / (1024 ** 3)
        except Exception:
            pass
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        size = os.sysconf("SC_PAGE_SIZE")
        return float(pages * size) / (1024 ** 3)
    except Exception:
        return 0.0


def _nvidia_vram_gb() -> float:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except Exception:
        return 0.0
    if out.returncode != 0:
        return 0.0
    best = 0.0
    for line in (out.stdout or "").splitlines():
        try:
            best = max(best, float(line.strip()) / 1024.0)
        except ValueError:
            continue
    return best


def hardware_snapshot() -> dict[str, Any]:
    """Total RAM and a best-effort discrete VRAM reading. Missing GPU reads as 0."""
    return {
        "ram_gb": round(_ram_gb(), 1),
        "vram_gb": round(_nvidia_vram_gb(), 1),
        "conservative": True,
    }


def free_disk_gb(path) -> float:
    try:
        usage = shutil.disk_usage(str(path))
    except Exception:
        return 0.0
    return float(usage.free) / (1024 ** 3)


def disk_fits(path, size_gb: float, *, headroom: float = 1.2) -> bool:
    need = float(size_gb or 0) * float(headroom)
    if need <= 0:
        return True
    return free_disk_gb(path) + 0.05 >= need
