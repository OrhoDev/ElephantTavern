"""Public location API (scene tree, travel extraction, commits)."""

from engine.location.display import (
    build_session_snapshot_text,
    format_location_display,
    off_scene_location_clause,
    scene_display_from_context,
)
from engine.location.roster import (
    build_roster_location_map,
    collect_scene_character_locations,
    location_from_attrs,
    lookup_roster_location,
)
from engine.location.session import (
    location_is_fixture_or_threshold,
    location_is_room_or_threshold,
    register_session_location,
)
from engine.location.resolve import (
    apply_resolved_turn_scene_move,
    player_location_label_from_extractions,
    resolve_turn_scene_move,
    scene_committed_this_turn,
    sync_turn_scene_from_resolve,
)
from engine.location.travel import (
    analyst_location_corroborated,
    apply_explicit_location_move,
    commit_scene_move,
    extractions_committed_location,
    extract_explicit_location_label,
    finalize_soft_travel_as_durable,
    infer_scene_label_from_story_prose,
    player_location_extract_is_actionable,
    same_location_label,
    should_skip_location_transfer,
    try_narrator_scene_safety_net,
    turn_establishes_place,
    turn_supports_analyst_location,
)
from engine.location.tree import (
    belongs_at_site,
    build_location_index,
    location_index_from_context,
    loose_location_key,
    resolve_location_node,
    same_site,
    site_key,
)

__all__ = [
    "apply_resolved_turn_scene_move",
    "analyst_location_corroborated",
    "apply_explicit_location_move",
    "belongs_at_site",
    "build_location_index",
    "build_roster_location_map",
    "build_session_snapshot_text",
    "collect_scene_character_locations",
    "commit_scene_move",
    "extractions_committed_location",
    "extract_explicit_location_label",
    "finalize_soft_travel_as_durable",
    "format_location_display",
    "infer_scene_label_from_story_prose",
    "location_from_attrs",
    "location_index_from_context",
    "location_is_fixture_or_threshold",
    "location_is_room_or_threshold",
    "loose_location_key",
    "lookup_roster_location",
    "off_scene_location_clause",
    "player_location_extract_is_actionable",
    "player_location_label_from_extractions",
    "register_session_location",
    "resolve_turn_scene_move",
    "scene_committed_this_turn",
    "sync_turn_scene_from_resolve",
    "resolve_location_node",
    "same_location_label",
    "same_site",
    "scene_display_from_context",
    "should_skip_location_transfer",
    "site_key",
    "try_narrator_scene_safety_net",
    "turn_establishes_place",
    "turn_supports_analyst_location",
]
