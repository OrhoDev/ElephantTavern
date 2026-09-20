"""
Universe Manager - persistent cross-session world state.

Authored baseline: worlds/{world_name}/universe.json (Studio / pack files).
Play overlay: SQLite world_play_state (deaths, unlocks, play events).

Play writes must not mutate the pack file. apply_universe_to_character and
play reads merge overlay on top of authored JSON.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

from engine.paths import data_root

def _universe_path(world_name: str) -> Path:
    return data_root() / "worlds" / world_name / "universe.json"


def _default_universe() -> dict:
    return {
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "global_events": [],
        "character_overrides": {},
        "relationship_updates": {},
        "dead_characters": [],
        "flags": {},
    }


def _world_key(world_name: str) -> str:
    return str(world_name or "").strip() or "unknown"


def _load_authored_universe(world_name: str) -> dict:
    path = _universe_path(world_name)
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return _default_universe()


def _ensure_play_table(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS world_play_state (
            world TEXT PRIMARY KEY,
            state_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )


def _load_play_universe(world_name: str) -> dict:
    from engine.memory.schema import ensure_schema, get_db_connection

    ensure_schema()
    conn = get_db_connection()
    try:
        _ensure_play_table(conn)
        row = conn.execute(
            "SELECT state_json FROM world_play_state WHERE world = ?",
            (_world_key(world_name),),
        ).fetchone()
        if not row:
            return _default_universe()
        data = json.loads(row["state_json"])
        return data if isinstance(data, dict) else _default_universe()
    except Exception:
        return _default_universe()
    finally:
        conn.close()


def _save_play_universe(world_name: str, universe: dict) -> None:
    from engine.memory.schema import ensure_schema, get_db_connection

    universe = dict(universe or {})
    universe["updated_at"] = datetime.now().isoformat()
    payload = json.dumps(universe, ensure_ascii=True, default=str)
    ensure_schema()
    conn = get_db_connection()
    try:
        _ensure_play_table(conn)
        conn.execute(
            """
            INSERT INTO world_play_state (world, state_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(world) DO UPDATE SET
                state_json = excluded.state_json,
                updated_at = excluded.updated_at
            """,
            (_world_key(world_name), payload, universe["updated_at"]),
        )
        conn.commit()
    finally:
        conn.close()


def _merge_universe(authored: dict, play: dict) -> dict:
    out = copy.deepcopy(authored) if isinstance(authored, dict) else _default_universe()
    play = play if isinstance(play, dict) else {}

    def _as_list(value):
        return [item for item in (value or []) if item]

    dead = list(dict.fromkeys(_as_list(out.get("dead_characters")) + _as_list(play.get("dead_characters"))))
    out["dead_characters"] = dead

    overrides = dict(out.get("character_overrides") or {})
    for key, incoming in (play.get("character_overrides") or {}).items():
        base = dict(overrides.get(key) or {})
        if isinstance(incoming, dict):
            merged = {**base, **incoming}
            techs = list(
                dict.fromkeys(
                    _as_list(base.get("unlocked_techniques"))
                    + _as_list(incoming.get("unlocked_techniques"))
                )
            )
            if techs:
                merged["unlocked_techniques"] = techs
            overrides[str(key)] = merged
        else:
            overrides[str(key)] = incoming
    out["character_overrides"] = overrides

    rel = dict(out.get("relationship_updates") or {})
    for key, incoming in (play.get("relationship_updates") or {}).items():
        base = dict(rel.get(key) or {}) if isinstance(rel.get(key), dict) else {}
        if isinstance(incoming, dict):
            base.update(incoming)
            rel[str(key)] = base
        else:
            rel[str(key)] = incoming
    out["relationship_updates"] = rel

    flags = dict(out.get("flags") or {})
    flags.update(play.get("flags") or {})
    out["flags"] = flags

    events = _as_list(out.get("global_events")) + _as_list(play.get("global_events"))
    out["global_events"] = events[-200:]
    if play.get("updated_at"):
        out["updated_at"] = play["updated_at"]
    return out


def get_universe_state(world_name: str, *, include_play: bool = True) -> dict:
    """Authored pack file, optionally merged with the SQLite play overlay."""
    authored = _load_authored_universe(world_name)
    if not include_play:
        return authored
    return _merge_universe(authored, _load_play_universe(world_name))


def save_universe_state(world_name: str, universe: dict) -> None:
    """Persist authored universe.json. Studio / pack writes only."""
    from engine.atomic_io import write_json_atomic

    universe = dict(universe or {})
    universe["updated_at"] = datetime.now().isoformat()
    path = _universe_path(world_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(path, universe, ensure_ascii=True, default=str)


def record_global_event(world_name: str, description: str, session_id: str = None) -> None:
    """Append a major play event to the SQLite overlay (not the pack file)."""
    universe = _load_play_universe(world_name)
    universe.setdefault("global_events", []).append({
        "timestamp": datetime.now().isoformat(),
        "description": description,
        "session_id": session_id or "unknown",
    })
    universe["global_events"] = universe["global_events"][-200:]
    _save_play_universe(world_name, universe)


def mark_character_dead(world_name: str, character_name: str, session_id: str = None) -> bool:
    """
    Persist a character death in the play overlay.
    Returns True if a new death entry was added, False if already dead/invalid.
    """
    key = (character_name or "").strip().lower().replace(" ", "_")
    if not key:
        return False

    universe = _load_play_universe(world_name)
    dead = universe.setdefault("dead_characters", [])
    if key in dead:
        return False

    dead.append(key)
    universe["dead_characters"] = dead
    universe.setdefault("character_overrides", {}).setdefault(key, {})
    _save_play_universe(world_name, universe)
    record_global_event(world_name, f"{character_name} was marked dead.", session_id=session_id)
    return True


def sync_character_progression(world_name: str, characters: list, session_id: str = None) -> dict:
    """
    Promote in-session character changes into the play overlay.

    Returns a summary dict of what was synced.
    """
    universe = _load_play_universe(world_name)
    synced = {}

    for char in characters:
        key = char.get("name", "").lower().replace(" ", "_")
        if not key:
            continue

        state = char.get("state", {})
        overrides = universe.setdefault("character_overrides", {}).setdefault(key, {})

        unlocked = state.get("unlocked_techniques", [])
        existing = overrides.get("unlocked_techniques", [])
        new_techs = [t for t in unlocked if t not in existing]
        if new_techs:
            overrides["unlocked_techniques"] = list(set(existing + unlocked))
            synced.setdefault(key, []).append(f"New techniques: {new_techs}")

        conditions = state.get("conditions", [])
        if "Incapacitated" in conditions and key not in universe.setdefault("dead_characters", []):
            universe["dead_characters"].append(key)
            synced.setdefault(key, []).append("Marked as defeated")

        form = state.get("form", "base")
        if form != "base" and form != overrides.get("form"):
            overrides["form"] = form
            synced.setdefault(key, []).append(f"Form: {form}")

        rels = state.get("relationships", {})
        if rels:
            universe.setdefault("relationship_updates", {})[key] = rels

    _save_play_universe(world_name, universe)
    return synced


def apply_universe_to_character(world_name: str, char_data: dict) -> dict:
    """
    Apply authored + play overrides to a character loaded from the base JSON.
    Called during session init to carry forward progression.
    """
    universe = get_universe_state(world_name, include_play=True)
    key = char_data.get("name", "").lower().replace(" ", "_")

    overrides = universe.get("character_overrides", {}).get(key, {})
    if not overrides:
        return char_data

    state = char_data.setdefault("state", {})

    base_unlocked = state.get("unlocked_techniques", [])
    universe_unlocked = overrides.get("unlocked_techniques", [])
    merged = list(set(base_unlocked + universe_unlocked))
    state["unlocked_techniques"] = merged

    if "form" in overrides:
        state["form"] = overrides["form"]

    rel_updates = universe.get("relationship_updates", {}).get(key, {})
    if rel_updates:
        state.setdefault("relationships", {}).update(rel_updates)

    return char_data
