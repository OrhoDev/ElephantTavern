"""Small helpers for multipart / form uploads."""

from __future__ import annotations

from typing import Any


def parse_form_bool(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")
