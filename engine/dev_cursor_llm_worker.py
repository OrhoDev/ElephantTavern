"""Subprocess entry for Cursor SDK (isolated from uvicorn's asyncio loop on Windows)."""

from __future__ import annotations

import json
import sys


def _force_utf8_stdio() -> None:
    """Avoid Windows cp1252 on pipes when prompts contain Unicode (e.g. →)."""
    try:
        from engine.stdio_utf8 import force_utf8_stdio

        force_utf8_stdio(include_stdin=True)
    except Exception:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            try:
                reconfigure = getattr(stream, "reconfigure", None)
                if callable(reconfigure):
                    reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _respond(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _handle(payload: dict) -> dict:
    from engine.dev_cursor_llm import cursor_dev_ask_inprocess

    content, p, c, status, meta = cursor_dev_ask_inprocess(
        str(payload.get("task") or ""),
        str(payload.get("prompt") or ""),
        str(payload.get("system") or ""),
        max_tokens=payload.get("max_tokens"),
        json_schema=payload.get("json_schema"),
        cwd=str(payload.get("cwd") or ""),
    )
    return {
        "content": content,
        "p": p,
        "c": c,
        "status": status,
        "meta": meta,
    }


def serve() -> int:
    from engine.keys import load_keys

    _force_utf8_stdio()
    load_keys()
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            _respond({"content": "ERROR: bad JSON", "p": 0, "c": 0, "status": "cursor_dev_error", "meta": {}})
            continue
        if str(payload.get("op") or "").strip().lower() == "shutdown":
            break
        _respond(_handle(payload))
    return 0


def main() -> int:
    if "--serve" in sys.argv:
        return serve()
    from engine.keys import load_keys

    _force_utf8_stdio()
    load_keys()
    raw = sys.stdin.read()
    payload = json.loads(raw) if raw.strip() else {}
    out = _handle(payload)
    _respond(out)
    return 0 if out.get("status") == "cursor_dev_ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
