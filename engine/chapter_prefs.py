"""Chapter title storage in session_prefs."""

from __future__ import annotations

from typing import Any, Dict, Optional


def normalize_chapter_names(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, str] = {}
    for key, val in raw.items():
        try:
            num = max(1, int(key))
        except (TypeError, ValueError):
            continue
        label = str(val or "").strip()[:120]
        if label:
            out[str(num)] = label
    return out


def chapter_names_from_prefs(session_prefs: Optional[dict]) -> Dict[str, str]:
    if not isinstance(session_prefs, dict):
        return {}
    return normalize_chapter_names(session_prefs.get("chapter_names"))


def set_chapter_name(session_prefs: dict, chapter_num: int, name: str) -> None:
    cn = session_prefs.setdefault("chapter_names", {})
    if not isinstance(cn, dict):
        cn = {}
        session_prefs["chapter_names"] = cn
    key = str(max(1, int(chapter_num)))
    label = str(name or "").strip()[:120]
    if label:
        cn[key] = label
    elif key in cn:
        del cn[key]


def apply_init_chapter_names(
    session_prefs: dict,
    *,
    start_chapter_name: Optional[str] = None,
    chapter_names: Optional[Dict[str, str]] = None,
) -> None:
    cn = session_prefs.setdefault("chapter_names", {})
    if not isinstance(cn, dict):
        cn = {}
        session_prefs["chapter_names"] = cn
    for key, label in normalize_chapter_names(chapter_names).items():
        cn[key] = label
    first = str(start_chapter_name or "").strip()[:120]
    if first:
        cn["1"] = first
