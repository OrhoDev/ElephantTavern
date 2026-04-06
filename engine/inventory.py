"""
Character inventory: canonical loadout + runtime state.

- Top-level ``inventory`` on each character record is the default loadout (from JSON).
- ``state["inventory"]`` is a deep copy created on first use and persists in sessions
  (pickups, drops, quest items) without editing the world file until you export/sync.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple, Union

ItemInput = Union[str, Dict[str, Any]]


def normalize_item(raw: ItemInput) -> Dict[str, Any]:
    """Normalize string or dict into {id, name, qty, ...}."""
    if isinstance(raw, str):
        s = raw.strip()
        slug = s.lower().replace(" ", "_")[:64] or "item"
        return {"id": slug, "name": s, "qty": 1}
    if not isinstance(raw, dict):
        return {"id": "item", "name": str(raw), "qty": 1}
    name = str(raw.get("name") or raw.get("label") or raw.get("id") or "item").strip()
    iid = str(raw.get("id") or name.lower().replace(" ", "_")[:64] or "item")
    qty = raw.get("qty", 1)
    try:
        q = int(qty)
    except (TypeError, ValueError):
        q = 1
    item: Dict[str, Any] = {"id": iid, "name": name, "qty": max(0, q)}
    for k in ("tags", "slot", "notes"):
        if k in raw and raw[k] is not None:
            item[k] = raw[k]
    return item


def default_inventory_list(char: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = char.get("inventory")
    if raw is None:
        return []
    if not isinstance(raw, list):
        return [normalize_item(raw)]
    return [normalize_item(x) for x in raw]


def ensure_state_inventory(char: Dict[str, Any]) -> None:
    """Ensure ``char['state']['inventory']`` exists; seed from top-level ``inventory`` once."""
    st = char.setdefault("state", {})
    if "inventory" in st:
        return
    st["inventory"] = copy.deepcopy(default_inventory_list(char))


def add_item(
    char: Dict[str, Any],
    item: ItemInput,
    *,
    merge_by_id: bool = True,
) -> Dict[str, Any]:
    """
    Append or stack-merge an item into ``char['state']['inventory']``.
    Stacks match on normalized ``id`` when ``merge_by_id`` is True.
    """
    ensure_state_inventory(char)
    it = normalize_item(item)
    inv: List[Dict[str, Any]] = char["state"]["inventory"]
    if merge_by_id:
        iid = it.get("id")
        for existing in inv:
            if existing.get("id") == iid:
                q0 = int(existing.get("qty", 1))
                q1 = int(it.get("qty", 1))
                existing["qty"] = max(0, q0 + q1)
                return existing
    inv.append(it)
    return it


def remove_item(
    char: Dict[str, Any],
    spec: str,
    qty: Optional[int] = None,
) -> Tuple[int, Optional[Dict[str, Any]]]:
    """
    Remove from the first stack whose **id** or **name** matches ``spec`` (case-insensitive).

    ``qty`` None = remove the entire stack; otherwise remove up to ``qty`` units.
    Returns ``(units_removed, removed_entry_or_none)``.
    """
    ensure_state_inventory(char)
    inv: List[Dict[str, Any]] = char["state"]["inventory"]
    needle = spec.strip().lower()
    if not needle:
        return 0, None

    for i, existing in enumerate(inv):
        eid = str(existing.get("id", "")).lower()
        ename = str(existing.get("name", "")).lower()
        if eid == needle or ename == needle:
            eq = int(existing.get("qty", 1))
            take = eq if qty is None else min(eq, max(0, qty))
            if take <= 0:
                return 0, None
            snapshot = dict(existing)
            new_q = eq - take
            if new_q <= 0:
                inv.pop(i)
            else:
                existing["qty"] = new_q
            snapshot["qty"] = take
            return take, snapshot
    return 0, None


def format_inventory_for_prompt(items: List[Dict[str, Any]], max_chars: int = 220) -> str:
    """Compact line for narrator context (token-bounded)."""
    if not items:
        return "none"
    parts: List[str] = []
    for it in items:
        name = str(it.get("name") or it.get("id") or "?")
        q = it.get("qty", 1)
        try:
            qi = int(q)
        except (TypeError, ValueError):
            qi = 1
        parts.append(f"{name} ×{qi}" if qi != 1 else name)
    s = ", ".join(parts)
    if len(s) <= max_chars:
        return s
    return s[: max_chars - 3].rstrip() + "…"
