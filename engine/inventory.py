"""
Character inventory: canonical loadout + runtime state.

- Top-level ``inventory`` on each character record is the default loadout (from JSON).
- ``state["inventory"]`` is a deep copy created on first use and persists in sessions
  (pickups, drops, quest items) without editing the world file until you export/sync.
- Library item IDs resolve through ``items_catalog`` (global + world overrides).
"""

from __future__ import annotations

import copy
import hashlib
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple, Union

ItemInput = Union[str, Dict[str, Any]]
Catalog = Optional[Dict[str, Dict[str, Any]]]


def normalize_item(raw: ItemInput) -> Dict[str, Any]:
    """Normalize string or dict into {id, name, qty, ...}."""
    if isinstance(raw, str):
        s = raw.strip()
        slug = s.lower().replace(" ", "_")[:64] or "item"
        return {"id": slug, "name": s, "qty": 1}
    if not isinstance(raw, dict):
        return {"id": "item", "name": str(raw), "qty": 1}
    name = str(raw.get("name") or raw.get("label") or "").strip()
    iid = str(raw.get("id") or name.lower().replace(" ", "_")[:64] or "item").strip() or "item"
    if not name:
        name = humanize_item_slug(iid) if iid != "item" else "item"
    qty = raw.get("qty", 1)
    try:
        q = int(qty)
    except (TypeError, ValueError):
        q = 1
    item: Dict[str, Any] = {"id": iid, "name": name, "qty": max(0, q)}
    for k in ("tags", "slot", "notes", "image", "library_id", "effects", "icon_name", "description"):
        if k in raw and raw[k] is not None:
            item[k] = raw[k]
    return item


def humanize_item_slug(slug: str) -> str:
    """Turn internal item ids (``ember-salt-vial``) into narrator-safe labels."""
    s = str(slug or "").strip()
    if not s:
        return "?"
    # Drop session-mint prefixes so HUD/receipts show the object, not the id scheme.
    if s.lower().startswith("session-"):
        s = s[8:]
    if " " in s and "-" not in s and "_" not in s:
        # Already a phrase — title-case when the whole string is lowercase.
        if s.lower() == s:
            return " ".join(p.capitalize() for p in s.split() if p) or "?"
        return s
    parts = re.split(r"[-_]+", s)
    return " ".join(p.capitalize() for p in parts if p)


def item_prompt_label(item: Dict[str, Any], catalog: Catalog = None) -> str:
    """Display name for narrator/HUD prompts — never raw internal ids when avoidable."""
    it = resolve_item_input(item, catalog) if catalog else normalize_item(item)
    name = str(it.get("name") or "").strip()
    iid = str(it.get("id") or "").strip()
    if name and _loose_key(name) != _loose_key(iid):
        return name
    if catalog:
        lib = lookup_catalog_entry(catalog, iid or name)
        if lib and str(lib.get("name") or "").strip():
            return str(lib["name"]).strip()
    return humanize_item_slug(iid or name or "?")


def lookup_catalog_entry(catalog: Catalog, spec: str) -> Optional[Dict[str, Any]]:
    if not catalog or not spec:
        return None
    needle = spec.strip()
    if not needle:
        return None
    if needle in catalog:
        return catalog[needle]
    low = needle.lower()
    for iid, entry in catalog.items():
        if not isinstance(entry, dict):
            continue
        if str(entry.get("id") or iid).lower() == low:
            return entry
        if str(entry.get("name") or "").lower() == low:
            return entry
    return None


def _fold_accents(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _loose_key(value: Any) -> str:
    return re.sub(r"[\W_]+", "", _fold_accents(value))


def ascii_slug(text: Any, *, sep: str = "-", limit: int = 48) -> str:
    """Plain a-z0-9 id for a name in any script. Empty when nothing is left.

    ``épée`` becomes ``epee``. A name with letters that have no plain form gets a
    short hash, so ``меч`` and ``ключ`` are two ids and not one.
    """
    folded = _fold_accents(str(text or "").strip()).replace("'", "").replace("\u2019", "")
    slug = re.sub(r"[^a-z0-9]+", sep, folded).strip(sep)
    if any(ord(ch) > 127 and ch.isalnum() for ch in folded):
        digest = hashlib.sha1(folded.encode("utf-8")).hexdigest()[:8]
        return f"{(slug or 'item')[: limit - 9].strip(sep)}{sep}{digest}"
    return slug[:limit].strip(sep)


def item_key(value: Any) -> str:
    """Comparison key for an item id or name. A ``session-`` id prefix is not part of it."""
    return _loose_key(re.sub(r"(?i)^session[\s_-]+", "", str(value or "").strip()))


def pocket_row(char: Optional[Dict[str, Any]], spec: Any) -> Optional[Dict[str, Any]]:
    """The live pocket row this id or name points at."""
    needle = item_key(spec)
    inv = ((char or {}).get("state") or {}).get("inventory") or []
    if not needle or not isinstance(inv, list):
        return None
    for entry in inv:
        if isinstance(entry, dict) and needle in {
            item_key(entry.get("id")), item_key(entry.get("library_id")), item_key(entry.get("name")),
        }:
            return entry
    return None


def resolve_catalog_item_key(catalog: Catalog, spec: str) -> Optional[str]:
    """Catalog id for ``spec``, or None when no authored item matches.

    Tolerates slug drift between an analyst key (``ember_salt_vial``) and the
    authored id (``ember-salt-vial``); it never invents an id.
    """
    if not catalog:
        return None
    entry = lookup_catalog_entry(catalog, str(spec or ""))
    if entry:
        return str(entry.get("id") or spec).strip() or None
    needle = _loose_key(spec)
    if not needle:
        return None
    for iid, cand in catalog.items():
        if not isinstance(cand, dict):
            continue
        if _loose_key(cand.get("id") or iid) == needle or _loose_key(cand.get("name")) == needle:
            return str(cand.get("id") or iid).strip() or None
    return None


def item_is_stackable(item: Dict[str, Any], catalog: Catalog = None) -> bool:
    """Authored ``stackable`` flag for an item instance (default True)."""
    if isinstance(item, dict) and item.get("stackable") is not None:
        return bool(item.get("stackable"))
    spec = ""
    if isinstance(item, dict):
        spec = str(item.get("library_id") or item.get("id") or item.get("name") or "")
    entry = lookup_catalog_entry(catalog, spec) if catalog else None
    if entry and entry.get("stackable") is not None:
        return bool(entry.get("stackable"))
    return True


def item_qty(char: Dict[str, Any], spec: str) -> int:
    """Total units of ``spec`` (id or name) held in runtime inventory."""
    inv = ((char or {}).get("state") or {}).get("inventory") or []
    if not isinstance(inv, list):
        return 0
    needle = _loose_key(spec)
    if not needle:
        return 0
    total = 0
    for entry in inv:
        if not isinstance(entry, dict):
            continue
        if needle in (_loose_key(entry.get("id")), _loose_key(entry.get("name"))):
            try:
                total += int(entry.get("qty", 1))
            except (TypeError, ValueError):
                total += 1
    return total


def item_prompt_blurb(entry: Optional[Dict[str, Any]]) -> str:
    if not entry or not isinstance(entry, dict):
        return ""
    blurb = (entry.get("prompt_blurb") or "").strip()
    if blurb:
        return blurb
    desc = (entry.get("description") or "").strip()
    if not desc:
        effects = (entry.get("effects") or "").strip()
        return effects[:120] + ("…" if len(effects) > 120 else "")
    return desc[:120] + ("…" if len(desc) > 120 else "")


def merge_catalog_into_item(inst: Dict[str, Any], lib: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(inst)
    lib_id = str(lib.get("id") or out.get("library_id") or out.get("id") or "")
    if lib_id:
        out["library_id"] = lib_id
        out["id"] = lib_id
    if lib.get("name"):
        out["name"] = lib["name"]
    for k in ("tags", "slot", "effects", "description"):
        if lib.get(k) is not None and k not in out:
            out[k] = lib[k]
    # Prefer the catalog image whenever authors set one (keeps session inventory fresh).
    if lib.get("image"):
        out["image"] = lib["image"]
    if lib.get("icon_name"):
        out["icon_name"] = lib["icon_name"]
    notes = (lib.get("effects") or lib.get("description") or "").strip()
    if notes and not out.get("notes"):
        blurb = item_prompt_blurb(lib)
        if blurb:
            out["notes"] = blurb
    return out


def resolve_item_input(raw: ItemInput, catalog: Catalog = None) -> Dict[str, Any]:
    it = normalize_item(raw)
    if not catalog:
        return it
    spec = str(it.get("library_id") or it.get("id") or it.get("name") or "")
    lib = lookup_catalog_entry(catalog, spec)
    if lib:
        return merge_catalog_into_item(it, lib)
    return it


def effective_inventory_for_character(
    char: Dict[str, Any],
    entity_attrs: Optional[Dict[str, Any]] = None,
    catalog: Catalog = None,
) -> List[Dict[str, Any]]:
    """Resolve inventory for prompts: state, card loadout, then durable attrs."""
    import json

    st = (char.get("state") or {}).get("inventory")
    if isinstance(st, list):  # an empty pocket is empty, not a cue to reload the card
        return [resolve_item_input(x, catalog) for x in st]
    top = default_inventory_list(char, catalog)
    if top:
        return top
    attrs = entity_attrs if isinstance(entity_attrs, dict) else {}
    raw = attrs.get("inventory.json") or attrs.get("inventory")
    if isinstance(raw, list):
        return [resolve_item_input(x, catalog) for x in raw]
    if isinstance(raw, str) and raw.strip().startswith("["):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return [resolve_item_input(x, catalog) for x in parsed]
    return []


def default_inventory_list(char: Dict[str, Any], catalog: Catalog = None) -> List[Dict[str, Any]]:
    raw = char.get("inventory")
    if raw is None:
        return []
    if not isinstance(raw, list):
        return [resolve_item_input(raw, catalog)]
    return [resolve_item_input(x, catalog) for x in raw]


def ensure_state_inventory(char: Dict[str, Any], catalog: Catalog = None) -> None:
    """Ensure ``char['state']['inventory']`` exists; seed from top-level ``inventory`` once.

    When a catalog is available, re-merge catalog fields (especially ``image``) onto
    existing runtime rows so HUD icons stay in sync after Studio uploads.
    """
    st = char.setdefault("state", {})
    if "inventory" not in st:
        st["inventory"] = copy.deepcopy(default_inventory_list(char, catalog))
        return
    if not catalog:
        return
    raw = st.get("inventory")
    if not isinstance(raw, list):
        return
    st["inventory"] = [resolve_item_input(x, catalog) for x in raw]


def add_item(
    char: Dict[str, Any],
    item: ItemInput,
    *,
    merge_by_id: bool = True,
    catalog: Catalog = None,
) -> Dict[str, Any]:
    """
    Append or stack-merge an item into ``char['state']['inventory']``.
    Stacks match on normalized ``id`` when ``merge_by_id`` is True.

    An item authored ``stackable: false`` is kept as separate instances so a
    unique weapon or quest key never collapses into a counted pile.
    """
    ensure_state_inventory(char, catalog)
    it = resolve_item_input(item, catalog)
    inv: List[Dict[str, Any]] = char["state"]["inventory"]
    if merge_by_id and item_is_stackable(it, catalog):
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


def format_inventory_for_prompt(
    items: List[Dict[str, Any]],
    max_chars: int = 220,
    catalog: Catalog = None,
) -> str:
    """Compact line for narrator context (token-bounded)."""
    if not items:
        return "none"
    parts: List[str] = []
    for raw in items:
        if not isinstance(raw, dict):
            raw = normalize_item(raw)
        it = resolve_item_input(raw, catalog) if catalog else normalize_item(raw)
        name = item_prompt_label(it, catalog)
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


def format_carried_items_detail(
    characters: List[Dict[str, Any]],
    catalog: Catalog,
    *,
    max_chars: int = 400,
    global_inventory: Optional[List[Any]] = None,
) -> str:
    """Short blurbs for items currently carried (library-linked when possible)."""
    if not catalog or max_chars <= 0:
        return ""
    lines: List[str] = []
    seen: set = set()

    if global_inventory:
        for raw in global_inventory:
            it = resolve_item_input(raw, catalog)
            lib_id = str(it.get("library_id") or it.get("id") or "")
            lib = lookup_catalog_entry(catalog, lib_id) if lib_id else None
            if not lib:
                lib = lookup_catalog_entry(catalog, str(it.get("name") or ""))
            blurb = item_prompt_blurb(lib) if lib else (str(it.get("notes") or "").strip()[:80])
            if not blurb:
                continue
            key = f"global:{lib_id or it.get('name')}"
            if key in seen:
                continue
            seen.add(key)
            label = item_prompt_label(it, catalog)
            lines.append(f"{label} (shared stash): {blurb}")

    for char in characters:
        inv = (char.get("state") or {}).get("inventory")
        if inv is None:
            inv = char.get("inventory")
        if not isinstance(inv, list):
            continue
        cname = str(char.get("name") or "?")
        for raw in inv:
            it = resolve_item_input(raw, catalog) if not isinstance(raw, dict) or "name" not in raw else normalize_item(raw)
            lib_id = str(it.get("library_id") or it.get("id") or "")
            lib = lookup_catalog_entry(catalog, lib_id) if lib_id else None
            if not lib:
                lib = lookup_catalog_entry(catalog, str(it.get("name") or ""))
            blurb = item_prompt_blurb(lib) if lib else (str(it.get("notes") or "").strip()[:80])
            if not blurb:
                continue
            key = f"{lib_id or it.get('name')}:{cname}"
            if key in seen:
                continue
            seen.add(key)
            label = item_prompt_label(it, catalog)
            lines.append(f"{label} ({cname}): {blurb}")
    if not lines:
        return ""
    text = "\n".join(lines)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "…"
