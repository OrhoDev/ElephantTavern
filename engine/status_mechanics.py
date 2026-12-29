"""Status-effect mechanics — catalog-driven, RPG Maker–lite.

Library entries may include a ``mechanics`` object. Runtime still stores
``state.status_effects`` as ``{ name_or_id: turns }`` (int; ``-1`` = until cleared).

Unknown keys fall back to a small legacy map (bleeding/poisoned/… blockers)
so old saves keep working.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

ALLOWED_STATS = ("hp", "energy")


def _allowed_stat(stat: str) -> bool:
    """HP, energy, and any declared bar key (``corruption``, ``ammo``)."""
    from engine.resource_bars import is_resource_stat

    return is_resource_stat(stat)

# Pre-catalog behavior preserved for worlds that never authored library statuses.
_LEGACY_BLOCKERS = frozenset(
    {"stunned", "burnout", "paralyzed", "unconscious", "frozen", "incapacitated"}
)
_LEGACY_DOT = {
    "bleeding": 5,
    "poisoned": 10,
    "burning": 15,
}


def empty_mechanics() -> Dict[str, Any]:
    return {
        "block_techniques": False,
        "tick": None,
        "adjust": None,
        "duration_default": 3,
        "auto_expire": True,
    }


def normalize_mechanics(raw: Any) -> Dict[str, Any]:
    """Coerce authoring / API payload into a safe mechanics dict."""
    base = empty_mechanics()
    if not isinstance(raw, dict):
        return base

    base["block_techniques"] = bool(raw.get("block_techniques"))

    tick = raw.get("tick")
    if isinstance(tick, dict):
        mode = str(tick.get("mode") or "lose").strip().lower()
        if mode not in ("lose", "gain"):
            mode = "lose"
        try:
            amount = abs(int(tick.get("amount") or 0))
        except (TypeError, ValueError):
            amount = 0
        stat = str(tick.get("stat") or "hp").strip().lower()
        if not _allowed_stat(stat):
            stat = "hp"
        if amount > 0:
            base["tick"] = {"mode": mode, "amount": amount, "stat": stat}

    adjust = raw.get("adjust")
    if isinstance(adjust, dict):
        stat = str(adjust.get("stat") or "hp").strip().lower()
        if not _allowed_stat(stat):
            stat = "hp"
        try:
            delta = int(adjust.get("delta") or 0)
        except (TypeError, ValueError):
            delta = 0
        if delta != 0:
            base["adjust"] = {"stat": stat, "delta": delta}

    auto_expire = raw.get("auto_expire")
    if auto_expire is None:
        auto_expire = True
    base["auto_expire"] = bool(auto_expire)

    try:
        dur = int(raw.get("duration_default") if raw.get("duration_default") is not None else 3)
    except (TypeError, ValueError):
        dur = 3
    if not base["auto_expire"]:
        base["duration_default"] = None
    else:
        base["duration_default"] = max(1, min(dur, 999))

    return base


def _legacy_mechanics(key: str) -> Optional[Dict[str, Any]]:
    k = str(key or "").strip().lower()
    if not k:
        return None
    m = empty_mechanics()
    if k in _LEGACY_BLOCKERS:
        m["block_techniques"] = True
        m["duration_default"] = 1
        return m
    if k in _LEGACY_DOT:
        m["tick"] = {"mode": "lose", "amount": _LEGACY_DOT[k], "stat": "hp"}
        m["duration_default"] = 3
        return m
    return None


def lookup_status_entry(key: str) -> Optional[Dict[str, Any]]:
    """Find a library status by id or case-insensitive name."""
    raw = str(key or "").strip()
    if not raw:
        return None
    try:
        from engine.library_ops import get_status_effect, list_status_effects
    except Exception:
        return None

    by_id = get_status_effect(raw)
    if by_id:
        return by_id

    needle = raw.lower()
    try:
        for entry in list_status_effects():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("id") or "").lower() == needle:
                return entry
            if str(entry.get("name") or "").lower() == needle:
                return entry
    except Exception:
        return None
    return None


def status_is_known(key: str) -> bool:
    """True when a status is authored in the catalog or covered by legacy mechanics.

    Callers that take status names from model output use this to drop invented
    effects instead of storing a label with no mechanics behind it.
    """
    raw = str(key or "").strip()
    if not raw:
        return False
    if lookup_status_entry(raw) is not None:
        return True
    return _legacy_mechanics(raw) is not None


def resolve_mechanics(key: str, entry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Mechanics for a runtime status key (catalog first, then legacy)."""
    ent = entry if isinstance(entry, dict) else lookup_status_entry(key)
    if ent and isinstance(ent.get("mechanics"), dict):
        return normalize_mechanics(ent.get("mechanics"))
    legacy = _legacy_mechanics(key)
    if legacy:
        return legacy
    return empty_mechanics()


def status_blocks_techniques(status_effects: Any) -> Optional[str]:
    """Return the first active status key that blocks techniques, else None."""
    raw = status_effects if isinstance(status_effects, dict) else {}
    for key in raw:
        if not str(key).strip():
            continue
        mech = resolve_mechanics(key)
        if mech.get("block_techniques"):
            return str(key)
    return None


def _clamp_stat(stats: Dict[str, Any], stat: str) -> None:
    if stat == "hp":
        max_hp = int(stats.get("max_hp") or stats.get("hp") or 0) or 0
        cur = int(stats.get("hp") or 0)
        if max_hp > 0:
            stats["hp"] = max(0, min(cur, max_hp))
        else:
            stats["hp"] = max(0, cur)
    elif stat == "energy":
        max_e = int(stats.get("max_energy") or stats.get("energy") or 0) or 0
        cur = int(stats.get("energy") or 0)
        if max_e > 0:
            stats["energy"] = max(0, min(cur, max_e))
        else:
            stats["energy"] = max(0, cur)
    elif _allowed_stat(stat):
        cur = int(stats.get(stat) or 0)
        hi = stats.get(f"max_{stat}")
        lo = stats.get(f"min_{stat}")
        if hi is not None:
            try:
                cur = min(cur, int(hi))
            except (TypeError, ValueError):
                pass
        if lo is not None:
            try:
                cur = max(cur, int(lo))
            except (TypeError, ValueError):
                cur = max(0, cur)
        else:
            cur = max(0, cur)
        stats[stat] = cur


def _apply_adjust_once(character: Dict[str, Any], key: str, adjust: Optional[Dict[str, Any]]) -> None:
    """Apply an ``adjust`` and remember what the stat could really take."""
    state = character.setdefault("state", {})
    stats = state.get("stats")
    if not adjust or not isinstance(stats, dict):
        return
    stat = str(adjust.get("stat") or "").lower()
    before = int(stats.get(stat) or 0)
    apply_adjust(stats, adjust)
    state.setdefault("status_adjusted", {})[key.lower()] = int(stats.get(stat) or 0) - before
    _sync_after_adjust(character, stat)


def _undo_adjust(character: Dict[str, Any], key: str, adjust: Optional[Dict[str, Any]]) -> None:
    """Give back what was really taken. Saves from before the note give back it all."""
    state = character.setdefault("state", {})
    noted = state.get("status_adjusted")
    applied = noted.pop(key.lower(), None) if isinstance(noted, dict) else None
    if noted == {}:
        del state["status_adjusted"]
    if not adjust:
        return
    if applied is not None:
        adjust = {**adjust, "delta": applied}
    apply_adjust(state.get("stats"), adjust, reverse=True)
    _sync_after_adjust(character, str(adjust.get("stat") or "").lower())


def _sync_after_adjust(character: Dict[str, Any], stat: str) -> None:
    if stat == "hp":
        from engine.combat_state import sync_incapacitation_from_hp

        sync_incapacitation_from_hp(character)


def apply_adjust(stats: Dict[str, Any], adjust: Optional[Dict[str, Any]], *, reverse: bool = False) -> None:
    if not adjust or not isinstance(stats, dict):
        return
    stat = str(adjust.get("stat") or "").lower()
    if not _allowed_stat(stat):
        return
    try:
        delta = int(adjust.get("delta") or 0)
    except (TypeError, ValueError):
        return
    if reverse:
        delta = -delta
    if delta == 0:
        return
    stats[stat] = int(stats.get(stat) or 0) + delta
    _clamp_stat(stats, stat)


def apply_tick(stats: Dict[str, Any], tick: Optional[Dict[str, Any]]) -> int:
    """Apply one turn tick. Returns signed delta applied (negative = damage)."""
    if not tick or not isinstance(stats, dict):
        return 0
    mode = str(tick.get("mode") or "lose").lower()
    try:
        amount = abs(int(tick.get("amount") or 0))
    except (TypeError, ValueError):
        return 0
    if amount <= 0:
        return 0
    stat = str(tick.get("stat") or "hp").lower()
    if not _allowed_stat(stat):
        return 0
    signed = -amount if mode == "lose" else amount
    stats[stat] = int(stats.get(stat) or 0) + signed
    _clamp_stat(stats, stat)
    return signed


def default_duration_for_key(key: str) -> int:
    """Turns to store when applying a status (−1 = until cleared)."""
    mech = resolve_mechanics(key)
    if not mech.get("auto_expire"):
        return -1
    dur = mech.get("duration_default")
    try:
        return max(1, int(dur if dur is not None else 3))
    except (TypeError, ValueError):
        return 3


def tick_character_statuses(character: Dict[str, Any]) -> List[str]:
    """End-of-turn: tick DoT/regen, decrement durations, reverse adjust on expiry.

    Returns human-readable event snippets (may be empty).
    """
    events: List[str] = []
    state = character.setdefault("state", {})
    if not isinstance(state, dict):
        return events
    statuses = state.setdefault("status_effects", {})
    if not isinstance(statuses, dict):
        return events
    stats = state.setdefault("stats", {})
    if not isinstance(stats, dict):
        stats = {}
        state["stats"] = stats

    name = str(character.get("name") or "Character")

    for effect in list(statuses.keys()):
        turns_raw = statuses.get(effect)
        if isinstance(turns_raw, dict):
            raw_turns = (
                turns_raw.get("turns")
                if turns_raw.get("turns") is not None
                else turns_raw.get("duration")
                if turns_raw.get("duration") is not None
                else turns_raw.get("remaining")
                if turns_raw.get("remaining") is not None
                else 0
            )
            try:
                turns = int(raw_turns)
            except (TypeError, ValueError):
                turns = 0
        else:
            try:
                turns = int(turns_raw)
            except (TypeError, ValueError):
                turns = 0

        mech = resolve_mechanics(effect)
        signed = apply_tick(stats, mech.get("tick"))
        if signed:
            verb = "lost" if signed < 0 else "regained"
            events.append(f"{name} {verb} {abs(signed)} {mech['tick']['stat']} from {effect}")
            tick_stat = str((mech.get("tick") or {}).get("stat") or "hp").lower()
            if tick_stat == "hp":
                from engine.combat_state import sync_incapacitation_from_hp

                sync_incapacitation_from_hp(character)

        if not mech.get("auto_expire") or turns < 0:
            # Until cleared — keep key, do not decrement.
            if turns >= 0 and not mech.get("auto_expire"):
                statuses[effect] = -1
            continue

        turns -= 1
        if turns <= 0:
            _undo_adjust(character, str(effect), mech.get("adjust"))
            del statuses[effect]
            conditions = state.get("conditions")
            if isinstance(conditions, list):
                state["conditions"] = [
                    c for c in conditions if str(c).lower() != str(effect).lower()
                ]
            events.append(f"{effect} wore off on {name}")
        else:
            statuses[effect] = turns

    return events


def apply_status_to_character(
    character: Dict[str, Any],
    effect_key: str,
    *,
    duration: Optional[int] = None,
) -> Tuple[str, int]:
    """Apply/refresh a status. Returns (stored_key, turns_stored)."""
    key = str(effect_key or "").strip()
    if not key:
        raise ValueError("effect name required")

    entry = lookup_status_entry(key)
    store_key = str((entry or {}).get("name") or (entry or {}).get("id") or key).strip() or key
    mech = resolve_mechanics(store_key, entry)

    if duration is None:
        turns = default_duration_for_key(store_key)
    else:
        try:
            turns = int(duration)
        except (TypeError, ValueError):
            turns = default_duration_for_key(store_key)
        if not mech.get("auto_expire"):
            turns = -1
        elif turns < 0:
            turns = -1

    state = character.setdefault("state", {})
    statuses = state.setdefault("status_effects", {})
    state.setdefault("stats", {})
    already = store_key in statuses or any(
        str(k).lower() == store_key.lower() for k in statuses
    )
    # Drop prior casing variants.
    for k in list(statuses.keys()):
        if str(k).lower() == store_key.lower() and k != store_key:
            del statuses[k]

    if not already:
        _apply_adjust_once(character, store_key, mech.get("adjust"))

    statuses[store_key] = turns

    conditions = state.setdefault("conditions", [])
    if isinstance(conditions, list) and not any(
        str(c).lower() == store_key.lower() for c in conditions
    ):
        conditions.append(store_key)

    return store_key, turns


def remove_status_from_character(
    character: Dict[str, Any],
    effect_key: str,
) -> Optional[str]:
    """Clear a status early. Returns the removed key, or None when not present.

    Reverses an ``adjust`` the same way expiry does, and also clears legacy
    saves where the effect only ever reached ``state.conditions``.
    """
    key = str(effect_key or "").strip()
    if not key or not isinstance(character, dict):
        return None
    needle = key.lower()
    state = character.setdefault("state", {})
    statuses = state.get("status_effects")
    removed: Optional[str] = None

    if isinstance(statuses, dict):
        for stored in list(statuses.keys()):
            if str(stored).lower() != needle:
                continue
            mech = resolve_mechanics(str(stored))
            _undo_adjust(character, str(stored), mech.get("adjust"))
            del statuses[stored]
            removed = str(stored)

    conditions = state.get("conditions")
    if isinstance(conditions, list):
        kept = [c for c in conditions if str(c).lower() != needle]
        if len(kept) != len(conditions):
            state["conditions"] = kept
            removed = removed or key

    return removed
