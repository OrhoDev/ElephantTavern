"""UTF-8 stdio helper — avoids Windows cp1252/OEM mojibake on console dumps."""

from __future__ import annotations

import io
import os
import sys

from engine import stdio_utf8
from engine import turn_console


def _is_utf8(name: str) -> bool:
    return (name or "").lower().replace("-", "") in {"utf8", "utf"}


def test_force_utf8_stdio_sets_env_and_is_idempotent(monkeypatch):
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    stdio_utf8._DONE = False
    stdio_utf8.force_utf8_stdio()
    assert stdio_utf8._DONE is True
    assert _is_utf8(sys.stdout.encoding)
    assert _is_utf8(sys.stderr.encoding)
    assert _is_utf8(os.environ.get("PYTHONIOENCODING", ""))
    assert os.environ.get("PYTHONUTF8") == "1"
    stdio_utf8.force_utf8_stdio()
    assert stdio_utf8._DONE is True


def test_emit_utf8_writes_box_drawing_not_escapes():
    buf = io.StringIO()
    stdio_utf8._DONE = False
    text = "─" * 8 + " → " + "·…"
    stdio_utf8.emit_utf8(text, stream=buf)
    out = buf.getvalue()
    assert "─" * 8 in out
    assert "→" in out
    assert "·" in out
    assert "…" in out
    assert "\\u2500" not in out
    assert "\\u2192" not in out


def test_turn_console_emit_uses_utf8_path(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("TURN_CONSOLE", "1")
    captured: list[str] = []

    def _capture(text: str) -> None:
        captured.append(text)

    monkeypatch.setattr(turn_console, "_emit_console", _capture)
    turn_console.log_turn_console(
        user_input="hi",
        narration="ok",
        diagnostics={
            "dpr": {"mode": "social"},
            "stage_timing_ms": {"total_ms": 1},
            "llm_stages": {"narrator": True},
            "analyst_skip": {"skipped": True, "reason": "x"},
            "analyst_material": {"hit": False, "reason": "y"},
        },
        result={"turn_count": 1, "narration_text": "ok"},
    )
    assert captured
    blob = captured[0]
    assert "═" in blob
    assert "\\u2550" not in blob


def test_emit_utf8_buffer_fallback_on_encode_error():
    class _BrokenText:
        encoding = "cp1252"
        errors = "strict"
        buffer = io.BytesIO()

        def write(self, _data: str) -> int:
            raise UnicodeEncodeError("cp1252", "─", 0, 1, "ordinal not in range")

        def flush(self) -> None:
            return None

    broken = _BrokenText()
    stdio_utf8._DONE = False
    stdio_utf8.emit_utf8("─→·", stream=broken)
    raw = broken.buffer.getvalue().decode("utf-8")
    assert "─→·" in raw
    assert "\\u2500" not in raw
