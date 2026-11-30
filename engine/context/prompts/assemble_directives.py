"""History, directives, referenced entities, now/scenario clocks."""

import re
import time
from typing import Any, Callable

from engine.continuation import is_continuation_turn
from engine.context.prompts.blocks import (
    _build_active_relations_block,
    build_now_read,
    narration_length_hint as _narration_length_hint,
)
from engine.context.prompts.system import (
    _last_narrator_narration_string,
    _starting_scenario_prompt_block,
    _use_dramatic_protocol,
)
from engine.message_format import (
    format_user_action_for_prompt,
)
from engine.style_steering import build_style_steering_block


def assemble_directives_and_state(
    *,
    context: dict,
    user_input: str,
    npc_decisions: str,
    active_sorted: list,
    turn_count: Any,
    retrieval_plan: dict,
    session_snapshot_text: str,
    char_attrs_by_eid: dict,
    name_to_eid: dict,
    solo_scene: bool,
    scene_social_map: str,
    pb_tick: Callable[[str], None],
    timing: dict[str, float],
    pb_ms: dict,
) -> dict[str, Any]:
    feedback_block = build_style_steering_block(context)

    from engine.turn_history import (
        check_narration_repetition,
        format_role_tagged_history,
        select_pacing_directive,
    )
    from engine.narration_panels.splice import check_narration_chunk_brevity

    user_cn = None
    from engine.context.roster_labels import user_character_label_for_prompt

    user_cn = user_character_label_for_prompt(context)
    hist = format_role_tagged_history(
        context.get("history") or [],
        player_label=user_cn,
        align_structured=False,
    )

    pacing_directive = ""
    last_narration = _last_narrator_narration_string(context.get("history") or [])
    brevity_hit = bool(last_narration) and check_narration_chunk_brevity(last_narration)
    if check_narration_repetition(context.get("history") or []) or brevity_hit:
        pacing_directive = select_pacing_directive(context)
        context["_force_narration_few_shot"] = True
        if brevity_hit:
            context["_narration_brevity_reprime"] = True
    else:
        context.pop("_force_narration_few_shot", None)
        context.pop("_narration_brevity_reprime", None)
    from engine.story_objects import render_story_objects_block

    story_objects_block = render_story_objects_block(
        context,
        str(user_input or ""),
        current_turn=turn_count if isinstance(turn_count, int) else None,
    )
    kinetic_directive = ""
    if _use_dramatic_protocol(context):
        kinetic_directive = (
            "2. Kinetic prose: never write literal *SOUND/IMPACT* or SI units (m/s, Newtons). "
            "Describe impact sounds and force in sensory language.\n"
        )

    prose_variety_rule = ""
    from engine.narration_pacing import (
        compact_cast_line,
        narration_cast_directives,
        prose_variety_cast_rule,
    )

    cast_act_focus, _cast_variety = narration_cast_directives(context)
    cast_variety_suffix = prose_variety_cast_rule(context)
    if int(turn_count or 0) > 0:
        if _use_dramatic_protocol(context):
            prose_variety_rule = (
                "1c. Vary physical blocking — fresh stage business. "
                f"{cast_act_focus} {cast_variety_suffix}\n"
            )
        elif str(context.get("_dpr_mode") or "").strip().lower() != "combat":
            prose_variety_rule = (
                f"1c. CAST: {cast_act_focus} {cast_variety_suffix}\n"
            )

    regen_directive = ""
    regen_nonce = context.get("_regen_nonce")
    if regen_nonce is not None and str(regen_nonce).strip():
        # Nonce only: pasting a prior take (or listing what not to copy) makes
        # weak models echo it. Variety comes from seed / sampling, not negation.
        regen_directive = f"0b. REGENERATION nonce={regen_nonce}.\n"
    # Same-turn regen experiment. The line is part of regen_directive, which
    # join places inside <turn_frame> after </history> (volatile tail).
    from engine.narration_panels.regen_variety import regen_beat_for_context

    _regen_beat = regen_beat_for_context(context)
    if _regen_beat:
        regen_directive = f"{regen_directive}{_regen_beat}"

    from engine.continuation import (
        continuation_directive_block,
        format_continuation_user_action,
        time_cut_directive_block,
    )

    continuation_directive = ""
    time_cut_directive = (
        time_cut_directive_block()
        if is_continuation_turn(context)
        else time_cut_directive_block(user_input)
    )
    anchor = str(context.get("_continuation_anchor") or "")
    if is_continuation_turn(context):
        continuation_directive = continuation_directive_block(player_name=user_cn)
        user_action_block = format_continuation_user_action(anchor, player_name=user_cn)
    else:
        user_action_block = format_user_action_for_prompt(user_cn, user_input)

    from engine.narration_panels.player_speech import player_engagement_prompt_block

    engagement_input = "" if is_continuation_turn(context) else user_input
    engagement = player_engagement_prompt_block(
        engagement_input,
        context.get("characters"),
        player_name=user_cn,
    ).strip()
    player_engagement_block = f"\n{engagement}\n" if engagement else ""

    from engine.ooc import author_note_prompt_block

    author_block = author_note_prompt_block(context)
    from engine.extensions.host import split_extension_blocks
    from engine.scene_plan import scene_plan_prompt_block

    hist, extension_block = split_extension_blocks(context, hist)
    scene_plan_block = scene_plan_prompt_block(context)
    ooc_note = str(context.get("_player_ooc") or "").strip()
    player_directive_block = ""
    player_directive_rule = ""
    if ooc_note:
        from engine.user_input_segments import _escape_xml_text as _esc_ooc

        player_directive_block = (
            "<player_directive>\n"
            "PRIORITY: Obey this out-of-character instruction from the player. "
            "It is not spoken in-world and must not appear as character dialogue. "
            "Apply it when resolving this turn.\n"
            f"{_esc_ooc(ooc_note)}\n"
            "</player_directive>\n"
        )
        player_directive_rule = (
            "0a. PLAYER_DIRECTIVE: Follow <player_directive> absolutely for this turn "
            "(stronger than NPC initiative or habitual scene habits).\n"
        )

    # An occupancy encounter has already put the arrival on the roster; the
    # narrator is told to dramatize a fact, never to choose who shows up.
    from engine.presence import pending_encounter_directive

    encounter_note = str(pending_encounter_directive(context) or "").strip()
    from engine.prompt_markup import prompt_xml_block

    encounter_block = prompt_xml_block("encounter", encounter_note, trailing_newlines=1)
    encounter_rule = (
        "0b. ENCOUNTER: Characters named in <encounter> are already present this turn. "
        "Introduce them in your narration.\n"
        if encounter_note
        else ""
        )

    site_move_rule = ""
    # Default: no relocation cue this turn (clears a sticky True from a prior beat).
    if isinstance(context, dict):
        context["_narrator_site_move_cued"] = False
    try:
        from engine.session_locks import is_location_locked

        _loc_locked = is_location_locked(context)
    except Exception:
        _loc_locked = True
    if not _loc_locked and not is_continuation_turn(context):
        _soft_site = str(context.get("_soft_travel_label") or "").strip()
        _pending_cue = str(context.get("_pending_site_cue") or "").strip()
        _vague_cued = bool(context.get("_vague_site_move_cued"))
        _established_site = ""
        try:
            from engine.location import turn_establishes_place

            _established_site = str(turn_establishes_place(user_input, context) or "").strip()
        except Exception:
            _established_site = ""
        _vague_travel = bool(
            re.search(
                r"(?ix)\b(?:"
                r"roll(?:s|ed|ing)?\s+toward"
                # Locomotion head-toward — not "tilt my head toward her".
                # Stacked fixed-width lookbehinds (Python re forbids variable-width).
                r"|(?<!my )(?<!his )(?<!her )(?<!your )(?<!their )(?<!our )(?<!the )"
                r"head(?:s|ed|ing)?\s+(?:over|out|to|for|toward|towards)"
                r"|on\s+(?:our|my)\s+way"
                r"|toward(?:s)?\s+the\s+(?:venue|place|club|bar|house)"
                r"|to\s+the\s+venue"
                r"|let'?s\s+go\b"
                r"|we(?:'re|\s+are)\s+going\b"
                r"|drive\s+to|walk\s+to|arrive(?:s|d)?"
                r"|pull(?:s|ed|ing)?\s+up"
                r")\b",
                str(user_input or ""),
            )
        )
        _named_target = ""
        try:
            from engine.location.session import is_named_site_cue

            for candidate in (_soft_site, _established_site, _pending_cue):
                if candidate and is_named_site_cue(candidate, context):
                    _named_target = candidate
                    break
        except Exception:
            _named_target = _soft_site if _soft_site else ""
        if _named_target:
            context["_narrator_site_move_cued"] = True
            site_move_rule = (
                f"0s. SITE MOVE (required): This turn arrives at {_named_target}. "
                f"The reply is incomplete without a final line that is exactly "
                f"<scene_update>{_named_target}</scene_update>. "
                "Describing the place, saying you arrived, or having a character "
                "confirm it does not commit — only that tag does.\n"
            )
        elif _vague_travel or _vague_cued or _pending_cue or _established_site:
            context["_narrator_site_move_cued"] = True
            site_move_rule = (
                "0s. SITE MOVE (required): This turn relocates. The reply is incomplete "
                "without a final line <scene_update>Exact site name</scene_update> "
                "(a named place from the beat — not 'the venue' or 'outside'). "
                "Prose arrival or confirmation dialogue does not commit the place.\n"
            )
        if site_move_rule:
            try:
                from engine.presence.narrator_cast import roster_names_mentioned_in_text

                _named_cast = roster_names_mentioned_in_text(
                    context if isinstance(context, dict) else {},
                    str(user_input or ""),
                )
            except Exception:
                _named_cast = []
            if _named_cast:
                _cast_list = ", ".join(_named_cast)
                site_move_rule += (
                    f"0t. CAST ON ARRIVAL (required): Player named {_cast_list}. "
                    "After the prose, append one <present>Exact Name</present> per name. "
                    "Do not invent them as missing or already gone.\n"
                )
        elif not _loc_locked and not is_continuation_turn(context):
            # Party split / remain: someone leaves while the macro site stays put.
            try:
                from engine.presence.narrator_cast import party_split_signaled

                _split = party_split_signaled(str(user_input or ""))
            except Exception:
                _split = False
            if _split:
                site_move_rule = (
                    "0p. PARTY SPLIT (required): Macro site unchanged — omit scene_update. "
                    "Emit <present> only for who remains with the player (roster names). "
                    "Listing someone keeps them; omitting them removes them. "
                    "Never list a person the player said left.\n"
                )

    from engine.director import (
        build_social_stage,
        format_social_stage_block,
        social_stage_enabled,
        social_stage_rule,
    )

    regen = bool(str(regen_nonce or "").strip())
    if not regen:
        # A leftover stage/snapshot from the previous beat must not lock this one.
        context.pop("_social_commitments_snapshot", None)
    if social_stage_enabled(context):
        social_stage = build_social_stage(context, user_input, regen=regen)
        context["_social_stage"] = social_stage
    else:
        social_stage = None
        context.pop("_social_stage", None)
    social_stage_note = format_social_stage_block(
        social_stage if isinstance(social_stage, dict) else None
    )
    social_stage_block = prompt_xml_block(
        "social_stage", social_stage_note, trailing_newlines=1
    )
    social_stage_rule_line = social_stage_rule(
        social_stage if isinstance(social_stage, dict) else None
    )

    active_relations = _build_active_relations_block(context)

    from engine.referenced_entities import build_referenced_entities_block

    referenced_block, referenced_debug = build_referenced_entities_block(
        context, retrieval_plan.get("primary_query") or ""
    )
    context["_last_referenced_entities_debug"] = referenced_debug
    pb_tick("referenced_entities_ms")

    length_hint = _narration_length_hint(context)
    now_text = build_now_read(
        context,
        place_text=session_snapshot_text,
        characters=active_sorted,
        attrs_by_eid=char_attrs_by_eid,
        name_to_eid=name_to_eid,
    )
    context["_last_injected_state"] = {
        "now": now_text,
        "active_relations": active_relations,
    }
    starting_scenario_block = _starting_scenario_prompt_block(context, turn_count)
    opening_guidance_rule = ""
    if starting_scenario_block:
        opening_guidance_rule = (
            "0. Continue from <starting_scenario>. Establish the place from <now>.\n"
        )

    pb_ms["assembly_ms"] = int((time.monotonic() - timing["last"]) * 1000)
    pb_ms["total_ms"] = int((time.monotonic() - timing["t0"]) * 1000)
    context["_prompt_build_ms"] = pb_ms

    return {
        "feedback_block": feedback_block,
        "hist": hist,
        "pacing_directive": pacing_directive,
        "story_objects_block": story_objects_block,
        "kinetic_directive": kinetic_directive,
        "prose_variety_rule": prose_variety_rule,
        "regen_directive": regen_directive,
        "regen_nonce": regen_nonce,
        "continuation_directive": continuation_directive,
        "time_cut_directive": time_cut_directive,
        "user_action_block": user_action_block,
        "player_engagement_block": player_engagement_block,
        "author_block": author_block,
        "extension_block": extension_block,
        "scene_plan_block": scene_plan_block,
        "player_directive_block": player_directive_block,
        "player_directive_rule": player_directive_rule,
        "encounter_block": encounter_block,
        "encounter_rule": encounter_rule,
        "site_move_rule": site_move_rule,
        "social_stage_block": social_stage_block,
        "social_stage_rule_line": social_stage_rule_line,
        "active_relations": active_relations,
        "referenced_block": referenced_block,
        "length_hint": length_hint,
        "now_text": now_text,
        "starting_scenario_block": starting_scenario_block,
        "opening_guidance_rule": opening_guidance_rule,
        "user_cn": user_cn,
        "solo_scene": solo_scene,
        "scene_social_map": scene_social_map,
        "compact_cast_line_fn": compact_cast_line,
        "dpr_mode": str(context.get("_dpr_mode") or "").strip().lower(),
    }