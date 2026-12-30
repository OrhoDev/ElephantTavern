"""
Per-character JSON files: library/characters/<id>.json and worlds/<w>/characters/<id>.json.

Legacy monolithic characters.json is dual-read until migrate_monolithic_if_needed() runs.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Set


def fold_personality(char: Dict[str, Any]) -> Dict[str, Any]:
    """One description field. Older cards stored a second copy on ``psychology_and_rp``."""
    if not isinstance(char, dict):
        return char
    if set(char.keys()) <= PATCH_SKIP_KEYS or (
        "_link" in char and not char.get("name") and not char.get("personality")
    ):
        char.pop("psychology_and_rp", None)
        return char
    extra = str(char.pop("psychology_and_rp", "") or "").strip()
    if not extra:
        return char
    personality = str(char.get("personality") or "").strip()
    if not personality:
        char["personality"] = extra
    elif extra.lower() not in personality.lower():
        char["personality"] = f"{personality} {extra}".strip()
    return char


def sync_character_relationship_fields(char: Dict[str, Any]) -> Dict[str, Any]:
    """
    Keep ``relationship_triples`` and ``state.relationships`` aligned.
    Triples win when both are present; otherwise derive one from the other.

    Never fabricates an empty ``state``: world entries can be pure link stubs
    (``{"_link": "<id>"}``) and adding keys to them breaks stub detection.
    """
    if not isinstance(char, dict):
        return char
    state = char.get("state")
    if "state" in char and not isinstance(state, dict):
        state = {}
        char["state"] = state
    triples = char.get("relationship_triples")
    rels = state.get("relationships") if isinstance(state, dict) else None
    if isinstance(triples, list) and triples:
        rel_map: Dict[str, str] = {}
        for t in triples:
            if not isinstance(t, dict):
                continue
            obj = str(t.get("object") or "").strip()
            pred = str(t.get("predicate") or "").strip()
            if obj and pred:
                rel_map[obj] = pred
        if rel_map:
            if not isinstance(state, dict):
                state = {}
                char["state"] = state
            state["relationships"] = rel_map
    elif isinstance(rels, dict) and rels:
        char["relationship_triples"] = [
            {"object": str(k).strip(), "predicate": str(v).strip()}
            for k, v in rels.items()
            if str(k).strip() and str(v).strip()
        ]
    return char

from engine.authoring import WORLDS_DIR, contained_world_dir, list_world_ids
from engine.name_ids import fingerprint

STANDALONE_SLUG = "standalone"
LINK_STUB = {"_link": True}  # legacy; new links use {"_link": "<library_char_id>"}
PATCH_SKIP_KEYS = frozenset({"_link", "_patch", "is_override"})
# The shared card. A world save must still write these onto the library file.
SHEET_KEYS = frozenset({
    "name",
    "pronouns",
    "personality",
    "appearance",
    "background",
    "speech_style",
    "first_message",
    "mes_example",
    "example_dialogue",
    "starting_scenarios",
    "scenario",
    "secrets",
    "relationship_triples",
    "tags",
    "portrait",
    "system_prompt",
    "post_history_instructions",
    "creator",
    "character_version",
    "description",
})
# Per-world presence. These belong on the world patch, not the shared card.
PRESENCE_KEYS = (
    "home_location",
    "work_location",
    "location",
    "encounter_chance",
    "encounter_priority",
)
_LEGACY_MEGA = "characters.json"
_MIGRATION_FLAG = ".migrated_to_per_file"


def library_root() -> Path:
    return WORLDS_DIR.parent / "library"


def library_characters_dir() -> Path:
    p = library_root() / "characters"
    p.mkdir(parents=True, exist_ok=True)
    return p


def library_characters_path() -> Path:
    """Legacy monolithic library path (dual-read / migration source)."""
    p = library_root() / _LEGACY_MEGA
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text("{}", encoding="utf-8")
    return p


def world_characters_dir(world_id: str) -> Path:
    p = contained_world_dir(world_id, WORLDS_DIR) / "characters"
    p.mkdir(parents=True, exist_ok=True)
    return p


def world_legacy_characters_path(world_id: str) -> Path:
    return contained_world_dir(world_id, WORLDS_DIR) / _LEGACY_MEGA


def _safe_char_filename(char_id: str) -> str:
    cid = (char_id or "").strip()
    if not cid:
        raise ValueError("char_id required")
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", cid).strip("_") or fingerprint(cid)
    if not safe:
        raise ValueError("invalid char_id")
    return f"{safe}.json"


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_json(path: Path, data: Any) -> None:
    from engine.atomic_io import write_json_atomic

    write_json_atomic(path, data)


def _load_legacy_library_map() -> Dict[str, Any]:
    raw = _read_json(library_characters_path())
    return raw if isinstance(raw, dict) else {}


def _load_legacy_world_map(world_id: str) -> Dict[str, Any]:
    raw = _read_json(world_legacy_characters_path(world_id))
    return raw if isinstance(raw, dict) else {}


def resolve_link_target(entry: Optional[Dict[str, Any]], char_id: str) -> str:
    if not isinstance(entry, dict):
        return (char_id or "").strip()
    link = entry.get("_link")
    if isinstance(link, str) and link.strip():
        return link.strip()
    if link is True:
        return (char_id or "").strip()
    return ""


def _significant_entry_keys(entry: Dict[str, Any]) -> Set[str]:
    """Keys carrying real content, ignoring ``_link`` and empty placeholders.

    Loaders normalize entries (e.g. adding ``state``), so stub detection must
    look at content rather than raw key count.
    """
    out: Set[str] = set()
    for key, val in entry.items():
        if key == "_link":
            continue
        if val is None or val == "" or val == {} or val == []:
            continue
        out.add(key)
    return out


def is_world_stub_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    if not entry:
        return True
    if entry.get("is_override"):
        return False
    if isinstance(entry.get("_patch"), dict) and entry["_patch"]:
        return False
    link = entry.get("_link")
    significant = _significant_entry_keys(entry)
    if link is True and len(significant) <= 1:
        return True
    if isinstance(link, str) and link.strip() and not significant:
        return True
    return not significant and not link


def is_patch_link_entry(entry: Any) -> bool:
    if not isinstance(entry, dict) or entry.get("is_override"):
        return False
    if not resolve_link_target(entry, ""):
        return False
    return isinstance(entry.get("_patch"), dict)


def _inventory_item_key(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("id") or item.get("name") or "").strip().lower()
    return str(item or "").strip().lower()


def _merge_append_list(base: List[Any], incoming: List[Any], field: str) -> List[Any]:
    out = list(base or [])
    seen: Set[str] = set()
    for item in out:
        if field == "inventory":
            seen.add(_inventory_item_key(item))
        else:
            seen.add(str(item).strip().lower())
    for item in incoming:
        if field == "inventory":
            key = _inventory_item_key(item)
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(item)
        else:
            val = str(item).strip()
            if not val or val.lower() in seen:
                continue
            seen.add(val.lower())
            out.append(val)
    return out


def apply_character_patch(base: Dict[str, Any], patch_body: Dict[str, Any]) -> Dict[str, Any]:
    """Merge a world _patch object onto a library base character."""
    merged = copy.deepcopy(base)
    body = patch_body.get("_patch") if isinstance(patch_body.get("_patch"), dict) else patch_body
    if not isinstance(body, dict):
        return merged
    for key, val in body.items():
        if not key or key in PATCH_SKIP_KEYS:
            continue
        if key.endswith("_append"):
            arr_key = key[: -len("_append")]
            if not arr_key:
                continue
            incoming = val if isinstance(val, list) else [val]
            merged[arr_key] = _merge_append_list(merged.get(arr_key) or [], incoming, arr_key)
            continue
        if key == "world_fields" and isinstance(val, dict):
            wf = dict(merged.get("world_fields") or {})
            wf.update(val)
            merged["world_fields"] = wf
            continue
        if key == "state" and isinstance(val, dict):
            st = dict(merged.get("state") or {})
            for sk, sv in val.items():
                if sk == "relationships" and isinstance(sv, dict):
                    rel = dict(st.get("relationships") or {})
                    rel.update(sv)
                    st["relationships"] = rel
                else:
                    st[sk] = sv
            merged["state"] = st
            continue
        merged[key] = val
    return sync_character_relationship_fields(merged)


def compute_character_patch(base: Dict[str, Any], desired: Dict[str, Any]) -> Dict[str, Any]:
    """Diff a merged desired character against library base → IDEAL _patch body."""
    patch: Dict[str, Any] = {}
    base_wf = base.get("world_fields") if isinstance(base.get("world_fields"), dict) else {}
    des_wf = desired.get("world_fields") if isinstance(desired.get("world_fields"), dict) else {}
    wf_delta = {k: v for k, v in des_wf.items() if base_wf.get(k) != v}
    if wf_delta:
        patch["world_fields"] = wf_delta

    base_tech = [str(x) for x in (base.get("base_techniques") or []) if str(x).strip()]
    des_tech = [str(x) for x in (desired.get("base_techniques") or []) if str(x).strip()]
    base_tech_set = {t.lower() for t in base_tech}
    tech_add = [t for t in des_tech if t.lower() not in base_tech_set]
    if des_tech != base_tech:
        if tech_add and base_tech + tech_add == des_tech:
            patch["base_techniques_append"] = tech_add
        else:
            patch["base_techniques"] = des_tech

    base_inv = base.get("inventory") if isinstance(base.get("inventory"), list) else []
    des_inv = desired.get("inventory") if isinstance(desired.get("inventory"), list) else []
    base_inv_keys = {_inventory_item_key(x) for x in base_inv if _inventory_item_key(x)}
    inv_add: List[Any] = []
    for item in des_inv:
        key = _inventory_item_key(item)
        if key and key not in base_inv_keys:
            inv_add.append(item)
            base_inv_keys.add(key)
    if des_inv != base_inv:
        if inv_add and list(base_inv) + inv_add == list(des_inv):
            patch["inventory_append"] = inv_add
        else:
            patch["inventory"] = des_inv

    base_st = base.get("state") if isinstance(base.get("state"), dict) else {}
    des_st = desired.get("state") if isinstance(desired.get("state"), dict) else {}
    state_patch: Dict[str, Any] = {}

    base_rel = base_st.get("relationships") if isinstance(base_st.get("relationships"), dict) else {}
    des_rel = des_st.get("relationships") if isinstance(des_st.get("relationships"), dict) else {}
    if isinstance(des_rel, dict):
        rel_delta = {k: v for k, v in des_rel.items() if base_rel.get(k) != v}
        if rel_delta:
            state_patch["relationships"] = rel_delta

    base_stats = base_st.get("stats") if isinstance(base_st.get("stats"), dict) else {}
    des_stats = des_st.get("stats") if isinstance(des_st.get("stats"), dict) else {}
    if isinstance(des_stats, dict):
        stats_delta = {k: v for k, v in des_stats.items() if base_stats.get(k) != v}
        if stats_delta:
            state_patch["stats"] = stats_delta

    if state_patch:
        patch["state"] = state_patch

    base_goals = [str(x) for x in (base.get("goals") or []) if str(x).strip()]
    des_goals = [str(x) for x in (desired.get("goals") or []) if str(x).strip()]
    if des_goals != base_goals:
        patch["goals"] = des_goals

    base_enemies = [str(x) for x in (base.get("enemies") or []) if str(x).strip()]
    des_enemies = [str(x) for x in (desired.get("enemies") or []) if str(x).strip()]
    if des_enemies != base_enemies:
        patch["enemies"] = des_enemies

    base_cb = str(base.get("combat_behavior") or "").strip()
    des_cb = str(desired.get("combat_behavior") or "").strip()
    if des_cb != base_cb:
        patch["combat_behavior"] = des_cb

    for key in PRESENCE_KEYS:
        if key not in desired:
            continue
        if desired.get(key) != base.get(key):
            patch[key] = desired.get(key)

    return patch


def apply_explicit_relationship_clear(incoming: Dict[str, Any], merged: Dict[str, Any]) -> Dict[str, Any]:
    """An explicit empty triples list is a clear, not 'leave the old map'.

    ``sync_character_relationship_fields`` refills triples from a leftover
    ``state.relationships`` when the list is empty. That is right for a load
    of an older card. A studio save that sent ``[]`` means the editor removed
    every relationship.
    """
    if not isinstance(incoming, dict) or not isinstance(merged, dict):
        return merged
    if "relationship_triples" not in incoming:
        return merged
    triples = incoming.get("relationship_triples")
    if isinstance(triples, list) and triples:
        return merged
    merged["relationship_triples"] = []
    state = merged.get("state")
    if isinstance(state, dict):
        state["relationships"] = {}
    return merged


def sheet_updates(character: Dict[str, Any]) -> Dict[str, Any]:
    """Fields from a studio save that belong on the shared library card."""
    out: Dict[str, Any] = {}
    for key, val in (character or {}).items():
        if key in SHEET_KEYS or str(key).startswith("import_") or str(key).startswith("meta_import"):
            out[key] = val
    return out


def list_library_character_ids() -> List[str]:
    ids: Set[str] = set()
    d = library_characters_dir()
    if d.is_dir():
        for p in d.glob("*.json"):
            if p.name.startswith("."):
                continue
            ids.add(p.stem)
    for k in _load_legacy_library_map():
        ids.add(str(k))
    return sorted(ids)


def list_world_character_ids(world_id: str) -> List[str]:
    wid = (world_id or "").strip().lower()
    ids: Set[str] = set()
    d = world_characters_dir(wid)
    if d.is_dir():
        for p in d.glob("*.json"):
            if p.name.startswith("."):
                continue
            ids.add(p.stem)
    for k in _load_legacy_world_map(wid):
        ids.add(str(k))
    return sorted(ids)


def load_library_character(char_id: str) -> Optional[Dict[str, Any]]:
    cid = (char_id or "").strip()
    if not cid:
        return None
    per_file = _read_json(library_characters_dir() / _safe_char_filename(cid))
    if isinstance(per_file, dict) and per_file:
        return sync_character_relationship_fields(fold_personality(per_file))
    legacy = _load_legacy_library_map().get(cid)
    if isinstance(legacy, dict):
        return sync_character_relationship_fields(fold_personality(legacy))
    return None


def save_library_character(char_id: str, character: Dict[str, Any]) -> None:
    cid = (char_id or "").strip()
    if not cid:
        raise ValueError("char_id required")
    prev = load_library_character(cid) or {}
    merged = {**prev, **character}
    ps = prev.get("state") if isinstance(prev.get("state"), dict) else {}
    ns = character.get("state") if isinstance(character.get("state"), dict) else {}
    if ps or ns:
        merged["state"] = {**ps, **ns}
    merged = fold_personality(sync_character_relationship_fields(merged))
    merged = apply_explicit_relationship_clear(character, merged)
    _write_json(library_characters_dir() / _safe_char_filename(cid), merged)


def load_world_entry(world_id: str, char_id: str) -> Optional[Dict[str, Any]]:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not wid or not cid:
        return None
    per_file = _read_json(world_characters_dir(wid) / _safe_char_filename(cid))
    if isinstance(per_file, dict):
        return sync_character_relationship_fields(fold_personality(per_file))
    legacy = _load_legacy_world_map(wid).get(cid)
    if isinstance(legacy, dict):
        return sync_character_relationship_fields(fold_personality(legacy))
    return None


def save_world_override(world_id: str, char_id: str, character: Dict[str, Any]) -> None:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    prev = load_world_entry(wid, cid) or {}
    merged = {**prev, **character}
    merged["is_override"] = True
    ps = prev.get("state") if isinstance(prev.get("state"), dict) else {}
    ns = character.get("state") if isinstance(character.get("state"), dict) else {}
    if ps or ns:
        merged["state"] = {**ps, **ns}
    merged = fold_personality(sync_character_relationship_fields(merged))
    merged = apply_explicit_relationship_clear(character, merged)
    _write_json(world_characters_dir(wid) / _safe_char_filename(cid), merged)


def link_world_stub(world_id: str, char_id: str) -> None:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    _write_json(world_characters_dir(wid) / _safe_char_filename(cid), {"_link": cid})


def save_world_patch(world_id: str, char_id: str, link_id: str, patch_body: Dict[str, Any]) -> None:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    lid = (link_id or cid).strip()
    clean_patch = {k: v for k, v in (patch_body or {}).items() if k not in PATCH_SKIP_KEYS}
    payload: Dict[str, Any] = {"_link": lid}
    if clean_patch:
        payload["_patch"] = clean_patch
    _write_json(world_characters_dir(wid) / _safe_char_filename(cid), payload)


def unlink_world(world_id: str, char_id: str) -> bool:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    removed = False
    pf = world_characters_dir(wid) / _safe_char_filename(cid)
    if pf.is_file():
        pf.unlink()
        removed = True
    legacy_path = world_legacy_characters_path(wid)
    if legacy_path.is_file():
        data = _load_legacy_world_map(wid)
        if cid in data:
            del data[cid]
            _write_json(legacy_path, data)
            removed = True
    return removed


def delete_library_character(char_id: str) -> bool:
    cid = (char_id or "").strip()
    removed = False
    pf = library_characters_dir() / _safe_char_filename(cid)
    if pf.is_file():
        pf.unlink()
        removed = True
    legacy_path = library_characters_path()
    data = _load_legacy_library_map()
    if cid in data:
        del data[cid]
        _write_json(legacy_path, data)
        removed = True
    return removed


def load_character(world_id: str, char_id: str) -> Optional[Dict[str, Any]]:
    """Merge library base + world patch / override."""
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not cid:
        return None

    if wid and wid != STANDALONE_SLUG:
        entry = load_world_entry(wid, cid)
        if isinstance(entry, dict) and entry.get("is_override"):
            return entry
        link_target = resolve_link_target(entry or {}, cid)
        if link_target:
            base_char = load_library_character(link_target)
            if isinstance(base_char, dict):
                patch_body = entry.get("_patch") if isinstance(entry, dict) else None
                if isinstance(patch_body, dict) and patch_body:
                    return apply_character_patch(base_char, patch_body)
                return base_char
        if isinstance(entry, dict) and not is_world_stub_entry(entry):
            if entry.get("name") or entry.get("personality"):
                return entry

    base_char = load_library_character(cid)
    if isinstance(base_char, dict):
        return base_char
    return None


def build_worlds_linked_index() -> Dict[str, List[str]]:
    """
    One filesystem pass: character id / library link target → world ids.

    Prefer this over calling ``worlds_linked_to_character`` in a loop (that
    rescans every world entry for every character).
    """
    buckets: Dict[str, Set[str]] = {}
    for wid in list_world_ids():
        if wid == STANDALONE_SLUG:
            continue
        for world_cid in list_world_character_ids(wid):
            buckets.setdefault(str(world_cid), set()).add(wid)
            entry = load_world_entry(wid, world_cid)
            if not isinstance(entry, dict):
                continue
            target = resolve_link_target(entry, world_cid)
            if target and str(target) != str(world_cid):
                buckets.setdefault(str(target), set()).add(wid)
    return {key: sorted(worlds) for key, worlds in buckets.items()}


def worlds_linked_to_character(
    char_id: str,
    *,
    index: Optional[Dict[str, List[str]]] = None,
) -> List[str]:
    cid = (char_id or "").strip()
    if not cid:
        return []
    if index is not None:
        return list(index.get(cid) or [])
    linked: Set[str] = set()
    for wid in list_world_ids():
        if wid == STANDALONE_SLUG:
            continue
        for world_cid in list_world_character_ids(wid):
            if world_cid == cid:
                linked.add(wid)
                continue
            entry = load_world_entry(wid, world_cid)
            if isinstance(entry, dict) and resolve_link_target(entry, world_cid) == cid:
                linked.add(wid)
    return sorted(linked)


def character_link_mode(world_id: str, char_id: str) -> str:
    wid = (world_id or "").strip().lower()
    cid = (char_id or "").strip()
    if not wid or not cid:
        return "missing"
    if wid == STANDALONE_SLUG:
        return "library" if load_library_character(cid) else "missing"
    entry = load_world_entry(wid, cid)
    if entry is None:
        return "missing"
    if entry.get("is_override"):
        return "override"
    if is_patch_link_entry(entry):
        return "patch"
    if is_world_stub_entry(entry):
        return "stub"
    return "legacy"


def find_world_links_to_library_char(library_char_id: str) -> List[Dict[str, str]]:
    """Scan all worlds for patch/stub entries pointing at a library character."""
    target = (library_char_id or "").strip()
    if not target:
        return []
    hits: List[Dict[str, str]] = []
    for wid in list_world_ids():
        if wid == STANDALONE_SLUG:
            continue
        for cid in list_world_character_ids(wid):
            entry = load_world_entry(wid, cid)
            if not isinstance(entry, dict):
                continue
            if resolve_link_target(entry, cid) == target:
                hits.append({"world_id": wid, "char_id": cid})
    return hits


def decouple_world_entry(world_id: str, char_id: str) -> Optional[Dict[str, Any]]:
    """Freeze merged state as a local-only world character (remove library link)."""
    merged = load_character(world_id, char_id)
    if not isinstance(merged, dict):
        return None
    frozen = copy.deepcopy(merged)
    frozen.pop("_link", None)
    frozen.pop("_patch", None)
    frozen.pop("is_override", None)
    save_world_override(world_id, char_id, frozen)
    return frozen


def purge_world_links_to_library_char(library_char_id: str) -> List[Dict[str, str]]:
    removed: List[Dict[str, str]] = []
    for hit in find_world_links_to_library_char(library_char_id):
        if unlink_world(hit["world_id"], hit["char_id"]):
            removed.append(hit)
    return removed


def migrate_monolithic_if_needed() -> Dict[str, Any]:
    """
    Split library/characters.json and worlds/*/characters.json into per-file layout.
    Renames megafiles to characters.json.bak when done.
    """
    flag = library_root() / _MIGRATION_FLAG
    if flag.is_file():
        return {"status": "already_migrated"}

    stats = {"library": 0, "worlds": 0}

    lib_map = _load_legacy_library_map()
    lib_path = library_characters_path()
    if lib_map and lib_path.is_file():
        for cid, cdata in lib_map.items():
            if not isinstance(cdata, dict):
                continue
            target = library_characters_dir() / _safe_char_filename(str(cid))
            if not target.is_file():
                _write_json(target, cdata)
                stats["library"] += 1
        bak = lib_path.with_suffix(".json.bak")
        if not bak.exists():
            shutil.move(str(lib_path), str(bak))
        else:
            lib_path.write_text("{}", encoding="utf-8")

    for wid in list_world_ids():
        wpath = world_legacy_characters_path(wid)
        wmap = _load_legacy_world_map(wid)
        if not wmap or not wpath.is_file():
            continue
        for cid, cdata in wmap.items():
            if not isinstance(cdata, dict):
                continue
            target = world_characters_dir(wid) / _safe_char_filename(str(cid))
            if target.is_file():
                continue
            if not cdata or (len(cdata) == 1 and cdata.get("_link")):
                _write_json(target, {"_link": str(cid)})
            elif cdata.get("is_override") or cdata.get("name"):
                _write_json(target, cdata)
            else:
                _write_json(target, dict(LINK_STUB))
            stats["worlds"] += 1
        bak = wpath.with_suffix(".json.bak")
        if not bak.exists():
            shutil.move(str(wpath), str(bak))
        else:
            wpath.write_text("{}", encoding="utf-8")

    flag.write_text("ok", encoding="utf-8")
    return {"status": "migrated", **stats}
