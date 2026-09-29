"""Active scene roster mutations (spawn / despawn) — re-export from ``engine.presence``."""

from __future__ import annotations

from engine.presence.roster import (
    add_entity_to_active_scene,
    is_entity_in_active_scene,
    remove_entity_from_active_scene,
    resolve_world_entity_key,
)

__all__ = [
    "add_entity_to_active_scene",
    "is_entity_in_active_scene",
    "remove_entity_from_active_scene",
    "resolve_world_entity_key",
]
