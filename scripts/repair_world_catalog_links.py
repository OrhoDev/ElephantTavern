"""Repair library `used_by` entries that name a world id that no longer exists.

A world rename updates the folder but not the library back-references, which leaves
catalog entries claiming a world that cannot be loaded while the surviving world's
allow-list stays empty. Allow-list mode then resolves that world to zero techniques
and items, silently.

Usage:
    python scripts/repair_world_catalog_links.py                  # report only
    python scripts/repair_world_catalog_links.py --apply          # auto-detected remaps
    python scripts/repair_world_catalog_links.py --apply --map old=new
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path
from typing import Dict, List, Set

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.library_ops import (
    _load_all_items,
    _load_all_techniques,
    link_item,
    link_technique,
    _save_all_items,
    _save_all_techniques,
)
from engine.authoring import WORLDS_DIR


def _existing_worlds() -> Set[str]:
    if not WORLDS_DIR.is_dir():
        return set()
    return {
        p.name
        for p in WORLDS_DIR.iterdir()
        if p.is_dir() and (p / "config.json").is_file()
    }


def _orphan_refs(catalog: Dict[str, dict], worlds: Set[str]) -> Dict[str, List[str]]:
    """Map dangling world id -> catalog ids that reference it."""
    out: Dict[str, List[str]] = {}
    for entry_id, entry in catalog.items():
        for world_id in entry.get("used_by") or []:
            if world_id and world_id not in worlds:
                out.setdefault(world_id, []).append(entry_id)
    return out


def _guess_target(orphan: str, worlds: Set[str]) -> str:
    """Best-effort rename target. Empty string when nothing is close enough."""
    candidates = sorted(w for w in worlds if not w.startswith("dm_"))
    match = difflib.get_close_matches(orphan, candidates, n=1, cutoff=0.4)
    if match:
        return match[0]
    stem = orphan.split("_")[0]
    for world in candidates:
        if stem and (world.startswith(stem) or stem in world):
            return world
    return ""


def _drop_used_by(catalog: Dict[str, dict], entry_ids: List[str], world_id: str) -> None:
    for entry_id in entry_ids:
        entry = catalog.get(entry_id) or {}
        used_by = [w for w in (entry.get("used_by") or []) if w != world_id]
        entry["used_by"] = used_by


def _repair(kind: str, apply: bool, overrides: Dict[str, str]) -> int:
    worlds = _existing_worlds()
    load = _load_all_techniques if kind == "technique" else _load_all_items
    save = _save_all_techniques if kind == "technique" else _save_all_items
    link = link_technique if kind == "technique" else link_item

    catalog = load()
    orphans = _orphan_refs(catalog, worlds)
    if not orphans:
        print(f"[{kind}] no dangling used_by references")
        return 0

    repaired = 0
    for orphan, entry_ids in sorted(orphans.items()):
        target = overrides.get(orphan) or _guess_target(orphan, worlds)
        label = target or "<no target found>"
        print(f"[{kind}] {orphan} -> {label}  ({len(entry_ids)} entries)")
        for entry_id in entry_ids:
            print(f"    {entry_id}")
        if not apply or not target:
            continue
        for entry_id in entry_ids:
            link(entry_id, world_id=target)
        # link_* reloads the catalog per call, so re-read before stripping the stale id.
        catalog = load()
        _drop_used_by(catalog, entry_ids, orphan)
        save(catalog)
        repaired += len(entry_ids)

    return repaired


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write changes")
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        metavar="OLD=NEW",
        help="explicit rename, repeatable",
    )
    args = parser.parse_args()

    overrides: Dict[str, str] = {}
    for raw in args.map:
        old, _, new = raw.partition("=")
        if old and new:
            overrides[old.strip()] = new.strip()

    total = 0
    for kind in ("technique", "item"):
        total += _repair(kind, args.apply, overrides)

    if args.apply:
        print(f"\nrelinked {total} catalog entries")
    else:
        print("\ndry run; pass --apply to write")


if __name__ == "__main__":
    main()
