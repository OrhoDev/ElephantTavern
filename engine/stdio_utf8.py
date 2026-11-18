"""Force UTF-8 stdio on Windows consoles and pipes.

Without this, Python often writes cp1252 while the console reads OEM
(cp437/850), which turns —…· into ùà╖. Box-drawing and arrows (─ → ═)
are not in cp1252 at all, so print can fail and fall back through paths
that surface literal ``\\u2500`` escapes and wrap separator lines.
"""

from __future__ import annotations

import os
import sys

_DONE = False


def force_utf8_stdio(*, include_stdin: bool = True) -> None:
    """Reconfigure stdio to UTF-8 and, on Windows, set the console code page.

    Safe to call repeatedly. Best-effort: failures are ignored so callers can
    still print with a degraded encoding.
    """
    global _DONE
    if _DONE:
        return

    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    os.environ.setdefault("PYTHONUTF8", "1")

    streams = [sys.stdout, sys.stderr]
    if include_stdin:
        streams.insert(0, sys.stdin)
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    if sys.platform == "win32":
        try:
            import ctypes

            # 65001 = UTF-8. Matches ``chcp 65001`` for the attached console.
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleCP(65001)
        except Exception:
            pass

    _DONE = True


def emit_utf8(text: str, *, stream=None) -> None:
    """Write ``text`` as UTF-8 without ascii/backslashreplace fallbacks.

    Prefers text ``print`` after ``force_utf8_stdio``. On encode failure,
    writes UTF-8 bytes to the underlying buffer so box-drawing separators
    stay one cell wide instead of expanding to ``\\u2500``.
    """
    force_utf8_stdio()
    out = stream if stream is not None else sys.stderr
    payload = text if text.endswith("\n") else text + "\n"
    try:
        out.write(payload)
        out.flush()
        return
    except Exception:
        pass
    buf = getattr(out, "buffer", None)
    if buf is not None:
        try:
            buf.write(payload.encode("utf-8", errors="replace"))
            buf.flush()
            return
        except Exception:
            pass
    # Last resort: keep glyphs as UTF-8 hex escapes only if nothing else works.
    try:
        sys.__stderr__.write(payload)  # type: ignore[union-attr]
        sys.__stderr__.flush()  # type: ignore[union-attr]
    except Exception:
        pass
