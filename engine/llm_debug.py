"""
LLM response logging for turn debugging.

Every routed LLM call (via llm_router.ask_sync) records:
  - truncated, rotated logs/llm_responses.log only when LLM_DEBUG_FILE is
    explicitly enabled (1/true/yes/on). Unset defaults to off.
  - in-memory turn buffer (when TurnPipeline.begin_turn_log / end_turn_log wrap a turn)
  - console print only when LLM_DEBUG=1 (LLM_DEBUG_QUIET=1 still forces silence)

File logging is independent of console output.
"""

from __future__ import annotations

import os
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Optional

from engine.paths import data_root

_LOG_DIR = data_root() / "logs"
_LOG_FILE = _LOG_DIR / "llm_responses.log"
_LOG_BACKUP = _LOG_DIR / "llm_responses.log.1"
_MAX_FILE_BYTES = 2 * 1024 * 1024
_MAX_BODY_CHARS = 8_000

_turn_buffer: ContextVar[Optional[list[dict[str, Any]]]] = ContextVar(
    "llm_turn_buffer", default=None
)


def _console_logging_enabled() -> bool:
    quiet = str(os.environ.get("LLM_DEBUG_QUIET", "") or "").strip().lower()
    if quiet in {"1", "true", "yes", "on"}:
        return False
    raw = str(os.environ.get("LLM_DEBUG", "") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def begin_turn_log() -> None:
    _turn_buffer.set([])


def end_turn_log() -> list[dict[str, Any]]:
    buf = _turn_buffer.get()
    _turn_buffer.set(None)
    return list(buf or [])


def record_stage_skip(stage: str, reason: str) -> None:
    """Record a pipeline stage that did not call the LLM."""
    entry = {
        "stage": stage,
        "skipped": True,
        "reason": reason,
        "content": "",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "status": "skipped",
    }
    buf = _turn_buffer.get()
    if buf is not None:
        buf.append(entry)
    _write_file(stage, "", 0, 0, "skipped", note=f"SKIPPED: {reason}")
    if _console_logging_enabled():
        print(f"\n[LLM:{stage}] (skipped) {reason}\n")


def _route_note(provider: str = "", model: str = "") -> str:
    p = str(provider or "").strip()
    m = str(model or "").strip()
    if p and m:
        return f"route={p}/{m}"
    if p:
        return f"route={p}"
    return ""


def summarize_llm_routes(log: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Compact per-stage route list for diagnostics / UI (no raw model text)."""
    out: list[dict[str, Any]] = []
    for entry in log or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("skipped"):
            continue
        provider = str(entry.get("provider") or "").strip()
        model = str(entry.get("model") or "").strip()
        status = str(entry.get("status") or "").strip()
        if not provider and status != "failed":
            continue
        row = {
            "stage": str(entry.get("stage") or ""),
            "provider": provider,
            "model": model,
            "status": status,
            "fallback_used": bool(entry.get("fallback_used")),
            "skipped": list(entry.get("skipped_providers") or entry.get("skipped") or []),
            "failed": list(entry.get("failed") or []),
        }
        so = str(entry.get("structured_output") or "").strip()
        if so:
            row["structured_output"] = so
        if entry.get("schema_dropped"):
            row["schema_dropped"] = True
        out.append(row)
    return out


def record_llm_response(
    stage: str,
    content: str,
    prompt_tokens: int,
    completion_tokens: int,
    status: str = "",
    *,
    provider: str = "",
    model: str = "",
    skipped: Optional[list[str]] = None,
    failed: Optional[list[str]] = None,
    fallback_used: bool = False,
    structured_output: str = "",
    schema_dropped: bool = False,
) -> None:
    """Log one LLM completion (raw text + token counts + route when known)."""
    text = content if content is not None else ""
    skipped_l = list(skipped or [])
    failed_l = list(failed or [])
    used_fallback = bool(fallback_used or skipped_l or failed_l)
    entry = {
        "stage": stage,
        "skipped": False,
        "content": text,
        "prompt_tokens": int(prompt_tokens or 0),
        "completion_tokens": int(completion_tokens or 0),
        "status": status or "",
        "provider": str(provider or "").strip(),
        "model": str(model or "").strip(),
        "fallback_used": used_fallback,
        "skipped_providers": skipped_l,
        "failed": failed_l,
        "structured_output": str(structured_output or "").strip(),
        "schema_dropped": bool(schema_dropped),
    }
    buf = _turn_buffer.get()
    if buf is not None:
        buf.append(entry)
    route_note = _route_note(provider, model)
    if used_fallback:
        extra = []
        if skipped_l:
            extra.append("skipped=" + ",".join(skipped_l))
        if failed_l:
            extra.append("failed=" + ",".join(failed_l))
        if extra:
            route_note = (route_note + " " + " ".join(extra)).strip()
    _write_file(
        stage,
        text,
        prompt_tokens,
        completion_tokens,
        status,
        note=route_note,
    )
    if _console_logging_enabled():
        border = "=" * 56
        route_label = f" {provider}/{model}" if provider and model else ""
        fb = " fallback" if used_fallback else ""
        print(f"\n{border}")
        print(
            f"[LLM:{stage}{route_label}{fb}] {prompt_tokens}P / {completion_tokens}C  "
            f"status={status or 'ok'}"
        )
        print(border)
        print(text if text.strip() else "(empty response)")
        print(f"{border}\n")


def _file_logging_enabled() -> bool:
    """Off unless LLM_DEBUG_FILE is explicitly enabled. Unset does not log bodies."""
    raw = str(os.environ.get("LLM_DEBUG_FILE", "") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _rotate_if_needed() -> None:
    try:
        if not _LOG_FILE.exists() or _LOG_FILE.stat().st_size < _MAX_FILE_BYTES:
            return
        if _LOG_BACKUP.exists():
            _LOG_BACKUP.unlink()
        _LOG_FILE.replace(_LOG_BACKUP)
    except OSError:
        pass


def _write_file(
    stage: str,
    content: str,
    prompt_tokens: int,
    completion_tokens: int,
    status: str,
    *,
    note: str = "",
) -> None:
    if not _file_logging_enabled():
        return
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        _rotate_if_needed()
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        header = (
            f"\n--- {ts} stage={stage} tokens={prompt_tokens}P/{completion_tokens}C "
            f"status={status or 'ok'}"
        )
        if note:
            header += f" {note}"
        header += " ---\n"
        body = content or ""
        truncated = False
        if len(body) > _MAX_BODY_CHARS:
            body = body[:_MAX_BODY_CHARS]
            truncated = True
        with open(_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(header)
            if body.strip():
                f.write(body)
                if not body.endswith("\n"):
                    f.write("\n")
                if truncated:
                    f.write("[... truncated by llm_debug cap ...]\n")
            elif note:
                f.write(note + "\n")
    except OSError as ex:
        print(f"[llm_debug] could not write {_LOG_FILE}: {ex}")
