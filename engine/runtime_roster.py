"""Session-bootstrap roster helpers (ensure/inject/tag/dedupe/finalize).

Turn-time snapshot merge lives in ``engine.roster_merge``. Prompt identity lives
in ``engine.context.roster_labels``. This module is the play/init roster path
so ``engine.chat_import`` does not import ``api.init_runtime``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.state_manager import StateManager


def finalize_character_dm_roster(
    active_chars: List[Dict[str, Any]],
    *,
    user_character_id: str,
    persona_id: str,
    target_char_id: str,
) -> List[Dict[str, Any]]:
    """Ensure the DM target is an NPC and the persona is the sole player row."""
    from engine.context import character_matches_user_token

    ut = str(user_character_id or "").strip().lower()
    pid = str(persona_id or "").strip().lower()
    tid = str(target_char_id or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for raw in active_chars or []:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        cid = str(row.get("character_id") or row.get("char_key") or "").strip().lower()
        if tid and cid == tid:
            row.pop("is_player", None)
            if str(row.get("type") or "").strip().lower() == "persona":
                row["type"] = "character"
        elif (ut and character_matches_user_token(row, ut)) or (pid and character_matches_user_token(row, pid)):
            row["is_player"] = True
            if pid and character_matches_user_token(row, pid):
                row["type"] = "persona"
        else:
            row.pop("is_player", None)
        out.append(row)
    return out


def _player_row_has_mechanics(row: Dict[str, Any]) -> bool:
    st = row.get("state") if isinstance(row.get("state"), dict) else {}
    return bool(row.get("persona_instance")) or bool(row.get("base_techniques")) or bool(st.get("stats"))


def tag_session_roster(
    characters: List[Dict[str, Any]],
    user_character: str = "",
    persona_id: str = "",
) -> List[Dict[str, Any]]:
    """Mark the session player (`is_player`) and personas (`type: persona`) for UI and NPC logic."""
    from engine.context import character_matches_user_token

    ut = str(user_character or "").strip().lower()
    pid = str(persona_id or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for raw in characters or []:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        is_player = False
        if ut and character_matches_user_token(row, ut):
            is_player = True
        elif pid and character_matches_user_token(row, pid):
            is_player = True
        if is_player:
            row["is_player"] = True
            if _player_row_has_mechanics(row):
                row["type"] = "character"
            elif pid and character_matches_user_token(row, pid):
                row["type"] = "persona"
            elif str(row.get("type") or "").strip().lower() == "persona":
                row["type"] = "persona"
        else:
            row.pop("is_player", None)
            if not str(row.get("_presence_origin") or "").strip():
                row["_presence_origin"] = "session"
        out.append(row)
    return out


def tag_init_scene_locals(
    characters: List[Dict[str, Any]],
    *,
    scene: str,
    state_manager: Any = None,
) -> List[Dict[str, Any]]:
    """Deploy cast who belong at the start scene are locals, not traveling party.

    ``tag_session_roster`` marks every non-player as ``session``. Session origin
    travels on a macro site change. A workplace NPC listed only because they
    open the scene (toll officer at the gate) must stay when the player leaves
    unless the line brings them.
    """
    from engine.location.tree import build_location_index
    from engine.presence.occupancy import _authored_belongs_at_site

    label = str(scene or "").strip()
    if not label or not characters:
        return list(characters or [])
    authored = getattr(state_manager, "locations", None) if state_manager is not None else None
    index = build_location_index(authored if isinstance(authored, list) else [])
    world = getattr(state_manager, "characters", None) if state_manager is not None else None
    if not isinstance(world, dict):
        world = {}
    out: List[Dict[str, Any]] = []
    for raw in characters or []:
        if not isinstance(raw, dict):
            continue
        row = dict(raw)
        if row.get("is_player"):
            out.append(row)
            continue
        origin = str(row.get("_presence_origin") or "").strip().lower()
        if origin and origin != "session":
            out.append(row)
            continue
        key = str(row.get("character_id") or row.get("char_key") or "").strip()
        record = world.get(key) if key else None
        if not isinstance(record, dict):
            name = str(row.get("name") or "").strip().lower()
            record = next(
                (
                    data
                    for data in world.values()
                    if isinstance(data, dict)
                    and str(data.get("name") or "").strip().lower() == name
                ),
                None,
            )
        if isinstance(record, dict) and _authored_belongs_at_site(record, label, index):
            row["_presence_origin"] = "occupancy"
        out.append(row)
    return out


def _roster_row_id(row: Dict[str, Any]) -> str:
    return str(row.get("character_id") or row.get("char_key") or "").strip().lower()


def _roster_row_score(row: Dict[str, Any]) -> int:
    score = len(row)
    if row.get("is_player"):
        score += 100
    if row.get("persona_instance"):
        score += 50
    if str(row.get("type") or "").strip().lower() == "persona":
        score += 25
    if _player_row_has_mechanics(row):
        score += 10
    return score


def dedupe_active_chars(active_chars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collapse duplicate roster rows that share the same character id."""
    best: Dict[str, Dict[str, Any]] = {}
    loose: List[Dict[str, Any]] = []
    for raw in active_chars or []:
        if not isinstance(raw, dict):
            continue
        cid = _roster_row_id(raw)
        if not cid:
            loose.append(raw)
            continue
        prev = best.get(cid)
        if prev is None or _roster_row_score(raw) > _roster_row_score(prev):
            best[cid] = raw
    return loose + list(best.values())


def upsert_active_char(active_chars: List[Dict[str, Any]], row: Dict[str, Any]) -> None:
    """Replace an existing roster row by id, or append when missing."""
    rid = _roster_row_id(row)
    if rid:
        for i, raw in enumerate(active_chars):
            if not isinstance(raw, dict):
                continue
            if _roster_row_id(raw) == rid:
                active_chars[i] = row
                return
    if row not in active_chars:
        active_chars.append(row)


def runtime_char_record_ready(ch: Any) -> bool:
    """True when state.get_character returned a hydrated runtime record."""
    if not isinstance(ch, dict) or not ch:
        return False
    return bool(
        str(ch.get("name") or "").strip()
        or str(ch.get("character_id") or "").strip()
        or str(ch.get("char_key") or "").strip()
        or ch.get("state")
        or ch.get("appearance")
        or ch.get("combat_profile")
        or ch.get("base_techniques")
    )


def materialize_character_from_library(state: StateManager, token: str) -> Optional[Dict[str, Any]]:
    """Load a full card from library/characters.json and seed runtime state."""
    t = str(token or "").strip().lower()
    if not t:
        return None
    try:
        from engine.studio.library_manager import load_character

        world = str(getattr(state, "world_name", "") or "").strip().lower()
        loaded = load_character(world, t) or load_character("standalone", t)
    except Exception:
        return None
    if not isinstance(loaded, dict) or not loaded:
        return None
    seeded = dict(loaded)
    cid = str(seeded.get("character_id") or seeded.get("char_key") or t).strip().lower()
    seeded["character_id"] = cid
    seeded.setdefault("char_key", cid)
    if not str(seeded.get("name") or "").strip():
        seeded["name"] = t.replace("_", " ").title()
    state.characters[cid] = seeded
    hydrated = state.get_character(cid)
    return hydrated if runtime_char_record_ready(hydrated) else seeded


def resolve_runtime_character_token(state: StateManager, token: str) -> Optional[Dict[str, Any]]:
    """
    Resolve a character from any common token form:
    - canonical key / character_id / char_key
    - exact display name
    - loose contains match
    Worlds like ashfall_crossing keep empty {} stubs in characters.json; those must hydrate from library.
    """
    t = str(token or "").strip().lower()
    if not t:
        return None

    lib_char = materialize_character_from_library(state, t)
    if lib_char is not None:
        return lib_char

    ch = state.get_character(t)
    if runtime_char_record_ready(ch):
        return ch

    chars = getattr(state, "characters", {}) or {}
    for k, v in chars.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("character_id") or v.get("char_key") or "").strip().lower()
        nm = str(v.get("name") or "").strip().lower()
        rk = str(k or "").strip().lower()
        if t in {cid, nm, rk}:
            resolved = state.get_character(rk)
            if runtime_char_record_ready(resolved):
                return resolved
            return materialize_character_from_library(state, rk)
    for k, v in chars.items():
        if not isinstance(v, dict):
            continue
        cid = str(v.get("character_id") or v.get("char_key") or "").strip().lower()
        nm = str(v.get("name") or "").strip().lower()
        rk = str(k or "").strip().lower()
        if (cid and t in cid) or (nm and t in nm):
            resolved = state.get_character(rk)
            if runtime_char_record_ready(resolved):
                return resolved
            return materialize_character_from_library(state, rk)
    return None


def ensure_runtime_user_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    user_character_id: str,
    persona_character: Optional[Dict[str, Any]] = None,
    persona_id: str = "",
) -> None:
    """
    Guarantee the player character exists in runtime roster/context.
    Fixes sessions where user_character is a persona id not present in world stubs.
    """
    user_id = str(user_character_id or "").strip().lower()
    if not user_id:
        return

    pid = str(persona_id or "").strip().lower()
    world = str(getattr(state, "world_name", "") or "").strip().lower()
    if pid and user_id == pid and world and world != "standalone":
        from engine.player_instance import hydrate_persona_instance_in_state
        from engine.character_vitals import ensure_character_stats

        hydrated = hydrate_persona_instance_in_state(state, world, pid)
        if hydrated is not None:
            hydrated["is_player"] = True
            ensure_character_stats(hydrated, state.config)
            upsert_active_char(active_chars, hydrated)
            return

    from engine.context import character_matches_user_token

    for row in active_chars or []:
        if not isinstance(row, dict):
            continue
        if character_matches_user_token(row, user_id) and _player_row_has_mechanics(row):
            # The saved sheet is the playthrough. The world card must not
            # replace its HP, pocket, or conditions on load.
            row["is_player"] = True
            return

    user_char_data = resolve_runtime_character_token(state, user_id)
    if user_char_data is None and isinstance(persona_character, dict):
        seeded = dict(persona_character)
        if not str(seeded.get("name") or "").strip():
            seeded["name"] = user_id.replace("_", " ").title()
        seeded["character_id"] = user_id
        state.characters[user_id] = seeded
        user_char_data = state.get_character(user_id)

    if user_char_data is not None:
        user_char_data["is_player"] = True
        if _player_row_has_mechanics(user_char_data):
            user_char_data["type"] = "character"
            if pid:
                user_char_data["persona_id"] = pid
                user_char_data["persona_instance"] = True
        elif isinstance(persona_character, dict) or str(user_char_data.get("type") or "").strip().lower() == "persona":
            user_char_data["type"] = "persona"
        upsert_active_char(active_chars, user_char_data)


def inject_runtime_npc_character(
    state: StateManager,
    active_chars: List[Dict[str, Any]],
    npc_id: str,
    npc_character: Optional[Dict[str, Any]] = None,
) -> None:
    """Ensure direct-message target exists as an active NPC in runtime roster."""
    nid = str(npc_id or "").strip().lower()
    if not nid:
        return
    npc_data = resolve_runtime_character_token(state, nid)
    if npc_data is None and isinstance(npc_character, dict):
        seeded = dict(npc_character)
        if not str(seeded.get("name") or "").strip():
            seeded["name"] = nid.replace("_", " ").title()
        seeded["character_id"] = nid
        state.characters[nid] = seeded
        npc_data = state.get_character(nid)
        if npc_data is None:
            seeded.setdefault("state", {})
            seeded["state"].setdefault("stats", {"hp": 100, "max_hp": 100, "energy": 100, "max_energy": 100})
            seeded["state"].setdefault("cooldowns", {})
            npc_data = seeded
    if npc_data is not None:
        upsert_active_char(active_chars, npc_data)
