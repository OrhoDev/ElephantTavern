"""Public location API (scene tree and commits)."""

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
    is_named_site_cue,
    location_is_fixture_or_threshold,
    location_is_room_or_threshold,
    register_session_location,
)
from engine.location.resolve import (
    apply_resolved_turn_scene_move,
    close_pending_soft_travel_on_request_path,
    ensure_scene_commit_after_analyst,
    player_location_label_from_extractions,
    resolve_scene_after_analyst,
    resolve_turn_scene_move,
    scene_committed_this_turn,
    sync_turn_scene_from_resolve,
)
from engine.location.travel import (
    analyst_location_corroborated,
    commit_scene_move,
    extractions_committed_location,
    player_location_extract_is_actionable,
    same_location_label,
    should_skip_location_transfer,
)
from engine.location.tree import (
    authored_place_named_against,
    authored_places_named_in_text,
    belongs_at_site,
    build_location_index,
    location_index_from_context,
    loose_location_key,
    resolve_location_node,
    same_site,
    text_names_site,
    site_key,
)

__all__ = [
    "apply_resolved_turn_scene_move",
    "analyst_location_corroborated",
    "authored_place_named_against",
    "authored_places_named_in_text",
    "belongs_at_site",
    "build_location_index",
    "build_roster_location_map",
    "build_session_snapshot_text",
    "collect_scene_character_locations",
    "commit_scene_move",
    "close_pending_soft_travel_on_request_path",
    "extractions_committed_location",
    "ensure_scene_commit_after_analyst",
    "resolve_scene_after_analyst",
    "format_location_display",
    "is_named_site_cue",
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
    "text_names_site",
    "same_site",
    "scene_display_from_context",
    "should_skip_location_transfer",
    "site_key",
]
