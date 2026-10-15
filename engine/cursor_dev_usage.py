"""Session telemetry for dev Cursor SDK calls (tokens + latency; no dollar API yet)."""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

_lock = threading.Lock()
_session: Dict[str, Any] = {
    "enabled": False,
    "calls": 0,
    "errors": 0,
    "input_tokens": 0,
    "output_tokens": 0,
    "cache_read_tokens": 0,
    "total_tokens": 0,
    "duration_ms_total": 0,
    "last_call_ms": 0,
    "last_task": "",
    "last_model": "",
    "by_task": {},
    "started_at": None,
}


def _task_row(task: str) -> Dict[str, Any]:
    by_task = _session["by_task"]
    key = str(task or "unknown").strip().lower() or "unknown"
    row = by_task.get(key)
    if row is None:
        row = {
            "calls": 0,
            "errors": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
        }
        by_task[key] = row
    return row


def record_cursor_dev_call(
    *,
    task: str,
    model: str,
    ok: bool,
    usage: Optional[Dict[str, Any]] = None,
    duration_ms: Optional[int] = None,
    bridge_ms: Optional[int] = None,
) -> None:
    with _lock:
        if _session.get("started_at") is None:
            _session["started_at"] = time.time()
        _session["enabled"] = True
        _session["calls"] = int(_session.get("calls") or 0) + 1
        if not ok:
            _session["errors"] = int(_session.get("errors") or 0) + 1
        _session["last_task"] = str(task or "")
        _session["last_model"] = str(model or "")
        if duration_ms is not None:
            _session["last_call_ms"] = int(duration_ms)
            _session["duration_ms_total"] = int(_session.get("duration_ms_total") or 0) + int(duration_ms)
        if bridge_ms is not None:
            _session["last_bridge_ms"] = int(bridge_ms)

        u = usage or {}
        inp = int(u.get("input_tokens") or 0)
        out = int(u.get("output_tokens") or 0)
        cache = int(u.get("cache_read_tokens") or 0)
        tot = int(u.get("total_tokens") or (inp + out))
        _session["input_tokens"] = int(_session.get("input_tokens") or 0) + inp
        _session["output_tokens"] = int(_session.get("output_tokens") or 0) + out
        _session["cache_read_tokens"] = int(_session.get("cache_read_tokens") or 0) + cache
        _session["total_tokens"] = int(_session.get("total_tokens") or 0) + tot

        row = _task_row(task)
        row["calls"] = int(row.get("calls") or 0) + 1
        if not ok:
            row["errors"] = int(row.get("errors") or 0) + 1
        row["input_tokens"] = int(row.get("input_tokens") or 0) + inp
        row["output_tokens"] = int(row.get("output_tokens") or 0) + out
        row["total_tokens"] = int(row.get("total_tokens") or 0) + tot


def usage_from_run_result(result: Any) -> Dict[str, Any]:
    usage = getattr(result, "usage", None)
    if usage is None:
        return {}
    return {
        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
        "cache_read_tokens": int(getattr(usage, "cache_read_tokens", 0) or 0),
        "cache_write_tokens": int(getattr(usage, "cache_write_tokens", 0) or 0),
        "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
        "reasoning_tokens": int(getattr(usage, "reasoning_tokens", 0) or 0),
    }


def snapshot() -> Dict[str, Any]:
    from engine.dev_cursor_llm import (
        cursor_dev_llm_configured,
        cursor_dev_model_id,
        cursor_dev_primary,
        cursor_dev_status_line,
    )

    with _lock:
        out = dict(_session)
        out["by_task"] = {k: dict(v) for k, v in (out.get("by_task") or {}).items()}
    out["configured"] = cursor_dev_llm_configured()
    out["status_line"] = cursor_dev_status_line()
    out["primary"] = cursor_dev_primary()
    out["models"] = {
        "narrator": cursor_dev_model_id("narrator"),
        "analyst": cursor_dev_model_id("analyst"),
        "default": cursor_dev_model_id(""),
    }
    out["note"] = (
        "Token counts from Cursor SDK runs this server session. "
        "Billing is on your Cursor plan dashboard; we do not receive USD cost on every run."
    )
    return out


def reset_session() -> None:
    with _lock:
        _session.clear()
        _session.update(
            {
                "enabled": False,
                "calls": 0,
                "errors": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "total_tokens": 0,
                "duration_ms_total": 0,
                "last_call_ms": 0,
                "last_task": "",
                "last_model": "",
                "by_task": {},
                "started_at": None,
            }
        )
