"""Combat and scene-presence helpers.

Incapacitation / vitals display live in ``incapacitation``. Occupancy encounters
live in ``encounter`` (also imported as ``engine.encounter``).
"""

from engine.combat_state.incapacitation import (
    build_combat_status_block,
    format_vitals_line,
    is_defeated,
    resource_labels,
    strip_defeated_from_narration_document,
    suppress_defeated_dialogue,
    sync_incapacitation_from_hp,
)

__all__ = [
    "build_combat_status_block",
    "format_vitals_line",
    "is_defeated",
    "resource_labels",
    "strip_defeated_from_narration_document",
    "suppress_defeated_dialogue",
    "sync_incapacitation_from_hp",
]
