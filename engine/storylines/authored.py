"""The storylines a world comes with: ``worlds/<id>/storylines.json``.

This is the baseline. Play never writes to it, and a chat that has started a storyline
keeps the version it started with (``record``).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

STAGES = ("Quiet", "Signs", "Open", "Breaking point")
BY_HAND = "hand"
_NAME_LISTS = ("who", "against", "places")
_MAX_LINES = 40
_MAX_NAMES = 12
_MAX_ENDINGS = 6
_MAX_DAYS = 3650


def clean(raw: Any, limit: int = 0) -> str:
    text = " ".join(str(raw or "").split())
    return text if not limit or len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def _names(raw: Any) -> List[str]:
    parts = re.split(r"[,;]", raw) if isinstance(raw, str) else raw if isinstance(raw, list) else []
    out: List[str] = []
    for part in parts:
        name = clean(part, 120)
        if name and name.casefold() not in {n.casefold() for n in out}:
            out.append(name)
    return out[:_MAX_NAMES]


def _days(raw: Any, default: Optional[int], low: int) -> Optional[int]:
    try:
        return max(low, min(_MAX_DAYS, int(raw)))
    except (TypeError, ValueError, OverflowError):
        return default


def normalize_storyline(raw: Any) -> Optional[Dict[str, Any]]:
    """One storyline without its id, or None when it has no title."""
    if not isinstance(raw, dict) or not clean(raw.get("title")):
        return None
    stages = []
    for row in raw.get("stages") if isinstance(raw.get("stages"), list) else []:
        row = row if isinstance(row, dict) else {"happens": row}
        stages.append({"happens": clean(row.get("happens"), 600), "signs": clean(row.get("signs"), 400)})
    stages = stages[: len(STAGES)]
    while stages and not any(stages[-1].values()):
        stages.pop()
    endings = raw.get("endings")
    endings = endings if isinstance(endings, list) else str(endings or "").splitlines()
    starts = raw.get("starts")
    out: Dict[str, Any] = {
        "title": clean(raw.get("title"), 120),
        "about": clean(raw.get("about"), 900),
        "stages": stages,
        "endings": [clean(e, 400) for e in endings if clean(e)][:_MAX_ENDINGS],
        "starts": BY_HAND if starts == BY_HAND else _days(starts, 0, 0),
        "days": _days(raw.get("days"), None, 1),
    }
    out.update({key: _names(raw.get(key)) for key in _NAME_LISTS})
    return out


def normalize_storylines_list(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, dict):
        raw = raw.get("storylines")
    out: List[Dict[str, Any]] = []
    ids: set[str] = set()
    for row in raw if isinstance(raw, list) else []:
        line = normalize_storyline(row)
        if line is None or len(out) >= _MAX_LINES:
            continue
        base = clean(row.get("id"), 80) or re.sub(r"\W+", "_", line["title"].casefold()).strip("_") or "storyline"
        line_id, n = base, 2
        while line_id.casefold() in ids:
            line_id, n = f"{base}_{n}", n + 1
        ids.add(line_id.casefold())
        out.append({"id": line_id, **line})
    return out


def authored_storylines(context: Optional[dict]) -> List[Dict[str, Any]]:
    rows = getattr(context.get("state_manager"), "storylines", None) if isinstance(context, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
