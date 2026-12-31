"""Scene roster, pins, and character profile blocks."""

import re
from typing import Any, Callable

from engine.context.prompts.blocks import (
    _build_combat_status_block,
    _char_to_narrator_block,
    build_live_roster_block,
)
from engine.continuation import capture_pending_narration, is_continuation_turn
from engine.context.roster_labels import (
    _defeated_npcs,
    _eligible_npcs,
    _scene_npcs,
    user_character_label_for_prompt,
)
from engine.inventory import ensure_state_inventory
from engine.location import (
    build_session_snapshot_text,
    collect_scene_character_locations,
    location_index_from_context,
    split_arrivals,
)
from engine.memory_store import (
    get_entity_ids_by_names,
    get_location_parent_map,
    resolve_entity_attributes_for_context,
    world_id_from_context,
)
from engine.message_format import neutralize_prompt_markup


def _solo_scene_block(context: dict, player_name: str) -> str:
    from engine.narration_panels.tagged_prose import _RESERVED_TAG_NAMES
    from engine.presence.occupancy import line_destination_workers, may_be_met_here

    nearby = [] if context.get("combat_active") else [
        name for _key, name in (*may_be_met_here(context), *line_destination_workers(context))
    ]
    # Without this the narrator goes on writing somebody the player took out or walked away from.
    spoke_last = re.findall(r"<([^<>/\n]{1,80})>", capture_pending_narration(context))
    gone = [
        name for name in dict.fromkeys(spoke_last)
        if name.lower() not in _RESERVED_TAG_NAMES and name not in (player_name, *nearby)
    ]
    # Not by name: named here, they walked in on almost every beat. <now> says who is around.
    unless = ", unless they join with a <present> line first" if nearby else ""
    left = f" {' and '.join(gone)} {'is' if len(gone) == 1 else 'are'} no longer here." if gone else ""
    return (
        "<solo_scene>\n"
        f"Nobody else is in the scene.{left} It may stay that way: carry the beat through the room and what follows "
        "from <user_action>. Something may happen when the story calls for it; nothing has to. "
        f"Anybody you show stays in the prose, without a spoken tag{unless}.\n"
        "</solo_scene>\n\n"
    )


def assemble_profile_blocks(
    *,
    context: dict,
    user_input: str,
    npc_decisions: str,
    state: Any,
    active_sorted: list,
    turn_count: Any,
    force_pruned: bool,
    waterfall: Any,
    pb_tick: Callable[[str], None],
) -> dict[str, Any]:
    eligible = _eligible_npcs(context)
    defeated = _defeated_npcs(context)
    present = _scene_npcs(context)
    npc_names = [c["name"] for c in eligible if c.get("name")]
    npc_names.sort(key=str.lower)
    defeated_names = [c["name"] for c in defeated if c.get("name")]
    defeated_names.sort(key=str.lower)
    present_names = [c["name"] for c in present if c.get("name")]
    present_names.sort(key=str.lower)
    npc_string = ", ".join(npc_names) if npc_names else "None"
    present_string = ", ".join(present_names) if present_names else "None"
    defeated_note = (
        f" Incapacitated (present, unable to act or speak): {', '.join(defeated_names)}."
        if defeated_names
        else ""
    )
    solo_scene = not present
    all_npc_down = bool(defeated) and not eligible
    dpr_mode = str(context.get("_dpr_mode") or "").strip().lower()
    social_idle = dpr_mode != "combat" and not (npc_decisions or "").strip()
    if social_idle and present_names:
        from engine.narration_pacing import narration_cast_directives

        cast_act_focus, _ = narration_cast_directives(context)
        act_speak_line = f"Scene cast: {present_string}.{defeated_note}"
        _roster_focus = (
            f" {cast_act_focus}" if int(turn_count or 0) == 0 and not is_continuation_turn(context) else ""
        )
        decision_rule = (
            "Resolve any direct go/stay or yes/no choice in <user_action> during this beat "
            "and show the NPCs' decision on screen.\n"
        ) if not is_continuation_turn(context) else ""
    else:
        act_speak_line = f"Active cast: {npc_string}.{defeated_note}"
        _roster_focus = ""
        decision_rule = ""
    critical_directive = (
        "Every NPC in the scene is incapacitated; focus on injury, silence, the room, "
        "or consequences already in motion.\n"
        if all_npc_down
        else ""
    )
    intent_follow_rule = (
        "Stage <resolved_npc_actions> using each BEAT as the want behind fresh spoken lines; "
        "depict aborted resets or blocked techniques as an ordinary stumble, mistimed swing, "
        "or miss.\n"
    )
    # Answering <player_dialogue> lives in kernel rule 5 (single source of truth).
    npc_dialogue_rule = ""

    from engine.prompt_markup import prompt_xml_block

    _npc_decisions_body = str(npc_decisions or "").strip()
    resolved_block = (
        prompt_xml_block(
            "resolved_npc_actions",
            neutralize_prompt_markup(_npc_decisions_body),
            trailing_newlines=0,
        )
        if _npc_decisions_body
        else ""
    )

    combat_status_text = _build_combat_status_block(context, active_sorted)

    # Set by the referee stage; empty when the world authors no hard rules.
    hard_rules_narrator_block = str(context.get("hard_rules_narrator_block") or "")

    from engine.pins import pin_lines_for_prompt

    pinned_lines = pin_lines_for_prompt(context.get("important"))
    pinned_text = ""
    if pinned_lines:
        pinned_text = (
            "\n<pinned_memory>\n"
            + "\n".join(neutralize_prompt_markup(row) for row in pinned_lines)
            + "\n</pinned_memory>\n"
        )

    world_name = getattr(state, "world_name", "") or ""
    user_cn = user_character_label_for_prompt(context)

    solo_scene_block = ""
    if solo_scene:
        solo_scene_block = _solo_scene_block(context, user_cn)

    # Example lines stay out of per-NPC profiles; gated <voice_reference> holds cadence.
    _omit_voice_in_profiles = True
    item_catalog = getattr(state, "items_catalog", None) or {}
    for c in active_sorted:
        ensure_state_inventory(c, item_catalog)
    char_names = [c.get("name") for c in active_sorted if c.get("name")]
    name_to_eid = (
        get_entity_ids_by_names(char_names, world_id=world_id_from_context(context))
        if char_names
        else {}
    )
    eid_list = list(name_to_eid.values())
    char_attrs_by_eid = resolve_entity_attributes_for_context(eid_list, context) if eid_list else {}
    char_locations, came_from = split_arrivals(
        str(context.get("scene") or ""),
        collect_scene_character_locations(active_sorted, name_to_eid, char_attrs_by_eid),
        location_index_from_context(context),
    )
    try:
        parent_map = get_location_parent_map(world_id=world_id_from_context(context))
    except ValueError:
        parent_map = {}
    session_snapshot_text = build_session_snapshot_text(
        context.get("scene", ""),
        active_sorted,
        char_locations,
        parent_map,
    )
    for _name, _place in came_from.items():
        session_snapshot_text += f"\n- {_name} is here now, no longer at {_place}."
    char_text = "\n\n".join(
        [
            _char_to_narrator_block(
                c,
                turn_count,
                context,
                force_pruned=force_pruned,
                entity_attrs=char_attrs_by_eid.get(name_to_eid.get(c.get("name"))),
                omit_voice_examples=_omit_voice_in_profiles,
                omit_live_state=True,
            )
            for c in active_sorted
        ]
    )

    from engine.authoring import (
        build_npc_voice_reference_block,
        select_npcs_for_voice_examples,
    )
    from engine.dm_sandbox import is_character_dm_session

    npc_only = [
        c
        for c in active_sorted
        if isinstance(c, dict)
        and not c.get("is_player")
        and str(c.get("type") or "").strip().lower() != "persona"
        and str(c.get("name") or "").strip()
        and str(c.get("name") or "").strip().lower() != str(user_cn or "").strip().lower()
    ]
    # Character DM is one-character chat: always keep card cadence in context.
    # World Play gates to addressed / planned / recent / unheard (max 3).
    if is_character_dm_session(context):
        picked = npc_only
    else:
        picked = select_npcs_for_voice_examples(
            npc_only,
            user_input=user_input or "",
            npc_decisions=npc_decisions or "",
            history=context.get("history"),
            max_npcs=3,
        )
    voice_reference_block = build_npc_voice_reference_block(
        picked,
        user=user_cn,
        world=world_name,
    )
    pb_tick("profiles_ms")

    if waterfall is not None:
        waterfall.tier2_used = 0
        dbg = waterfall.to_debug()
        dbg["voice_reference_chars"] = len(voice_reference_block or "")
        context["_last_waterfall_debug"] = dbg
    else:
        context["_last_waterfall_debug"] = {
            "dialogue_reserved": 0,
            "tier2_dialogue_used": 0,
            "voice_reference_chars": len(voice_reference_block or ""),
        }

    return {
        "act_speak_line": act_speak_line,
        "roster_focus": _roster_focus,
        "decision_rule": decision_rule,
        "critical_directive": critical_directive,
        "intent_follow_rule": intent_follow_rule,
        "npc_dialogue_rule": npc_dialogue_rule,
        "resolved_block": resolved_block,
        "combat_status_text": combat_status_text,
        "live_roster_text": build_live_roster_block(
            context, active_sorted, combat_status_text
        ),
        "hard_rules_narrator_block": hard_rules_narrator_block,
        "pinned_text": pinned_text,
        "user_cn": user_cn,
        "solo_scene": solo_scene,
        "solo_scene_block": solo_scene_block,
        "voice_reference_block": voice_reference_block,
        "char_text": char_text,
        "session_snapshot_text": session_snapshot_text,
        "char_attrs_by_eid": char_attrs_by_eid,
        "name_to_eid": name_to_eid,
        "world_name": world_name,
    }