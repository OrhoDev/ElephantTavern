"""Final XML join, turn frame, and hard-cap."""

from typing import Any, Callable

from engine.continuation import is_continuation_turn
from engine.context.prompts.assemble_plan import _forbidden_speak_line
from engine.context.prompts.blocks import _narrator_social_scene


# When not everything fits: how much of the room left is for the running scene. Memory gets the rest.
_SCENE_SHARE = 0.6


def join_and_cap_prompt(
    *,
    context: dict,
    budget: Any,
    waterfall: Any,
    turn_count: Any,
    npc_decisions: str,
    scene_social_map: str,
    world_text: str,
    immediate_lore_text: str,
    mechanics_block: str,
    memory_block: str,
    render_memory: Callable[[int], str],
    recall_block: str,
    char_text: str,
    live_roster_text: str,
    pinned_text: str,
    hist: str,
    now_text: str,
    starting_scenario_block: str,
    referenced_block: str,
    story_objects_block: str,
    feedback_block: str,
    user_action_block: str,
    needed_block: str,
    player_engagement_block: str,
    author_block: str,
    scene_plan_block: str,
    extension_block: str,
    player_directive_block: str,
    hard_rules_narrator_block: str,
    encounter_block: str,
    social_stage_block: str,
    voice_reference_block: str,
    resolved_block: str,
    solo_scene_block: str,
    act_speak_line: str,
    roster_focus: str,
    decision_rule: str,
    critical_directive: str,
    intent_follow_rule: str,
    npc_dialogue_rule: str,
    player_directive_rule: str,
    encounter_rule: str,
    site_move_rule: str,
    social_stage_rule_line: str,
    opening_guidance_rule: str,
    regen_directive: str,
    regen_nonce: Any,
    continuation_directive: str,
    time_cut_directive: str,
    pacing_directive: str,
    prose_variety_rule: str,
    kinetic_directive: str,
    length_hint: str,
    active_relations: str,
    user_cn: str,
    solo_scene: bool,
    compact_cast_line_fn,
    dpr_mode: str,
) -> str:
    from engine.context.prompts.system import _use_dramatic_protocol

    tech_rejection = context.pop("_turn_technique_rejection", None)
    tech_rejection_rule = ""
    if isinstance(tech_rejection, dict) and tech_rejection.get("reason"):
        _t_name = str(tech_rejection.get("tech") or "the technique").strip()
        _t_reason = str(tech_rejection.get("reason") or "").strip()
        tech_rejection_rule = (
            f"Blocked technique: {_t_reason} Show the attempt at {_t_name} "
            "fizzling or failing cleanly without landing its effect.\n"
        )

    from engine.secrets import narrator_secret_lines

    # Nonce is a sampling key (see regen_directive on the long frame).
    # Compact social turns do not print it, so a wording swipe keeps one instruction.
    _ = regen_nonce
    # Early swipes are the same instruction with a new draw. The beat line,
    # when one is due, is the only extra sentence.
    _compact_social_turn_frame = (
        dpr_mode == "social"
        and not context.get("combat_active")
        and not _use_dramatic_protocol(context)
        and not solo_scene
        and not is_continuation_turn(context)
        and not (npc_decisions or "").strip()
    )
    from engine.narration_panels.regen_variety import regen_beat_for_context

    _wording_beat = regen_beat_for_context(context) if _compact_social_turn_frame else ""
    if _compact_social_turn_frame:
        turn_frame_header = (
            f"{act_speak_line}\n"
            f"{_forbidden_speak_line(user_cn)}"
        )
        turn_frame_rules = (
            f"{tech_rejection_rule}{player_directive_rule}{encounter_rule}{site_move_rule}"
            f"{social_stage_rule_line}{opening_guidance_rule}{time_cut_directive}"
            f"{length_hint}\n"
            f"{compact_cast_line_fn(context)}\n"
            f"{_wording_beat}"
        )
    else:
        turn_frame_header = (
            f"{act_speak_line}{roster_focus}\n"
            f"{_forbidden_speak_line(user_cn)}"
        )
        turn_frame_rules = (
            f"{tech_rejection_rule}{player_directive_rule}{encounter_rule}{site_move_rule}"
            f"{social_stage_rule_line}{critical_directive}{opening_guidance_rule}"
            f"{regen_directive}{continuation_directive}{time_cut_directive}{pacing_directive}"
            f"{npc_dialogue_rule}{prose_variety_rule}{decision_rule}"
            f"{intent_follow_rule if (npc_decisions and not solo_scene) else ''}"
            f"{kinetic_directive}"
            f"{length_hint}\n"
        )

    from engine.factions import narrator_faction_block
    from engine.private_knowledge import narrator_private_knowledge
    from engine.prompt_markup import prompt_xml_block

    known_secrets_text = str(narrator_secret_lines(context) or "").strip()
    known_secrets_block = prompt_xml_block("known_secrets", known_secrets_text, trailing_newlines=1)

    private_knowledge_block = prompt_xml_block(
        "private_knowledge",
        narrator_private_knowledge(context),
        trailing_newlines=1,
    )

    factions_block = narrator_faction_block(context)

    if _narrator_social_scene(context):
        logic_body = ""
    else:
        logic_body = str(mechanics_block or "").strip()
    _logic_filler = {
        "No additional technique constraints loaded.",
        "No additional technique constraints this turn.",
    }
    if logic_body and logic_body not in _logic_filler:
        logic_constraints_block = prompt_xml_block("logic_constraints", logic_body, trailing_newlines=1)
    else:
        logic_constraints_block = ""

    immediate_lore_block = prompt_xml_block("immediate_lore", immediate_lore_text, trailing_newlines=1)

    from engine.skill_rolls import roll_prompt_block

    roll_block = roll_prompt_block(context)
    # A person on stage has them on the card. Somebody who is only named has no card here.
    from engine.pronouns import pronoun_line

    named_only = pronoun_line(
        context,
        "\n".join((now_text, active_relations, factions_block, referenced_block, memory_block, recall_block, resolved_block)),
        skip=[row.get("name") for row in context.get("characters") or [] if isinstance(row, dict)],
    )
    now_text = "\n".join(part for part in (now_text, named_only) if part)
    now_block = f"<now>\n{now_text}\n</now>\n" if now_text else ""
    offscene_block = prompt_xml_block("offscene_relations", active_relations, trailing_newlines=2)
    social_map_block = prompt_xml_block("scene_social_map", scene_social_map, trailing_newlines=1)
    canon_block = prompt_xml_block("canon", world_text, trailing_newlines=1)
    # World head stays in front so a prefix cache can reuse it. History is
    # append-only. Live vitals/combat sit after history so HP ticks do not
    # bust that prefix. Retrieval, the clock, and the turn frame follow.
    # Ledger shape lives in <output_contract> (system). Closed ledgers also
    # stay on prior <narrator_response> rows so the model can copy them.
    assembled_prompt = f"""{canon_block}{offscene_block}{known_secrets_block}{private_knowledge_block}
<active_entities>
{char_text}

{social_map_block}
</active_entities>
{logic_constraints_block}{pinned_text}<history>
{hist}
</history>

{live_roster_text}{now_block}{starting_scenario_block}{factions_block}{referenced_block}{memory_block}{recall_block}{immediate_lore_block}{story_objects_block}{feedback_block}<turn_frame>
turn={turn_count}
<user_action>
{user_action_block}
</user_action>
{roll_block}{needed_block}{player_engagement_block}{author_block}{scene_plan_block}{extension_block}{player_directive_block}{hard_rules_narrator_block}{encounter_block}{social_stage_block}{resolved_block}
{voice_reference_block}{solo_scene_block}{turn_frame_header}{turn_frame_rules}</turn_frame>
"""
    from engine.prompt_budget import estimate_tokens, hard_cap_prompt, narrator_user_char_cap

    raw_cap = max(
        1,
        int(
            (context.get("token_economy") or {}).get("prompt_total_max_chars")
            or getattr(budget, "prompt_total_max_chars", 24000)
            or 24000
        ),
    )
    from engine.model_context import narrator_prompt_room

    system_prompt = str(context.get("system") or "")
    prompt_cap = narrator_user_char_cap(raw_cap, system_prompt)
    window_room = narrator_prompt_room(context, system_prompt)
    if window_room:
        prompt_cap = min(prompt_cap, window_room)
    if memory_block and len(assembled_prompt) > prompt_cap:
        room = prompt_cap - (len(assembled_prompt) - len(memory_block) - len(hist)) - 120
        memory_room = max(room - len(hist), int(room * (1 - _SCENE_SHARE)))
        if memory_room < len(memory_block):
            smaller = render_memory(memory_room) if memory_room >= 400 else ""
            assembled_prompt = assembled_prompt.replace(memory_block, smaller, 1)
    final_prompt, hard_cap_debug = hard_cap_prompt(assembled_prompt, prompt_cap)
    hard_cap_debug["system_chars"] = len(str(context.get("system") or ""))
    # Memory search skips the turns <history> shows. When beats were trimmed to fit,
    # the next turn needs to know how many really went out.
    context["_history_beats_sent"] = (
        final_prompt.count("<narrator_response>") if hard_cap_debug.get("truncated") else None
    )
    hard_cap_debug["cap_before_system"] = raw_cap
    from engine.prompt_budget import split_narrator_prompt_at_turn_frame

    stable_part, volatile_part, split_dbg = split_narrator_prompt_at_turn_frame(final_prompt)
    context["_narrator_prompt_parts"] = {
        "stable": stable_part,
        "volatile": volatile_part,
        "stable_chars": split_dbg.get("stable_chars", 0),
        "volatile_chars": split_dbg.get("volatile_chars", 0),
        "split": split_dbg,
    }
    hard_cap_debug["prompt_split"] = split_dbg
    hard_cap_debug["estimated_tokens"] = estimate_tokens(final_prompt)
    # System prompt is uncapped (separate request field); report size for hygiene.
    system_text = str(context.get("system") or "")
    hard_cap_debug["system_chars"] = len(system_text)
    hard_cap_debug["system_estimated_tokens"] = estimate_tokens(system_text) if system_text else 0
    from engine.prompt_memory_inspect import prompt_shares

    hard_cap_debug["shares"] = prompt_shares(final_prompt)
    pack_dbg = (context.get("token_economy") or {}).get("_context_pack")
    if pack_dbg:
        hard_cap_debug["context_pack"] = pack_dbg
    context["_last_prompt_budget_debug"] = hard_cap_debug
    try:
        from engine.prompt_memory_inspect import attach_prompt_memory_debug

        attach_prompt_memory_debug(context, assembled_prompt=final_prompt)
    except Exception:
        pass
    if waterfall is not None:
        waterfall_debug = dict(context.get("_last_waterfall_debug") or {})
        waterfall_debug["final_prompt"] = dict(hard_cap_debug)
        waterfall_debug["voice_reference_chars"] = len(voice_reference_block or "")
        context["_last_waterfall_debug"] = waterfall_debug
    return final_prompt