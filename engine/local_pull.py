"""Pull one Ollama tag into the server we are talking to.

Interrupted pulls resume because ``ollama pull`` keeps partial blobs. Cancel is
the only path that abandons the running pull. Disk is checked before start.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from typing import Any

from engine.local_catalog import tier_by_tag
from engine.local_hardware import disk_fits
from engine.ollama_supervisor import models_dir, resolve_binary

_LOCK = threading.Lock()
_PERCENT = re.compile(r"(\d{1,3})%")
_PROC: subprocess.Popen | None = None
_STATUS: dict[str, Any] = {"state": "idle"}


def pull_status() -> dict[str, Any]:
    with _LOCK:
        return dict(_STATUS)


def cancel_pull() -> dict[str, Any]:
    global _PROC
    with _LOCK:
        proc = _PROC
        _PROC = None
        _STATUS.clear()
        _STATUS.update({"state": "cancelled"})
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    return pull_status()


def start_pull(tag: str, *, base_url: str) -> dict[str, Any]:
    global _PROC
    name = str(tag or "").strip()
    if not name:
        return {"ok": False, "error": "Missing model tag."}
    tier = tier_by_tag(name)
    size = float(tier["size_gb"]) if tier else 2.0
    folder = models_dir()
    if not disk_fits(folder, size):
        return {"ok": False, "error": "Not enough free disk for this model."}
    binary, _source = resolve_binary()
    if binary is None:
        return {"ok": False, "error": "No Ollama binary to pull with."}
    with _LOCK:
        if _PROC is not None and _PROC.poll() is None:
            return {"ok": False, "error": "A pull is already running.", **dict(_STATUS)}
        env = os.environ.copy()
        host = str(base_url or "").replace("http://", "").replace("https://", "").rstrip("/")
        if host:
            env["OLLAMA_HOST"] = host
        env["OLLAMA_MODELS"] = str(folder)
        proc = subprocess.Popen(
            [str(binary), "pull", name],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            # The progress bar is UTF-8. Windows would read it as cp1252 and fail.
            encoding="utf-8",
            errors="replace",
        )
        _PROC = proc
        _STATUS.clear()
        _STATUS.update({"state": "pulling", "tag": name, "ok": True})

    def _watch() -> None:
        global _PROC
        lines: list[str] = []
        assert proc.stdout is not None
        for line in proc.stdout:
            text = line.strip()
            if not text:
                continue
            lines.append(text)
            with _LOCK:
                if _STATUS.get("state") == "cancelled":
                    break
                _STATUS["line"] = text
                share = _PERCENT.search(text)
                if share:
                    _STATUS["percent"] = min(100, int(share.group(1)))
                _STATUS["lines"] = lines[-8:]
        code = proc.wait()
        with _LOCK:
            if _STATUS.get("state") == "cancelled":
                return
            _PROC = None
            if code == 0:
                _STATUS.update({"state": "done", "tag": name, "ok": True})
            else:
                _STATUS.update({"state": "error", "tag": name, "ok": False, "error": lines[-1] if lines else f"exit {code}"})

    threading.Thread(target=_watch, daemon=True).start()
    return pull_status()
