"""Prompt compile, token economy, and narrator/decision prompt assembly."""

from engine.agenda_manager import get_active_agendas  # noqa: F401
from engine.analyst_attributes import filter_attributes_for_prompt  # noqa: F401
from engine.inventory import (  # noqa: F401
    ensure_state_inventory,
    format_carried_items_detail,
    format_inventory_for_prompt,
)
from engine.location_context import (  # noqa: F401
    build_session_snapshot_text,
    collect_scene_character_locations,
)
from engine.memory_store import (  # noqa: F401
    get_entity_id_by_name, get_entity_ids_by_names, get_active_attributes,
    get_active_attributes_bulk, get_world_time, get_active_relations, get_entity_voice,
    resolve_entity_attributes_for_context,
    get_location_parent_map,
    world_id_from_context,
)
from engine.message_format import (  # noqa: F401
    compose_prose_markers_prompt_block,
    format_user_action_for_prompt,
    load_prose_markers,
    neutralize_prompt_markup,
    prose_markers_fingerprint,
)
from engine.paths import data_root, resource_root  # noqa: F401
from engine.relationship_context import (  # noqa: F401
    format_edge_with_backstory,
    resolve_relationship_backstory,
)
from engine.session_store import (  # noqa: F401
    recent_bad_feedback_notes,
    recent_good_feedback_excerpts,
    search_session_turns,
)
from engine.context.prompt_blocks import (  # noqa: F401
    _build_active_relations_block,
    _build_combat_status_block,
    _build_deterministic_state_block,
    _build_scene_social_map,
    _char_to_narrator_block,
    advance_chrono,
    chrono_prompt_block as _chrono_prompt_block,
    format_clock as _format_clock,
    global_inventory_prompt_block as _global_inventory_prompt_block,
    narration_length_hint as _narration_length_hint,
    session_atmosphere_block as _session_atmosphere_block,
    should_surface_time,
)
from engine.context.roster_labels import (  # noqa: F401
    _defeated_npcs,
    _dialogue_bank_active_ids,
    _eligible_npcs,
    _scene_npcs,
    _sort_scene_characters,
    character_matches_user_token,
    get_active_character,
    is_session_player,
    user_character_label_for_prompt,
)
import engine.context.prompt_assemble as _prompt_assemble
import engine.context.prompt_decision as _prompt_decision
import engine.context.prompt_system as _prompt_system


def _export_module(mod) -> None:
    for name, value in vars(mod).items():
        if name.startswith("__"):
            continue
        globals()[name] = value


_export_module(_prompt_system)
_export_module(_prompt_decision)
_export_module(_prompt_assemble)

# Must remain this module's binding so runtime._install_runtime_patch_bridge
# can wrap it. Import after sibling export so assemble cannot overwrite it.
from engine.session_store import search_session_turns  # noqa: F401

del (
    _export_module,
    _prompt_assemble,
    _prompt_decision,
    _prompt_system,
)
