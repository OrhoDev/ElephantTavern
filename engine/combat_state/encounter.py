"""Occupancy encounters — re-export from ``engine.presence.occupancy``."""

from __future__ import annotations

from engine.presence.config import encounters_enabled
from engine.presence.occupancy import (
    ENCOUNTER_COOLDOWN_TURNS,
    MAX_OCCUPANTS_PER_ARRIVAL,
    clear_pending_encounter,
    drop_locals_before_site_transfer,
    drop_old_site_occupants,
    encounter_blocker,
    finalize_site_transfer,
    find_occupants,
    force_encounter,
    pending_encounter_directive,
    try_schedule_encounter,
)

__all__ = [
    "ENCOUNTER_COOLDOWN_TURNS",
    "MAX_OCCUPANTS_PER_ARRIVAL",
    "clear_pending_encounter",
    "drop_locals_before_site_transfer",
    "drop_old_site_occupants",
    "encounter_blocker",
    "encounters_enabled",
    "finalize_site_transfer",
    "find_occupants",
    "force_encounter",
    "pending_encounter_directive",
    "try_schedule_encounter",
]
