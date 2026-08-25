"""PyInstaller runtime hook: sys.path before app imports."""

from __future__ import annotations

import sys
from pathlib import Path


def _install() -> None:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        root = str(Path(meipass))
        if root not in sys.path:
            sys.path.insert(0, root)
    try:
        from engine.paths import ensure_data_layout

        ensure_data_layout()
    except Exception:
        pass


_install()
