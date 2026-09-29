"""Scene presence: roster, occupancy, travel hooks."""

from __future__ import annotations

from engine.presence.config import (
    DEFAULT_COOLDOWN_TURNS,
    DEFAULT_MAX_ARRIVALS,
    encounter_cooldown_turns,
    encounter_max_arrivals,
    encounters_enabled,
)
from engine.presence.occupancy import (
    ENCOUNTER_COOLDOWN_TURNS,
    MAX_OCCUPANTS_PER_ARRIVAL,
    clear_pending_encounter,
    drop_locals_before_site_transfer,
    drop_old_site_occupants,
    encounter_blocker,
    finalize_site_transfer,
    find_occupants,
    find_occupants_with_meta,
    force_encounter,
    pending_encounter_directive,
    try_schedule_encounter,
)
from engine.presence.roster import (
    add_entity_to_active_scene,
    is_entity_in_active_scene,
    remove_entity_from_active_scene,
    resolve_world_entity_key,
)
from engine.presence.commit import after_scene_commit
from engine.presence.travel import (
    append_occupancy_turn_events,
    on_scene_committed,
    stamp_player_on_scene_commit,
)

__all__ = [
    "DEFAULT_COOLDOWN_TURNS",
    "DEFAULT_MAX_ARRIVALS",
    "ENCOUNTER_COOLDOWN_TURNS",
    "MAX_OCCUPANTS_PER_ARRIVAL",
    "add_entity_to_active_scene",
    "after_scene_commit",
    "append_occupancy_turn_events",
    "clear_pending_encounter",
    "drop_locals_before_site_transfer",
    "drop_old_site_occupants",
    "encounter_blocker",
    "encounter_cooldown_turns",
    "encounter_max_arrivals",
    "encounters_enabled",
    "finalize_site_transfer",
    "find_occupants",
    "find_occupants_with_meta",
    "force_encounter",
    "is_entity_in_active_scene",
    "on_scene_committed",
    "pending_encounter_directive",
    "remove_entity_from_active_scene",
    "resolve_world_entity_key",
    "stamp_player_on_scene_commit",
    "try_schedule_encounter",
]
