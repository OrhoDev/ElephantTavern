"""World-bound persona instances: portable mind + per-world mechanics patch."""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from engine import authoring
from engine import character_storage as cs

_MECHANICS_PATCH_KEYS = (
    "base_techniques",
    "inventory",
    "world_fields",
    "goals",
    "enemies",
    "combat_behavior",
    "state",
)


def _clean_str(value: Any) -> str:
    return str(value or "").strip()


def default_stats_from_system_math(system_math: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Derive baseline vitals from world config system_math."""
    sm = system_math if isinstance(system_math, dict) else {}
    max_hp = int(sm.get("base_max_health") or 100)
    max_energy = int(sm.get("base_max_energy") or 100)
    return {
        "hp": max_hp,
        "max_hp": max_hp,
        "energy": max_energy,
        "max_energy": max_energy,
    }


def load_world_config(world_id: str) -> Dict[str, Any]:
    wid = _clean_str(world_id).lower()
    if not wid:
        return {}
    path = authoring.WORLDS_DIR / wid / "config.json"
    if not path.is_file():
        return {}
    try:
        import json

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _empty_persona_mechanics_patch(world_id: str) -> Dict[str, Any]:
    """Baseline mechanics patch for a new persona world instance."""
    cfg = load_world_config(world_id)
    sm = cfg.get("system_math") if isinstance(cfg.get("system_math"), dict) else {}
    return {
        "type": "persona",
        "persona_instance": True,
        "base_techniques": [],
        "inventory": [],
        "world_fields": {},
        "goals": [],
        "enemies": [],
        "state": {"stats": default_stats_from_system_math(sm)},
    }


def _extract_patch_body(entry: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(entry, dict):
        return {}
    body = entry.get("_patch")
    return copy.deepcopy(body) if isinstance(body, dict) else {}


def _fill_missing_dict(target: Dict[str, Any], source: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(target)
    for key, val in source.items():
        if key not in out or out[key] in (None, "", [], {}):
            out[key] = copy.deepcopy(val)
    return out


def _fill_missing_patch(existing: Dict[str, Any], template_patch: Dict[str, Any]) -> Dict[str, Any]:
    """Merge template into existing patch without overwriting user edits."""
    out = copy.deepcopy(existing)
    for key in _MECHANICS_PATCH_KEYS:
        if key not in template_patch:
            continue
        src = template_patch[key]
        if key == "world_fields" and isinstance(src, dict):
            cur = out.get("world_fields") if isinstance(out.get("world_fields"), dict) else {}
            out["world_fields"] = {**copy.deepcopy(src), **cur}
            continue
        if key == "state" and isinstance(src, dict):
            cur_st = out.get("state") if isinstance(out.get("state"), dict) else {}
            merged_st = copy.deepcopy(cur_st)
            for sk, sv in src.items():
                if sk == "stats" and isinstance(sv, dict):
                    cur_stats = merged_st.get("stats") if isinstance(merged_st.get("stats"), dict) else {}
                    merged_st["stats"] = {**copy.deepcopy(sv), **cur_stats}
                elif sk not in merged_st or merged_st[sk] in (None, "", [], {}):
                    merged_st[sk] = copy.deepcopy(sv)
            out["state"] = merged_st
            continue
        if key not in out or out[key] in (None, "", [], {}):
            out[key] = copy.deepcopy(src)
    return out


def build_persona_instance_patch(
    world_id: str,
    existing_patch: Optional[Dict[str, Any]] = None,
    *,
    fill_missing_only: bool = False,
) -> Dict[str, Any]:
    """
    Build mechanics patch for a persona world instance.
    When fill_missing_only, preserve existing patch values (re-provision).
    """
    template_patch = _empty_persona_mechanics_patch(world_id)

    existing = copy.deepcopy(existing_patch) if isinstance(existing_patch, dict) else {}
    if fill_missing_only and existing:
        merged = _fill_missing_patch(existing, template_patch)
    else:
        merged = template_patch

    merged["type"] = "persona"
    merged["persona_instance"] = True
    return merged


def is_persona_instance_entry(world_id: str, char_id: str) -> bool:
    """True when library persona has a world-local instance entry."""
    wid = _clean_str(world_id).lower()
    cid = _clean_str(char_id)
    if not wid or not cid or wid == cs.STANDALONE_SLUG:
        return False
    base = cs.load_library_character(cid)
    if not isinstance(base, dict) or str(base.get("type") or "").strip().lower() != "persona":
        return False
    entry = cs.load_world_entry(wid, cid)
    if not isinstance(entry, dict):
        return False
    if entry.get("is_override"):
        patch = entry
    else:
        patch = _extract_patch_body(entry)
    if patch.get("persona_instance") is True:
        return True
    if isinstance(entry, dict) and (entry.get("_link") or entry.get("_patch")):
        return True
    return False


def hydrate_persona_instance_in_state(state: Any, world_id: str, persona_id: str) -> Optional[Dict[str, Any]]:
    """
    Inject merged persona+patch row into StateManager.characters after disk provision.
    Returns merged character dict when successful.
    """
    from engine.studio.library_manager import load_character

    wid = _clean_str(world_id).lower()
    pid = _clean_str(persona_id)
    if not wid or not pid or wid == cs.STANDALONE_SLUG:
        return None

    merged = load_character(wid, pid)
    if not isinstance(merged, dict):
        return None

    merged = copy.deepcopy(merged)
    merged["character_id"] = pid
    merged["char_key"] = pid
    merged["persona_instance"] = True
    merged["persona_id"] = pid

    chars = getattr(state, "characters", None)
    if isinstance(chars, dict):
        chars[pid] = merged
    return merged


def list_persona_instances_for_world(world_id: str) -> List[Dict[str, Any]]:
    """List provisioned persona instances in a world."""
    from engine.studio.library_manager import character_link_mode, load_character
    from engine.studio.media_manager import resolve_play_portrait_url

    wid = _clean_str(world_id).lower()
    if not wid or wid == cs.STANDALONE_SLUG:
        return []

    out: List[Dict[str, Any]] = []
    for cid in cs.list_world_character_ids(wid):
        if not is_persona_instance_entry(wid, cid):
            continue
        merged = load_character(wid, cid) or {}
        name = _clean_str(merged.get("name")) or cid
        port_url = resolve_play_portrait_url(merged.get("portrait"), wid, cid) or ""
        out.append(
            {
                "world_id": wid,
                "char_id": cid,
                "persona_id": cid,
                "name": name,
                "portrait": port_url,
                "link_mode": character_link_mode(wid, cid),
            }
        )
    return sorted(out, key=lambda r: str(r.get("name") or "").lower())
