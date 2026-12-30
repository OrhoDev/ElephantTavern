"""Global library resource bars.

Authored baseline in ``library/bars.json``. Live values stay on character stats.
"""

from __future__ import annotations

import re
from typing import List, Optional

from engine.library_io import BARS_FILE, _read_json, _write_json
from engine.name_ids import fingerprint, plain_id
from engine.resource_bars import normalize_bar


def _slugify_bar_id(bar_id: str) -> str:
    raw = str(bar_id or "").strip().lower()
    if fingerprint(raw):
        return plain_id(f"bar {raw}", sep="-", limit=32)  # it is also a stat key
    slug = re.sub(r"\s+", "-", raw)
    slug = re.sub(r"[^a-z0-9_-]", "", slug)
    return slug[:64]


def _load_all_bars() -> dict:
    data = _read_json(BARS_FILE)
    return data if isinstance(data, dict) else {}


def _save_all_bars(data: dict) -> None:
    _write_json(BARS_FILE, data)


def list_bars() -> List[dict]:
    out = []
    for bid, entry in _load_all_bars().items():
        if not isinstance(entry, dict):
            continue
        row = dict(entry)
        row["id"] = str(bid)
        out.append(normalize_bar(row))
    out.sort(key=lambda e: str(e.get("name") or e.get("id") or "").lower())
    return out


def get_bar(bar_id: str) -> Optional[dict]:
    sid = _slugify_bar_id(bar_id)
    if not sid:
        return None
    entry = _load_all_bars().get(sid)
    if not isinstance(entry, dict):
        return None
    row = dict(entry)
    row["id"] = sid
    return normalize_bar(row)


def create_bar(data: dict) -> dict:
    name = str((data or {}).get("name") or "").strip()
    if not name:
        raise ValueError("Bar name is required")
    sid = _slugify_bar_id((data or {}).get("id") or name)
    if not sid:
        raise ValueError("Bar id is required")
    all_bars = _load_all_bars()
    base_id = sid
    counter = 2
    while sid in all_bars:
        sid = f"{base_id}-{counter}"
        counter += 1
    payload = dict(data or {})
    payload["id"] = sid
    payload["name"] = name
    entry = normalize_bar(payload)
    all_bars[sid] = entry
    _save_all_bars(all_bars)
    return entry


def update_bar(bar_id: str, patch: dict) -> dict:
    sid = _slugify_bar_id(bar_id)
    all_bars = _load_all_bars()
    if sid not in all_bars or not isinstance(all_bars.get(sid), dict):
        raise KeyError(f"Bar '{bar_id}' not found")
    current = dict(all_bars[sid])
    current["id"] = sid
    incoming = dict(patch or {})
    for key in ("name", "description", "tags", "color", "icon_name", "minimum", "maximum", "start", "bands"):
        if key in incoming:
            current[key] = incoming[key]
    entry = normalize_bar(current)
    all_bars[sid] = entry
    _save_all_bars(all_bars)
    return entry


def delete_bar(bar_id: str) -> dict:
    sid = _slugify_bar_id(bar_id)
    all_bars = _load_all_bars()
    if sid not in all_bars:
        raise KeyError(f"Bar '{bar_id}' not found")
    del all_bars[sid]
    _save_all_bars(all_bars)
    return {"deleted": True, "id": sid}
