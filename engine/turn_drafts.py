"""Turn-log draft shape: promote legacy panels into editable drafts[].

HTTP regen and import/demo seeds share this helper so engine never imports
``api.play_runtime``.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Optional

TURN_DRAFT_FIELDS = (
    "scene",
    "panels",
    "narration_text",
    "characters",
    "world_state",
    "music_mood",
    "api_status",
    "tokens",
    "turn_count",
    "event_log",
    "diagnostics",
    "chrono",
    "global_inventory",
    "scene_plan",
    "roll_line",
)

# Callers that imported the private names from play_runtime keep working.
_TURN_DRAFT_FIELDS = TURN_DRAFT_FIELDS


def draft_payload_from_turn_data(turn_data: Dict[str, Any]) -> Dict[str, Any]:
    return {k: copy.deepcopy(turn_data.get(k)) for k in TURN_DRAFT_FIELDS}


def active_draft_from_entry(turn_entry: Dict[str, Any]) -> tuple[Optional[Dict[str, Any]], int]:
    drafts = turn_entry.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        return None, 0
    idx = int(turn_entry.get("active_draft_index") or 0)
    if idx < 0:
        idx = 0
    if idx >= len(drafts):
        idx = len(drafts) - 1
    turn_entry["active_draft_index"] = idx
    return drafts[idx], idx


def sync_turn_entry_active_fields(turn_entry: Dict[str, Any]) -> None:
    active_draft, _idx = active_draft_from_entry(turn_entry)
    if not active_draft:
        return
    for field in TURN_DRAFT_FIELDS:
        turn_entry[field] = copy.deepcopy(active_draft.get(field))


def ensure_turn_entry_drafts(turn_entry: Dict[str, Any]) -> None:
    """Bootstrap / legacy turns may only have top-level panels — promote to drafts."""
    if isinstance(turn_entry.get("drafts"), list) and turn_entry["drafts"]:
        return
    panels = turn_entry.get("panels")
    if not isinstance(panels, list) or not panels:
        return
    turn_entry["drafts"] = [
        {
            "panels": copy.deepcopy(panels),
            "scene": str(turn_entry.get("scene") or ""),
        }
    ]
    turn_entry["active_draft_index"] = 0
    sync_turn_entry_active_fields(turn_entry)


_draft_payload_from_turn_data = draft_payload_from_turn_data
_active_draft_from_entry = active_draft_from_entry
_sync_turn_entry_active_fields = sync_turn_entry_active_fields
_ensure_turn_entry_drafts = ensure_turn_entry_drafts
