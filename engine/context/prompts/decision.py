"""NPC decision / intent prompt helpers."""

from engine.context.prompts.blocks import (
    _build_combat_status_block,
    _build_scene_social_map,
    history_window_turn_numbers,
)
from engine.context.prompts.system import _clamp_plain_text, get_decision_system_prompt
from engine.context.roster_labels import (
    _scene_npcs,
    user_character_label_for_prompt,
)
from engine.message_format import (
    format_user_action_for_prompt,
    neutralize_prompt_markup,
)


def normalize_intent_plan(parsed: dict) -> dict:
    """
    Intent is a planner only: action + beat + target. Drop legacy dialogue keys.
    """
    if not isinstance(parsed, dict):
        return parsed
    rows = parsed.get("actions")
    if isinstance(rows, list):
        decisions = rows
    else:
        decisions = [
            dec for name, dec in parsed.items()
            if name != "environment_event" and isinstance(dec, dict)
        ]
    for dec in decisions:
        if not isinstance(dec, dict):
            continue
        dec.pop("dialogue", None)
        speech = dec.pop("speech", None)
        line = dec.pop("line", None)
        legacy = str(speech or line or "").strip()
        beat = str(dec.get("beat") or "").strip()
        if not beat and legacy:
            beat = f"Communicates in character (planner note: {legacy[:200]})"
        if beat:
            dec["beat"] = beat
    return parsed


def format_npc_decisions_for_narrator(parsed: dict) -> str:
    """
    Narrator-facing plan: physical action, rhetorical beat (no quoted lines), target.
    """
    if not parsed or not isinstance(parsed, dict):
        return ""
    lines: list[str] = []
    env = parsed.get("environment_event")
    if env and str(env).strip() not in ("", "..."):
        lines.append(f"ENV: {str(env).strip()}")
    rows = parsed.get("actions")
    if isinstance(rows, list):
        decisions = [
            (str(dec.get("actor_name") or dec.get("actor_id") or "").strip(), dec)
            for dec in rows
            if isinstance(dec, dict)
        ]
    else:
        decisions = [
            (str(name), dec)
            for name, dec in parsed.items()
            if name != "environment_event" and isinstance(dec, dict)
        ]
    for name, dec in decisions:
        if not name:
            continue
        action = str(dec.get("action") or "").strip()
        beat = str(dec.get("beat") or "").strip()
        target = str(dec.get("target") or "").strip()
        parts: list[str] = []
        if action:
            parts.append(f"DO {action}")
        if beat:
            parts.append(f"BEAT {beat}")
        if target:
            parts.append(f"AT {target}")
        # Technique was refused — reinforce abort without naming the blocked move.
        if str(dec.get("blocked_technique") or "").strip():
            from engine.technique_mechanics import NPC_TECHNIQUE_ABORT_NARRATOR_NOTE

            parts.append(NPC_TECHNIQUE_ABORT_NARRATOR_NOTE)
        if parts:
            lines.append(f"- {name}: " + " | ".join(parts))
    return "\n".join(lines)


def _build_decision_history_block(
    context: dict,
    user_cn: str,
    *,
    max_turns: int = 3,
    max_chars: int = 2400,
) -> str:
    """
    Last few turns for the intent model (2 user + 2 narrator lines minimum when available).
    Bounded so cheap local models stay anchored without dumping full session history.
    """
    hist = context.get("history") or []
    if not hist:
        return ""

    from engine.authoring import expand_dialogue_placeholders as _expand_dp
    from engine.turn_history import history_entry_content, history_entry_role

    world_nm = getattr(context.get("state_manager"), "world_name", "") or ""
    target_nm = str(context.get("target_character_name") or "").strip()
    max_entries = max(2, int(max_turns) * 2)
    tail = hist[-max_entries:]
    if not tail:
        return ""

    start = len(hist) - len(tail)
    expanded: list[str] = []
    for offset, raw in enumerate(tail):
        idx = start + offset
        role = history_entry_role(raw, index=idx)
        char_name = target_nm if role != "player" else ""
        expanded.append(
            _expand_dp(
                history_entry_content(raw, index=idx),
                user=user_cn,
                character_name=char_name,
                world=world_nm,
            )
        )

    lines: list[str] = []
    pairs: list[tuple[str, str]] = []
    for i in range(0, len(expanded), 2):
        pairs.append((expanded[i], expanded[i + 1] if i + 1 < len(expanded) else ""))
    for idx, (player_line, scene_line) in enumerate(pairs):
        if idx == len(pairs) - 1:
            label = "most recent"
        elif idx == len(pairs) - 2:
            label = "previous"
        else:
            label = f"{len(pairs) - idx} turns ago"
        lines.append(f"--- {label} ---")
        lines.append(f"{user_cn}: {player_line}")
        if scene_line:
            lines.append(f"Scene: {scene_line}")

    while lines and len("\n".join(lines)) > max_chars:
        if len(lines) <= 3:
            lines[0] = lines[0][: max(0, max_chars - 80)] + "…"
            break
        lines = lines[3:]

    body = "\n".join(lines).strip()
    if not body:
        return ""
    return f"<recent_history>\n{body}\n</recent_history>\n\n"


def _witnessed_memory_lines_for_npc(
    context: dict,
    npc_name: str,
    user_input: str,
    *,
    limit: int = 3,
) -> str:
    """Episodic hits this NPC personally witnessed (intent stage only)."""
    name = str(npc_name or "").strip()
    if not name:
        return ""
    try:
        from engine.memory.retrieval import retrieve_witnessed_episodic
        from engine.memory_store import resolve_memory_event_id

        session_id = resolve_memory_event_id(context)
        if not session_id:
            return ""
        scene = str(context.get("scene") or "").strip()
        query = str(user_input or "").strip()
        if scene and query:
            query = f"{query} {scene}"
        elif scene:
            query = scene
        if not query:
            return ""
        sm_cfg = getattr(context.get("state_manager"), "config", None)
        from engine.memory.retrieval import exclude_turn_numbers

        in_history = history_window_turn_numbers(context)
        hits = retrieve_witnessed_episodic(
            query,
            session_id,
            name,
            limit=limit + len(in_history),
            config=sm_cfg,
            current_turn=int(context.get("turn_count") or 0) or None,
        )
        hits = exclude_turn_numbers(hits, in_history)[:limit]
    except Exception:
        return ""

    lines: list[str] = []
    for row in hits:
        content = str(row.get("content") or "").strip().replace("\n", " ")[:220]
        if not content:
            continue
        lines.append(
            f"- Turn {row.get('turn_number', 0)}: {neutralize_prompt_markup(content)}"
        )
    if not lines:
        return ""
    return "**Witnessed memory:**\n" + "\n".join(lines)


def build_decision_prompt(context, user_input):
    from engine.combat_state import format_vitals_line, is_defeated
    scene_npcs = _scene_npcs(context)
    scene_npcs.sort(key=lambda x: str(x.get("name") or "").lower())
    acting = [c for c in scene_npcs if not is_defeated(c)]

    if not scene_npcs:
        return ""

    social_map = _build_scene_social_map(context)
    user_cn = user_character_label_for_prompt(context)
    social_map_block = ""
    social_map_rule = ""
    if str(social_map or "").strip():
        from engine.prompt_markup import prompt_xml_block

        social_map_block = prompt_xml_block("social_map", social_map, trailing_newlines=2)
        social_map_rule = (
            f"- Enemies / <social_map>: marked enemies stay hostile; do not befriend {user_cn} "
            "without support; do not attack allies unless betrayal is authored.\n"
        )

    npc_blocks = []
    from engine.model_context import intent_text_limits, plan_context_pack

    _intent_pack = plan_context_pack(task="intent")
    limits = intent_text_limits(_intent_pack.window_tokens)
    from engine.embedding import scoped_embedding_cache

    witnessed_by_npc: dict[str, str] = {}
    if len(scene_npcs) <= 1:
        with scoped_embedding_cache():
            for npc in acting:
                nm = str(npc.get("name") or "")
                witnessed_by_npc[nm] = _witnessed_memory_lines_for_npc(context, nm, user_input)
    for npc in scene_npcs:
        npc_name = str(npc.get("name") or "")
        if is_defeated(npc):
            lines = [f"## {npc_name}"]
            lines.append(
                "**Status:** DEFEATED / incapacitated. Present in the scene; cannot act or speak."
            )
            vitals = format_vitals_line(npc, context)
            if vitals:
                lines.append(vitals)
            npc_blocks.append("\n".join(lines))
            continue
        lines = [f"## {npc_name}"]
        goals = ", ".join(npc.get("goals", []))
        if goals:
            lines.append(f"**Goals:** {_clamp_plain_text(goals, limits['goals'])}")
        enemies = ", ".join(npc.get("enemies", []))
        if enemies:
            lines.append(f"**Enemies:** {_clamp_plain_text(enemies, limits['enemies'])}")
        from engine.authoring import expand_dialogue_placeholders as _expand_dp

        world_nm = getattr(context.get("state_manager"), "world_name", "") or ""
        personality = _expand_dp(
            (npc.get("personality") or "").strip(),
            user=user_cn,
            character_name=npc_name,
            world=world_nm,
        )
        if personality:
            lines.append(f"**Personality:** {_clamp_plain_text(personality, limits['psych'])}")
        combat_b = _expand_dp(
            (npc.get("combat_behavior") or "").strip(),
            user=user_cn,
            character_name=npc_name,
            world=world_nm,
        )
        if combat_b:
            lines.append(f"**Combat Behavior:** {_clamp_plain_text(combat_b, limits['combat'])}")
        from engine.catalog_patches import format_technique_id_list

        sm = context.get("state_manager")
        catalog = getattr(sm, "techniques_catalog", None) if sm is not None else None
        if not isinstance(catalog, dict):
            catalog = None
        tech_ids = list(npc.get("base_techniques") or []) + list(
            (npc.get("state") or {}).get("unlocked_techniques") or []
        )
        techs = format_technique_id_list(tech_ids, catalog=catalog)
        if techs and techs != "none":
            lines.append(f"**Available Techniques:** {_clamp_plain_text(techs, limits['techs'])}")
        from engine.authoring import character_voice_cues_for_intent

        voice_cues = character_voice_cues_for_intent(
            npc,
            user=user_cn,
            world=world_nm,
        )
        if voice_cues:
            # One short planning line only — full examples stay on the narrator path.
            lines.append(f"**Voice cues (planning):** {_clamp_plain_text(voice_cues, limits['voice'])}")
        witnessed = witnessed_by_npc.get(npc_name, "")
        if witnessed:
            lines.append(_clamp_plain_text(witnessed, limits.get("history_chars", 800)))
        from engine.private_knowledge import holder_private_text

        # One shared prompt. Secret bodies stay only when a single NPC is in it.
        private = holder_private_text(
            context,
            npc,
            include_secret_bodies=len(scene_npcs) <= 1,
        )
        if private:
            lines.append("**Only this person knows:**\n" + private)
        npc_blocks.append("\n".join(lines))

    npc_text = "\n\n".join(npc_blocks)
    from engine.intent_plan import acting_npc_specs, intent_json_template_v2

    actors = acting_npc_specs(context)
    actor_lines = "\n".join(
        f"- {actor['actor_id']}: {actor['name']}"
        for actor in actors
    ) or "- None"

    combat_status_text = _build_combat_status_block(context, context["characters"])

    json_template = intent_json_template_v2(actors)

    history_block = _build_decision_history_block(
        context,
        user_cn,
        max_turns=int(limits["history_turns"]),
        max_chars=int(limits["history_chars"]),
    )

    from engine.ooc import author_note_prompt_block

    author_block = author_note_prompt_block(context)
    ooc_note = str(context.get("_player_ooc") or "").strip()
    player_directive_block = ""
    if ooc_note:
        from engine.user_input_segments import _escape_xml_text as _esc_ooc

        player_directive_block = (
            "<player_directive>\n"
            "PRIORITY: Obey this out-of-character instruction when planning NPC beats. "
            "It is not in-world dialogue.\n"
            f"{_esc_ooc(ooc_note)}\n"
            "</player_directive>\n\n"
        )

    # Planner IO contract: action/beat/target only. No message_format essay (narrator-owned).
    scene_label = str(context.get("scene") or "").strip()
    scene_block = ""
    if scene_label:
        from engine.prompt_markup import prompt_xml_block

        scene_block = prompt_xml_block("scene", scene_label, trailing_newlines=2)

    private_rule = (
        '- A note under "Only this person knows" may shape that person\'s act only. '
        "Do not give it to anyone else. To keep a fact private, encode concealment "
        "in action/beat — do not quote the fact. To tell the player this turn, set "
        "disclose to that fact's token (s1). Leave disclose null to keep it private.\n"
        if "Only this person knows" in npc_text
        else ""
    )
    combat_rule = (
        "- Combat: damaged/energy-spent cast = tactical; Incapacitated = defeated (stop attacking them).\n"
        if str(combat_status_text or "").strip()
        else ""
    )
    directive_close = (
        "Obey <player_directive>. Output ONLY the JSON object below:"
        if ooc_note
        else "Output ONLY the JSON object below:"
    )
    prompt = f"""{scene_block}{history_block}<user_action>
{format_user_action_for_prompt(user_cn, user_input)}
</user_action>

{author_block}{player_directive_block}{social_map_block}<npcs>
{npc_text}
</npcs>

<acting_npcs>
{actor_lines}
</acting_npcs>

{combat_status_text}

[PLANNER CHECKLIST]
{social_map_rule}{private_rule}{combat_rule}- Progression / anti-loop: advance the beat; do not repeat approach/closing-in or the same action from <recent_history>.
- Every `actor_id` must be copied exactly from <acting_npcs>. At most one action per actor.
- BEAT: one plain note (tone/subtext/stakes) for the narrator. No quoted lines. No dialogue/speech/line fields.
- {directive_close}
  {json_template}
"""
    from engine.model_context import fit_task_user_prompt

    prompt, _fit = fit_task_user_prompt(
        prompt, "intent", system_text=get_decision_system_prompt()
    )
    return prompt

