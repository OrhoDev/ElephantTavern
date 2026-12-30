"""Narrator prompt assembly (`build_prompt`)."""

# Re-exported for ``engine.context.prompts`` barrel / legacy ``engine.context`` imports.
from engine.context.prompts.blocks import (  # noqa: F401
    _build_active_relations_block,
    _build_combat_status_block,
    _build_scene_social_map,
    _char_to_narrator_block,
    _narrator_social_scene,
    build_now_read,
    history_window_turn_numbers,
    strip_injectable_history_overlap,
    narration_length_hint as _narration_length_hint,
)

from engine.context.prompts.assemble_budget import init_prompt_build_timing, prepare_assembly_budget
from engine.context.prompts.assemble_directives import assemble_directives_and_state
from engine.context.prompts.assemble_join import join_and_cap_prompt
from engine.context.prompts.assemble_memory import assemble_memory_recall
from engine.context.prompts.assemble_plan import (
    _build_turn_retrieval_plan,
    _clip_retrieval_fragment,
    _forbidden_speak_line,
    _narrator_world_rules_text,
)
from engine.context.prompts.assemble_profiles import assemble_profile_blocks
from engine.context.prompts.assemble_retrieval import assemble_retrieval_lanes
from engine.context.roster_labels import (  # noqa: F401
    _defeated_npcs,
    _eligible_npcs,
    _scene_npcs,
    _sort_scene_characters,
    get_active_character,
    user_character_label_for_prompt,
)


def build_prompt(context, user_input, npc_decisions="", tier=None):
    timing, _pb_ms, _pb_tick = init_prompt_build_timing()
    prep = prepare_assembly_budget(context, user_input, npc_decisions)
    state = prep["state"]
    _budget = prep["budget"]
    te = prep["te"]
    waterfall = prep["waterfall"]
    active_sorted = prep["active_sorted"]
    turn_count = prep["turn_count"]
    scene_social_map = prep["scene_social_map"]
    retrieval_plan = prep["retrieval_plan"]
    forced_nce_ids = prep["forced_nce_ids"]
    muted_nce_ids = prep["muted_nce_ids"]
    wrmc_i = prep["wrmc_i"]
    force_pruned = prep["force_pruned"]
    tech_cap_i = prep["tech_cap_i"]

    mem = assemble_memory_recall(
        context=context,
        user_input=user_input,
        state=state,
        active_sorted=active_sorted,
        retrieval_plan=retrieval_plan,
        te=te,
        waterfall=waterfall,
        turn_count=turn_count,
        pb_tick=_pb_tick,
    )
    te = mem["te"]
    memory_block = mem["memory_block"]
    recall_block = mem["recall_block"]
    mechanics_block = mem["mechanics_block"]
    allowed_for_user = mem["allowed_for_user"]

    retr = assemble_retrieval_lanes(
        context=context,
        user_input=user_input,
        state=state,
        active_sorted=active_sorted,
        retrieval_plan=retrieval_plan,
        te=te,
        waterfall=waterfall,
        forced_nce_ids=forced_nce_ids,
        muted_nce_ids=muted_nce_ids,
        wrmc_i=wrmc_i,
        tech_cap_i=tech_cap_i,
        allowed_for_user=allowed_for_user,
        mechanics_block=mechanics_block,
        pb_tick=_pb_tick,
    )
    world_text = retr["world_text"]
    immediate_lore_text = retr["immediate_lore_text"]
    mechanics_block = retr["mechanics_block"]

    prof = assemble_profile_blocks(
        context=context,
        user_input=user_input,
        npc_decisions=npc_decisions,
        state=state,
        active_sorted=active_sorted,
        turn_count=turn_count,
        force_pruned=force_pruned,
        waterfall=waterfall,
        pb_tick=_pb_tick,
    )

    directives = assemble_directives_and_state(
        context=context,
        user_input=user_input,
        npc_decisions=npc_decisions,
        active_sorted=active_sorted,
        turn_count=turn_count,
        retrieval_plan=retrieval_plan,
        session_snapshot_text=prof["session_snapshot_text"],
        char_attrs_by_eid=prof["char_attrs_by_eid"],
        name_to_eid=prof["name_to_eid"],
        solo_scene=prof["solo_scene"],
        scene_social_map=scene_social_map,
        pb_tick=_pb_tick,
        timing=timing,
        pb_ms=_pb_ms,
    )

    return join_and_cap_prompt(
        context=context,
        budget=_budget,
        waterfall=waterfall,
        turn_count=turn_count,
        npc_decisions=npc_decisions,
        scene_social_map=scene_social_map,
        world_text=world_text,
        immediate_lore_text=immediate_lore_text,
        mechanics_block=mechanics_block,
        memory_block=memory_block,
        render_memory=mem["render_memory"],
        needed_block=mem["needed_block"],
        recall_block=recall_block,
        char_text=prof["char_text"],
        live_roster_text=prof.get("live_roster_text") or "",
        pinned_text=prof["pinned_text"],
        hist=directives["hist"],
        now_text=directives["now_text"],
        starting_scenario_block=directives["starting_scenario_block"],
        referenced_block=directives["referenced_block"],
        story_objects_block=directives["story_objects_block"],
        feedback_block=directives["feedback_block"],
        user_action_block=directives["user_action_block"],
        player_engagement_block=directives["player_engagement_block"],
        author_block=directives["author_block"],
        scene_plan_block=directives["scene_plan_block"],
        extension_block=directives["extension_block"],
        player_directive_block=directives["player_directive_block"],
        hard_rules_narrator_block=prof["hard_rules_narrator_block"],
        encounter_block=directives["encounter_block"],
        social_stage_block=directives["social_stage_block"],
        voice_reference_block=prof["voice_reference_block"],
        resolved_block=prof["resolved_block"],
        solo_scene_block=prof["solo_scene_block"],
        act_speak_line=prof["act_speak_line"],
        roster_focus=prof["roster_focus"],
        decision_rule=prof["decision_rule"],
        critical_directive=prof["critical_directive"],
        intent_follow_rule=prof["intent_follow_rule"],
        npc_dialogue_rule=prof["npc_dialogue_rule"],
        player_directive_rule=directives["player_directive_rule"],
        encounter_rule=directives["encounter_rule"],
        site_move_rule=directives["site_move_rule"],
        social_stage_rule_line=directives["social_stage_rule_line"],
        opening_guidance_rule=directives["opening_guidance_rule"],
        regen_directive=directives["regen_directive"],
        regen_nonce=directives["regen_nonce"],
        continuation_directive=directives["continuation_directive"],
        time_cut_directive=directives["time_cut_directive"],
        pacing_directive=directives["pacing_directive"],
        prose_variety_rule=directives["prose_variety_rule"],
        kinetic_directive=directives["kinetic_directive"],
        length_hint=directives["length_hint"],
        active_relations=directives["active_relations"],
        user_cn=directives["user_cn"],
        solo_scene=directives["solo_scene"],
        compact_cast_line_fn=directives["compact_cast_line_fn"],
        dpr_mode=directives["dpr_mode"],
    )