"""Persistent Cursor SDK worker (keeps bridge warm between narrator/analyst calls)."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_pool_lock = threading.Lock()
_proc: Optional[subprocess.Popen[str]] = None


def _pool_enabled() -> bool:
    raw = str(os.environ.get("ET_CURSOR_LLM_WORKER_POOL") or "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    return True


def _worker_env() -> dict:
    env = os.environ.copy()
    root = str(_PROJECT_ROOT)
    existing = env.get("PYTHONPATH") or ""
    env["PYTHONPATH"] = root if not existing else f"{root}{os.pathsep}{existing}"
    # Windows defaults to cp1252 for text pipes; prompts contain Unicode (→, etc.).
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _start_worker() -> subprocess.Popen[str]:
    kwargs: dict = {
        "args": [sys.executable, "-m", "engine.dev_cursor_llm_worker", "--serve"],
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "bufsize": 1,
        "cwd": str(_PROJECT_ROOT),
        "env": _worker_env(),
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(**kwargs)
    logger.info("[dev_cursor_llm] started persistent worker pid=%s", proc.pid)
    return proc


def _ensure_worker() -> subprocess.Popen[str]:
    global _proc
    if _proc is not None and _proc.poll() is None:
        return _proc
    _proc = _start_worker()
    return _proc


def _shutdown_worker() -> None:
    global _proc
    proc = _proc
    _proc = None
    if proc is None or proc.poll() is not None:
        return
    try:
        if proc.stdin:
            proc.stdin.write(json.dumps({"op": "shutdown"}) + "\n")
            proc.stdin.flush()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()


def pool_ask(payload: Dict[str, Any]) -> Dict[str, Any]:
    timeout = int(os.environ.get("ET_CURSOR_LLM_TIMEOUT_S") or "900")
    with _pool_lock:
        try:
            proc = _ensure_worker()
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            # Worker responds with one JSON line per request.
            line = proc.stdout.readline()
            if not line.strip():
                err = (proc.stderr.read(4000) if proc.stderr else "") or "empty worker response"
                raise RuntimeError(err)
            return json.loads(line)
        except Exception:
            # Broken pipe / encoding / dead worker — force fresh process next call.
            _shutdown_worker()
            raise


def ask_via_pool(
    task: str,
    prompt: str,
    system: str,
    *,
    max_tokens: Optional[int] = None,
    json_schema: Optional[Dict[str, Any]] = None,
) -> tuple[str, int, int, str, Dict[str, Any]]:
    payload = {
        "task": task,
        "prompt": prompt,
        "system": system,
        "max_tokens": max_tokens,
        "json_schema": json_schema,
        "cwd": os.getcwd(),
    }
    data = pool_ask(payload)
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    return (
        str(data.get("content") or ""),
        int(data.get("p") or 0),
        int(data.get("c") or 0),
        str(data.get("status") or "cursor_dev_error"),
        meta,
    )
