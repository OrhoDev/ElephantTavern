"""Shared version + path helpers for desktop packaging."""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def app_version() -> str:
    """Prefer ET_VERSION, then package.json, then 1.0.0."""
    env = (os.environ.get("ET_VERSION") or "").strip().lstrip("v")
    if env:
        return env
    pkg = ROOT / "package.json"
    if pkg.is_file():
        try:
            data = json.loads(pkg.read_text(encoding="utf-8"))
            ver = str(data.get("version") or "").strip()
            if ver:
                return ver
        except Exception:
            pass
    return "1.0.0"
