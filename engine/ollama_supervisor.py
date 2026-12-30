"""Private-port Ollama child.

We start this only when the person chose local and nothing usable is up, or
when they ask to run our Ollama beside another server. The model directory is
under the app data root, separate from an official Ollama install. The port and
PID are recorded so a crash does not leave an orphan the default-port probe
would miss.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from engine.local_discover import ollama_alive, ollama_tags
from engine.local_state import child_record, clear_child_record, save_child_record
from engine.paths import data_root, resource_root

_JOB = None
_PROC: subprocess.Popen | None = None
_FIRST_PORT = 11435


def models_dir() -> Path:
    path = data_root() / "ollama-models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _bundled_binary() -> Path | None:
    env = (os.environ.get("ELEPHANTTAVERN_OLLAMA_BIN") or "").strip()
    candidates = []
    if env:
        candidates.append(Path(env))
    folder = resource_root() / "desktop" / "vendor" / "ollama"
    name = "ollama.exe" if os.name == "nt" else "ollama"
    candidates.append(folder / name)
    for path in candidates:
        if path.is_file():
            return path
    return None


def resolve_binary() -> tuple[Path | None, str]:
    """Env or a vendored binary, then a runtime fetched into the data folder, then PATH."""
    bundled = _bundled_binary()
    if bundled is not None:
        return bundled, "bundled"
    from engine.runtime_fetch import installed_ollama

    fetched = installed_ollama()
    if fetched is not None:
        return fetched, "fetched"
    found = shutil.which("ollama")
    if found:
        return Path(found), "path"
    return None, ""


def official_install_hint() -> str:
    """Best-effort, per OS. A missing hint is normal."""
    if ollama_alive("http://127.0.0.1:11434", timeout_s=0.3):
        return ""
    if os.name == "nt":
        program = os.environ.get("ProgramFiles") or r"C:\Program Files"
        if (Path(program) / "Ollama" / "ollama.exe").is_file():
            return "Official Ollama is installed and not running. Start it to use the models in its folder."
        return ""
    if sys.platform == "darwin":
        for candidate in ("/usr/local/bin/ollama", "/opt/homebrew/bin/ollama"):
            if Path(candidate).is_file():
                return "Official Ollama is installed and not running. Start it to use the models in its folder."
        return ""
    if shutil.which("ollama"):
        return "Ollama is on PATH and not answering on port 11434."
    return ""


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _assign_windows_job(proc: subprocess.Popen) -> None:
    """Kill the child when the engine process goes away, including a hard exit of the parent job."""
    global _JOB
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000
        kernel32.SetInformationJobObject(
            job,
            9,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        handle = kernel32.OpenProcess(0x1F0FFF, False, int(proc.pid))
        if handle:
            kernel32.AssignProcessToJobObject(job, handle)
            kernel32.CloseHandle(handle)
        _JOB = job
    except Exception:
        return


def _pick_port(preferred: int | None = None) -> int:
    if preferred and not ollama_alive(f"http://127.0.0.1:{int(preferred)}", timeout_s=0.25):
        return int(preferred)
    for port in range(_FIRST_PORT, _FIRST_PORT + 20):
        if not ollama_alive(f"http://127.0.0.1:{port}", timeout_s=0.2):
            return port
    return _FIRST_PORT


def reclaim_child(*, timeout_s: float = 0.5) -> dict[str, Any] | None:
    """Attach to the Ollama we started last time, if that PID still answers."""
    row = child_record()
    try:
        pid = int(row.get("pid") or 0)
        port = int(row.get("port") or 0)
    except (TypeError, ValueError):
        return None
    if port <= 0 or not _pid_alive(pid):
        return None
    base = f"http://127.0.0.1:{port}"
    if not ollama_alive(base, timeout_s=timeout_s):
        return None
    row["base_url"] = base
    row["models"] = ollama_tags(base, timeout_s=timeout_s)
    return row


_SPAWN_LOCK = threading.Lock()


def _spawn(binary: Path, source: str) -> dict[str, Any]:
    _SPAWN_LOCK.acquire()
    try:
        existing = reclaim_child()
        if existing:
            return {"ok": True, "reclaimed": True, **existing}
        port = _pick_port()
        env = os.environ.copy()
        env["OLLAMA_HOST"] = f"127.0.0.1:{port}"
        env["OLLAMA_MODELS"] = str(models_dir())
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            [str(binary), "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        global _PROC
        _PROC = proc
        _assign_windows_job(proc)
        record = {
            "pid": proc.pid,
            "port": port,
            "base_url": f"http://127.0.0.1:{port}",
            "models_dir": str(models_dir()),
            "binary_source": source,
            "binary_path": str(binary),
            "separate_folder": True,
        }
        try:
            from engine.runtime_fetch import read_manifest

            record["runtime_version"] = str((read_manifest().get("ollama") or {}).get("version") or "")
        except Exception:
            record["runtime_version"] = ""
        save_child_record(record)
        deadline = time.time() + 8
        while time.time() < deadline:
            if ollama_alive(record["base_url"], timeout_s=0.3):
                break
            if proc.poll() is not None:
                clear_child_record()
                return {"ok": False, "error": "Ollama exited before it answered."}
            time.sleep(0.25)
        return {"ok": True, "reclaimed": False, **record}
    finally:
        _SPAWN_LOCK.release()


def _spawn_after_fetch() -> None:
    from engine.runtime_fetch import fetch_status, installed_ollama

    for _ in range(60 * 90):
        row = fetch_status()
        state = str(row.get("state") or "")
        if state in {"idle", "cancelled", "error"}:
            return
        if state == "done":
            if str(row.get("runtime") or "") == "ollama":
                binary = installed_ollama()
                if binary is not None:
                    _spawn(binary, "fetched")
            return
        time.sleep(1)


def start_child() -> dict[str, Any]:
    """Start our Ollama, or return the one already reclaimed. Never binds port 11434.

    When no binary is on disk, this starts the portable-zip download and returns
    immediately. The child starts when that download finishes.
    """
    existing = reclaim_child()
    if existing:
        return {"ok": True, "reclaimed": True, **existing}
    binary, source = resolve_binary()
    if binary is None:
        from engine.runtime_fetch import start_fetch

        status = start_fetch("ollama")
        if status.get("state") in {"fetching", "extracting"}:
            threading.Thread(target=_spawn_after_fetch, daemon=True).start()
        return {"ok": True, "fetching": True, "started": False, **status}
    return _spawn(binary, source)


def resume_child() -> bool:
    """Start our Ollama again if the model chosen in Setup lives in it. It closes together with the app.

    Never downloads anything. True when it runs.
    """
    from urllib.parse import urlparse

    from engine.local_state import acceptance, save_acceptance

    row = acceptance()
    ours = [
        key
        for who, key in (("provider", "base_url"), ("utility_provider", "utility_base_url"))
        if row.get("ready")
        and row.get(who) == "ollama"
        and _FIRST_PORT <= (urlparse(str(row.get(key) or "")).port or 0) < _FIRST_PORT + 20
    ]
    binary, source = resolve_binary()
    if not ours or binary is None:
        return False
    started = _spawn(binary, source)
    if not started.get("ok"):
        return False
    if any(row[key] != started["base_url"] for key in ours):
        save_acceptance({**row, **{key: started["base_url"] for key in ours}})
    from engine.llm_router import invalidate_ollama_probe_cache

    invalidate_ollama_probe_cache()
    return True


def stop_child() -> None:
    """Kill only a process we spawned. An official Ollama on 11434 is left alone."""
    global _PROC
    row = child_record()
    proc = _PROC
    _PROC = None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    else:
        try:
            pid = int(row.get("pid") or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid and _pid_alive(pid):
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture_output=True)
                else:
                    os.kill(pid, 15)
            except Exception:
                pass
    clear_child_record()
