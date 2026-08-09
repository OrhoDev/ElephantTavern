"""
Universe Manager - persistent cross-session world state.

Stores global facts that survive individual session boundaries:
  - Which characters are alive/dead
  - Major world events that have occurred
  - Relationship shifts that should carry forward
  - Unlocked techniques / progression milestones

Storage: worlds/{world_name}/universe.json
"""

import json
from pathlib import Path
from datetime import datetime

from engine.paths import data_root

ROOT_DIR = data_root()


def _universe_path(world_name: str) -> Path:
    return ROOT_DIR / "worlds" / world_name / "universe.json"


def _default_universe() -> dict:
    return {
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
        "global_events": [],           # [{timestamp, description, session_id}]
        "character_overrides": {},      # {char_key: {stats_delta, unlocked_techniques, conditions}}
        "relationship_updates": {},     # {char_key: {target: new_status}}
        "dead_characters": [],          # [char_key, ...]
        "flags": {},                    # arbitrary key-value flags
    }


def get_universe_state(world_name: str) -> dict:
    """Load the universe file, or return a fresh default."""
    path = _universe_path(world_name)
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return _default_universe()
    return _default_universe()


def save_universe_state(world_name: str, universe: dict) -> None:
    """Persist the universe state to disk."""
    universe["updated_at"] = datetime.now().isoformat()
    path = _universe_path(world_name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(universe, f, indent=2, default=str)


def record_global_event(world_name: str, description: str, session_id: str = None) -> None:
    """Append a major event to the universe timeline."""
    universe = get_universe_state(world_name)
    universe["global_events"].append({
        "timestamp": datetime.now().isoformat(),
        "description": description,
        "session_id": session_id or "unknown",
    })
    # Keep last 200 events
    universe["global_events"] = universe["global_events"][-200:]
    save_universe_state(world_name, universe)


def mark_character_dead(world_name: str, character_name: str, session_id: str = None) -> bool:
    """
    Persist a character death immediately in universe.json.
    Returns True if a new death entry was added, False if already dead/invalid.
    """
    key = (character_name or "").strip().lower().replace(" ", "_")
    if not key:
        return False

    universe = get_universe_state(world_name)
    dead = universe.setdefault("dead_characters", [])
    if key in dead:
        return False

    dead.append(key)
    universe["dead_characters"] = dead
    universe["character_overrides"].setdefault(key, {})
    save_universe_state(world_name, universe)
    record_global_event(world_name, f"{character_name} was marked dead.", session_id=session_id)
    return True


def sync_character_progression(world_name: str, characters: list, session_id: str = None) -> dict:
    """
    Take the current in-session character states and promote meaningful
    changes to the universe layer.

    Returns a summary dict of what was synced.
    """
    universe = get_universe_state(world_name)
    synced = {}

    for char in characters:
        key = char.get("name", "").lower().replace(" ", "_")
        if not key:
            continue

        state = char.get("state", {})
        overrides = universe["character_overrides"].setdefault(key, {})

        # Track unlocked techniques
        unlocked = state.get("unlocked_techniques", [])
        existing = overrides.get("unlocked_techniques", [])
        new_techs = [t for t in unlocked if t not in existing]
        if new_techs:
            overrides["unlocked_techniques"] = list(set(existing + unlocked))
            synced.setdefault(key, []).append(f"New techniques: {new_techs}")

        # Track conditions (persistent ones like 'Incapacitated')
        conditions = state.get("conditions", [])
        if "Incapacitated" in conditions and key not in universe["dead_characters"]:
            universe["dead_characters"].append(key)
            synced.setdefault(key, []).append("Marked as defeated")

        # Track form changes
        form = state.get("form", "base")
        if form != "base" and form != overrides.get("form"):
            overrides["form"] = form
            synced.setdefault(key, []).append(f"Form: {form}")

        # Track relationship updates
        rels = state.get("relationships", {})
        if rels:
            universe["relationship_updates"][key] = rels

    save_universe_state(world_name, universe)
    return synced


def apply_universe_to_character(world_name: str, char_data: dict) -> dict:
    """
    Apply universe-level overrides to a character loaded from the base JSON.
    Called during session init to carry forward progression.
    """
    universe = get_universe_state(world_name)
    key = char_data.get("name", "").lower().replace(" ", "_")

    overrides = universe.get("character_overrides", {}).get(key, {})
    if not overrides:
        return char_data

    state = char_data.setdefault("state", {})

    # Merge unlocked techniques
    base_unlocked = state.get("unlocked_techniques", [])
    universe_unlocked = overrides.get("unlocked_techniques", [])
    merged = list(set(base_unlocked + universe_unlocked))
    state["unlocked_techniques"] = merged

    # Apply form override
    if "form" in overrides:
        state["form"] = overrides["form"]

    # Apply relationship updates
    rel_updates = universe.get("relationship_updates", {}).get(key, {})
    if rel_updates:
        state.setdefault("relationships", {}).update(rel_updates)

    return char_data
