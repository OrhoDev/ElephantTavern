"""Curated local chat tiers.

The list is data: ``local_catalog.json`` in the data root overrides the baked-in
fallback when it is a list of tier objects. A missing or broken file keeps the
fallback. ``certified_structured`` is the offline lab flag. It is not the
per-machine smoke result.
"""

from __future__ import annotations

import json
from typing import Any

from engine.paths import data_root

# 3B stays uncertified until a lab run flips the flag. 8B is the tag local mode
# already assigns to intent and analyst. The strong tag is offered, not certified,
# so an empty machine is not asked to pull it blind.
FALLBACK_TIERS: list[dict[str, Any]] = [
    {
        "id": "small",
        "tag": "llama3.2:3b",
        "label": "Small",
        "size_gb": 2.0,
        "min_ram_gb": 8,
        "min_vram_gb": 0,
        "certified_structured": False,
    },
    {
        "id": "standard",
        "tag": "llama3.1:8b",
        "label": "Standard",
        "size_gb": 5.0,
        "min_ram_gb": 16,
        "min_vram_gb": 0,
        "certified_structured": True,
    },
    {
        "id": "strong",
        "tag": "qwen2.5:32b",
        "label": "Strong",
        "size_gb": 20.0,
        "min_ram_gb": 32,
        "min_vram_gb": 16,
        "certified_structured": False,
    },
]


def _catalog_path():
    return data_root() / "local_catalog.json"


def _clean_tier(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    tag = str(raw.get("tag") or "").strip()
    if not tag:
        return None
    try:
        size = float(raw.get("size_gb") or 0)
    except (TypeError, ValueError):
        size = 0.0
    try:
        ram = float(raw.get("min_ram_gb") or 0)
    except (TypeError, ValueError):
        ram = 0.0
    try:
        vram = float(raw.get("min_vram_gb") or 0)
    except (TypeError, ValueError):
        vram = 0.0
    return {
        "id": str(raw.get("id") or tag).strip() or tag,
        "tag": tag,
        "label": str(raw.get("label") or tag).strip() or tag,
        "size_gb": size if size > 0 else 1.0,
        "min_ram_gb": ram,
        "min_vram_gb": vram,
        "certified_structured": bool(raw.get("certified_structured")),
    }


def load_tiers() -> list[dict[str, Any]]:
    """Updatable catalog, or the baked-in list when the file is missing or bad."""
    path = _catalog_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return [dict(row) for row in FALLBACK_TIERS]
    rows = raw.get("tiers") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        return [dict(row) for row in FALLBACK_TIERS]
    cleaned = [tier for tier in (_clean_tier(row) for row in rows) if tier]
    return cleaned or [dict(row) for row in FALLBACK_TIERS]


def tier_by_tag(tag: str) -> dict[str, Any] | None:
    want = str(tag or "").strip()
    for row in load_tiers():
        if row["tag"] == want:
            return row
    return None


# A 16 GB computer reports 15.8 or less: the firmware and the graphics chip keep some.
_REPORTED_SHARE = 0.85


def recommend_tier(*, ram_gb: float, vram_gb: float) -> dict[str, Any] | None:
    """Largest certified tier whose conservative band fits. Uncertified tiers are skipped."""
    ram = float(ram_gb or 0)
    vram = float(vram_gb or 0)
    fitting = [
        row
        for row in load_tiers()
        if row.get("certified_structured")
        and ram >= _REPORTED_SHARE * float(row.get("min_ram_gb") or 0)
        and (float(row.get("min_vram_gb") or 0) <= 0 or vram >= _REPORTED_SHARE * float(row["min_vram_gb"]))
    ]
    if not fitting:
        return None
    return max(fitting, key=lambda row: float(row.get("size_gb") or 0))
