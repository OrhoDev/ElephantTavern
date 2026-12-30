"""History, directives, referenced entities, now/scenario clocks."""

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

_REPLACED_TAKE_CHARS = 6000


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
        active_roster=active_sorted,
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
            "Describe impact sounds, force, and physical hits in grounded sensory language.\n"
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
                f"Vary physical blocking with fresh stage business. {cast_act_focus} {cast_variety_suffix}\n"
            )
        elif str(context.get("_dpr_mode") or "").strip().lower() != "combat":
            prose_variety_rule = f"{cast_act_focus} {cast_variety_suffix}\n"

    regen_directive = ""
    regen_nonce = context.get("_regen_nonce")
    if regen_nonce is not None and str(regen_nonce).strip():
        # Nonce only: pasting a prior take (or listing what not to copy) makes
        # weak models echo it. Variety comes from seed / sampling, not negation.
        regen_directive = f"Regeneration draw: {regen_nonce}.\n"
    # Same-turn regen experiment. The line is part of regen_directive, which
    # join places inside <turn_frame> after </history> (volatile tail).
    from engine.narration_panels.regen_variety import regen_beat_for_context

    _regen_beat = regen_beat_for_context(context)
    if _regen_beat:
        regen_directive = f"{regen_directive}{_regen_beat}"

    from engine.continuation import (
        format_continuation_user_action,
        time_cut_directive_block,
    )

    # Continuation instruction is self-contained inside <continuation>.
    continuation_directive = ""
    time_cut_directive = (
        time_cut_directive_block()
        if is_continuation_turn(context)
        else time_cut_directive_block(user_input)
    )
    anchor = str(context.get("_continuation_anchor") or "")
    if is_continuation_turn(context):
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
    # Self-contained inside <player_directive>; no duplicate numbered turn-frame rule.
    player_directive_rule = ""
    if ooc_note:
        from engine.user_input_segments import _escape_xml_text as _esc_ooc

        player_directive_block = (
            "<player_directive>\n"
            "Out-of-character player instruction for this turn (overrides habitual scene flow; not spoken in-world):\n"
            f"{_esc_ooc(ooc_note)}\n"
            "</player_directive>\n"
        )
        replaced = str(context.get("_replaced_take") or "").strip()[:_REPLACED_TAKE_CHARS]
        if replaced:
            player_directive_block += (
                "<replaced_take>\n"
                "The player threw this reply away and asked for the change above. Nothing in it happened. "
                "Write the whole reply again with that change, and keep what the player did not object to:\n"
                f"{_esc_ooc(replaced)}\n"
                "</replaced_take>\n"
            )

    # Only /encounter: the arrival is already on the roster, and the narrator is
    # told to dramatize a fact. Who else can be met here stands in <now>.
    from engine.presence import pending_encounter_directive

    encounter_note = str(pending_encounter_directive(context) or "").strip()
    from engine.prompt_markup import prompt_xml_block

    encounter_block = prompt_xml_block("encounter", encounter_note, trailing_newlines=1)
    # Self-contained inside <encounter>; no duplicate numbered turn-frame rule.
    encounter_rule = ""

    # Place and company are the narrator tags. No turn-frame line names a destination.
    site_move_rule = ""

    from engine.director import (
        build_social_stage,
        format_social_stage_block,
        social_stage_enabled,
    )
    from engine.director.promises import (
        restore_commitment_snapshot,
        snapshot_commitments,
    )

    regen = bool(str(regen_nonce or "").strip())
    if not regen:
        # A leftover stage/snapshot from the previous beat must not lock this one.
        context.pop("_social_commitments_snapshot", None)
    # A discarded take's ledger promises go away even with the social stage off.
    if regen:
        restore_commitment_snapshot(context)
    else:
        snapshot_commitments(context)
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
    # Self-contained inside <social_stage>; no duplicate numbered turn-frame rule.
    social_stage_rule_line = ""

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
    # Self-contained inside <starting_scenario>; no duplicate numbered turn-frame rule.
    opening_guidance_rule = ""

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